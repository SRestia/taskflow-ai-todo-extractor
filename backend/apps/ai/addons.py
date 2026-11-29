"""Optional local add-ons (local OCR, the local model): installed from the app into their own folder.

Each add-on has a folder (a Docker volume in local deploys) laid out as:
  current.json         {"dir": <install folder>}, written only after the install passed its self-test
  <install>/...        what the add-on installed
  <install>/READY      written last, with the installed size
  last-install.log     tool output of the latest attempt

Every install goes into a new folder and is switched on by rewriting current.json. Any failure
deletes that folder, and a new install first removes folders nothing points to, so a retry always
starts clean and a failed install never leaves a broken add-on behind. Progress lives in the
add-on's LocalModelDownload row: a step name plus downloaded bytes, turned into one percentage.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests
from django.utils import timezone

logger = logging.getLogger(__name__)

STALE_SECONDS = 600


class AddonError(Exception):
    """Safe to show: names the step that failed, never paths or tool output."""


@dataclass(frozen=True)
class Addon:
    key: str  # Its LocalModelDownload row.
    label: str
    root: Callable[[], Path]
    stages: dict  # stage -> (percent at start, percent at end); "download" moves by bytes
    stage_text: dict

    def folder(self) -> Path:
        return self.root()

    def log(self) -> Path:
        return self.root() / "last-install.log"

    def current_dir(self) -> Path | None:
        try:
            name = json.loads((self.root() / "current.json").read_text(encoding="utf-8"))["dir"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        path = self.root() / str(name)
        return path if (path / "READY").is_file() else None

    def installed_size(self) -> int:
        install = self.current_dir()
        try:
            return int(json.loads((install / "READY").read_text(encoding="utf-8"))["size_bytes"]) if install else 0
        except (OSError, ValueError, KeyError, TypeError):
            return 0

    def stage_percent(self, stage: str, completed: int, total: int) -> int:
        start, end = self.stages.get(stage, (0, 0))
        if stage == "download" and total > 0:
            return int(start + (end - start) * min(completed, total) / total)
        return start

    def remove_orphans(self) -> None:
        """Delete install folders that current.json does not point to (failed or replaced installs)."""
        keep = self.current_dir()
        if not self.root().is_dir():
            return
        for child in self.root().iterdir():
            if child.is_dir() and child != keep:
                shutil.rmtree(child, ignore_errors=True)

    def uninstall(self) -> None:
        (self.root() / "current.json").unlink(missing_ok=True)
        self.log().unlink(missing_ok=True)
        self.remove_orphans()

    def switch_to(self, install: Path) -> None:
        pointer = self.root() / "current.json"
        temporary = pointer.with_suffix(".tmp")
        temporary.write_text(json.dumps({"dir": install.name}), encoding="utf-8")
        os.replace(temporary, pointer)  # Atomic: a crash leaves either the old or the new install active.
        self.remove_orphans()


def run_install(addon: Addon, download_id: int, steps: Callable[[Path, Callable], None]) -> None:
    """Run steps(install_folder, report) in a fresh folder; switch it on only if every step passed."""
    from apps.ai.models import DownloadStatus, LocalModelDownload

    rows = LocalModelDownload.objects.filter(pk=download_id)
    reached = {"total": 0}

    def report(stage: str, completed: int = 0, total: int = 0) -> None:
        reached["total"] = max(reached["total"], total)
        rows.update(status=DownloadStatus.RUNNING, stage=stage, completed_bytes=completed, total_bytes=total,
                    message=addon.stage_text[stage], updated_at=timezone.now())

    install = addon.root() / f"install-{time.strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    try:
        addon.remove_orphans()
        install.mkdir(parents=True)
        addon.log().unlink(missing_ok=True)  # Only the latest attempt's tool output is kept.
        steps(install, report)
        (install / "READY").write_text(json.dumps({"size_bytes": folder_size(install)}), encoding="utf-8")
        addon.switch_to(install)
    except Exception as exc:  # Any failure: remove everything this attempt added.
        shutil.rmtree(install, ignore_errors=True)
        reason = str(exc) if isinstance(exc, AddonError) else "The install stopped unexpectedly."
        if not isinstance(exc, AddonError):
            logger.exception("%s install failed", addon.label)
        rows.update(status=DownloadStatus.FAILED, message=f"{reason} Everything it downloaded was removed; you can install again.",
                    updated_at=timezone.now())
        return
    total = reached["total"]
    rows.update(status=DownloadStatus.SUCCEEDED, stage=list(addon.stages)[-1], completed_bytes=total, total_bytes=total,
                message=f"{addon.label} is installed.", updated_at=timezone.now())


def require_space(folder: Path, needed: int, label: str) -> None:
    if shutil.disk_usage(folder).free < needed:
        raise AddonError(f"Not enough free disk space: {label} needs about {round(needed / 1e9, 1)} GB. "
                         "Free some space (or give Docker Desktop more disk), then install again.")


def remote_size(url: str) -> int:
    try:
        response = requests.head(url, allow_redirects=True, timeout=(5, 20))
        return int(response.headers.get("Content-Length") or 0)
    except (requests.RequestException, ValueError):
        return 0


def download(files, folder: Path, progress, failure: str) -> list[Path]:
    """Download (url, sha256, size[, name]) files with checked hashes, reporting bytes at most once a second.

    A dropped connection is retried up to three times and continues from the bytes already on disk
    when the server supports ranges, so a multi-GB model does not start over after a hiccup.
    """
    folder.mkdir(parents=True, exist_ok=True)
    done, last, paths = 0, 0.0, []
    for url, digest, size, *name in files:
        target = folder / (name[0] if name else url.rsplit("/", 1)[-1].split("?", 1)[0])
        target.unlink(missing_ok=True)
        for attempt in range(3):
            got = target.stat().st_size if target.exists() else 0
            try:
                headers = {"Range": f"bytes={got}-"} if got else {}
                with requests.get(url, stream=True, timeout=(10, 60), headers=headers) as response:
                    response.raise_for_status()
                    if got and response.status_code != 206:
                        got = 0  # No range support: start this file again.
                    with open(target, "ab" if got else "wb") as handle:
                        for chunk in response.iter_content(1 << 20):
                            handle.write(chunk)
                            got += len(chunk)
                            if time.monotonic() - last >= 1:
                                last = time.monotonic()
                                progress(done + got)
                if digest and sha256(target) != digest:
                    target.unlink(missing_ok=True)
                    raise AddonError("A download was corrupted.")
                break
            except (requests.RequestException, OSError, AddonError):
                if attempt == 2:
                    raise AddonError(failure) from None
                time.sleep(2 ** attempt)
        done += size or got
        progress(done)
        paths.append(target)
    return paths


def sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def run_step(command: list[str], failure: str, log: Path, heartbeat=None, env: dict | None = None, timeout: int = 3600) -> None:
    """Run a tool, touching the progress row every 15 s so a long step is not mistaken for a stalled one."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as output:
        process = subprocess.Popen([str(part) for part in command], stdout=output, stderr=subprocess.STDOUT,
                                   env={**os.environ, **(env or {})})
        deadline = time.monotonic() + timeout
        while process.poll() is None:
            if time.monotonic() > deadline:
                process.kill()
                raise AddonError(f"{failure} It took too long.")
            if heartbeat:
                heartbeat()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass
    if process.returncode != 0:
        raise AddonError(failure)


