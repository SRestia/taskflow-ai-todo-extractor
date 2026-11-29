"""Bounded local transcript extraction with source-grounded cue evidence."""
from dataclasses import dataclass, replace
from html import unescape
import re

from apps.ai.items import ACTION
from apps.ai.schemas import ExtractionResult

MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_CHUNK_CHARS = 1200
MAX_CHUNKS = 256
TIMING = re.compile(r"^((?:\d{2,}:)?\d{2}:\d{2}[.,]\d{3})\s+-->\s+((?:\d{2,}:)?\d{2}:\d{2}[.,]\d{3})(?:\s+.*)?$")
VOICE = re.compile(r"<v(?:\.[^\s>]*)?\s+([^>]+)>")
TAG = re.compile(r"<[^>]*>")
SPEAKER = re.compile(r"^([^:\n]{1,80}):\s+")
SENTENCE_END = re.compile(r"[.!?。！？]['\"’”)]*$")


class TranscriptLimitError(ValueError):
    """Only static, safe messages suitable for the processing-status UI."""


@dataclass(frozen=True)
class Cue:
    text: str
    evidence: str


def normalized_cues(text):
    if len(text.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise TranscriptLimitError("Transcript exceeds the 2 MiB local extraction limit. Split the transcript before retrying; no partial tasks were saved.")
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    # The Zoom adapter prepends source metadata. Neither the meeting date nor
    # the topic is evidence of an action or its deadline.
    if text.startswith("Subject: ") and "\nRecorded at: " in text.split("\n\n", 1)[0]:
        text = text.split("\n\n", 1)[1] if "\n\n" in text else ""
    lines = text.splitlines()
    has_timings = any(TIMING.fullmatch(line.strip()) for line in lines)
    cues = []
    if has_timings:
        timing, body = "", []

        def append():
            if not body:
                return
            raw = "\n".join(body).strip()
            voices = VOICE.findall(raw)
            spoken = unescape(TAG.sub("", raw)).strip()
            if voices and not spoken.startswith(voices[0] + ":"):
                spoken = voices[0] + ": " + spoken
            if spoken:
                cues.append(Cue(spoken, timing + "\n" + raw))

        for line in lines:
            stripped = line.strip()
            if TIMING.fullmatch(stripped):
                append()
                timing, body = stripped, []
            elif not stripped:
                append()
                timing, body = "", []
            elif timing:
                body.append(line)
        append()
    else:
        # TXT transcripts retain their literal lines as evidence. Recognizable
        # timestamp prefixes are removed only from model input.
        for line in lines:
            raw = line.strip()
            if not raw or raw == "WEBVTT":
                continue
            spoken = re.sub(r"^\[?(?:\d{2,}:)?\d{2}:\d{2}(?:[.,]\d{3})?\]?\s+", "", raw)
            if spoken:
                cues.append(Cue(spoken, raw))
    return _merge_continued_utterances(cues)


def _merge_continued_utterances(cues):
    """Join a speaker's sentence that Zoom split across consecutive cues.

    "Alice: Bob, please send the budget report" + "Alice: by October 20, 2026."
    must stay one utterance so the deadline reaches the same item. Evidence keeps
    every literal cue, starting with the first cue's timing.
    """
    merged = []
    for cue in cues:
        previous = merged[-1] if merged else None
        speaker = SPEAKER.match(cue.text)
        if (previous and speaker and not SENTENCE_END.search(previous.text)
                and previous.text.startswith(speaker.group())):
            text = previous.text + " " + cue.text[speaker.end():]
            # Never merge past the per-utterance model limit; cue_chunks keeps
            # its explicit failure for single oversized cues.
            if len(text) <= MAX_CHUNK_CHARS:
                merged[-1] = Cue(text, previous.evidence + "\n" + cue.evidence)
                continue
        merged.append(cue)
    return merged


def cue_chunks(cues):
    chunks, current, size = [], [], 0
    for cue in cues:
        # Reject oversized utterances rather than silently cutting a deadline
        # or assignee away from its task. Users can split this utterance first.
        if len(cue.text) > MAX_CHUNK_CHARS:
            raise TranscriptLimitError("A transcript utterance exceeds the 1200-character local model limit. Split long utterances before retrying; no partial tasks were saved.")
        if current and size + len(cue.text) + 1 > MAX_CHUNK_CHARS:
            chunks.append(current)
            # Repeat one complete cue when it fits, preserving boundary context.
            previous = current[-1]
            current = [previous] if len(previous.text) + len(cue.text) + 1 <= MAX_CHUNK_CHARS else []
            size = sum(len(item.text) for item in current)
        current.append(cue)
        size += len(cue.text) + 1
    if current:
        chunks.append(current)
    if len(chunks) > MAX_CHUNKS:
        raise TranscriptLimitError("Transcript exceeds the 256-chunk local extraction limit. Split the transcript before retrying; no partial tasks were saved.")
    return chunks


def _key(candidate):
    def canonical(value):
        # Sentence segmentation drops terminal punctuation at a chunk boundary.
        return re.sub(r"\s+", " ", value).strip().rstrip(".!?。！？").casefold()

    return (
        canonical(candidate.title), canonical(candidate.description),
        candidate.assignee.casefold(), candidate.due_at, candidate.due_date,
        candidate.starts_at, candidate.ends_at,
    )


def _source_evidence(candidate, cues):
    needles = [candidate.evidence_excerpt.strip(), candidate.title.strip()]
    cue = next((cue for needle in needles if needle for cue in cues if needle in cue.text), None)
    if cue is None:
        # Do not manufacture provenance when the local extractor returned an
        # unsupported span. The complete source stays available in RawItem.
        return None
    # Evidence remains a literal source excerpt, including the cue timing and
    # speaker label. Large cues retain the action span rather than only a prefix.
    raw = cue.evidence
    if len(raw) <= 1000:
        return raw
    needle = next((value for value in needles if value and value in raw), "")
    at = raw.find(needle) if needle else 0
    header = raw.split("\n", 1)[0] if "\n" in raw else ""
    context = raw[max(0, at - 100):max(0, at - 100) + 850]
    return (header + "\n" + context).strip() if header and header not in context else context


def extract_transcript(bundle, extractor):
    cues = normalized_cues(bundle.text)
    chunks = cue_chunks(cues)  # Validate all input limits before any inference.
    tasks, seen, usage = [], set(), {}
    for chunk in chunks:
        clean = replace(bundle, subject="", text="\n".join(cue.text for cue in chunk), attachments=[], structured_payload={})
        result = extractor.extract(clean)
        for key, value in result.usage.items():
            usage[key] = usage.get(key, 0) + value
        for candidate in result.tasks:
            evidence = _source_evidence(candidate, chunk)
            if evidence is None:
                continue
            key = _key(candidate)
            if key in seen:
                continue
            seen.add(key)
            tasks.append(replace(candidate, evidence_excerpt=evidence))
    # This is deliberate extractive selection, not an abstractive meeting report.
    selected = [cue for cue in cues if ACTION.search(cue.text)][:4]
    if not selected:
        selected = cues[:3]
    quotes = " | ".join(cue.text[:220] for cue in selected)
    summary = (f"Extractive transcript summary (not an LLM summary): processed {len(cues)} cues in {len(chunks)} local chunks; "
               f"found {len(tasks)} distinct task candidates. Selected source excerpts: {quotes or '(no speech content)'}")
    return ExtractionResult(bool(tasks), tasks, summary, usage=usage)