def folder_size(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def payload(addon: Addon, status: str) -> dict:
    """What the page shows: installed or not, its size, and the progress of an install."""
    from apps.ai.models import DownloadStatus, LocalModelDownload

    result = {"status": status, "size_bytes": addon.installed_size(), "install": None}
    row = LocalModelDownload.objects.filter(model=addon.key).first()
    if row:
        busy = row.status in {DownloadStatus.QUEUED, DownloadStatus.RUNNING}
        stale = busy and (timezone.now() - row.updated_at).total_seconds() > STALE_SECONDS
        state = DownloadStatus.FAILED if stale else row.status
        result["install"] = {
            "status": state, "stage": row.stage,
            "percent": 100 if state == DownloadStatus.SUCCEEDED else addon.stage_percent(row.stage, row.completed_bytes, row.total_bytes),
            "completed_bytes": row.completed_bytes, "total_bytes": row.total_bytes,
            "message": "The install stopped responding. Install again; its leftovers are removed first." if stale else row.message,
            "updated_at": row.updated_at,
        }
    return result


def busy(addon: Addon) -> bool:
    from apps.ai.models import DownloadStatus, LocalModelDownload

    row = LocalModelDownload.objects.filter(model=addon.key).first()
    return bool(row and row.status in {DownloadStatus.QUEUED, DownloadStatus.RUNNING}
                and (timezone.now() - row.updated_at).total_seconds() <= STALE_SECONDS)


def queue_install(addon: Addon, user, task) -> None:
    """Start an install unless one is already running; the task gets the progress row's id."""
    from django.db import transaction

    from apps.ai.models import DownloadStatus, LocalModelDownload

    with transaction.atomic():
        row, created = LocalModelDownload.objects.select_for_update().get_or_create(model=addon.key, defaults={"requested_by": user})
        if not created and busy(addon):
            return
        row.status, row.stage, row.completed_bytes, row.total_bytes = DownloadStatus.QUEUED, "queued", 0, 0
        row.message, row.requested_by = addon.stage_text["queued"], user
        row.save()
    transaction.on_commit(lambda: task.delay(row.pk))


def remove(addon: Addon) -> None:
    from apps.ai.models import LocalModelDownload

    addon.uninstall()
    LocalModelDownload.objects.filter(model=addon.key).delete()
