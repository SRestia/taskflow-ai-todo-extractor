import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchImport, fetchImports, importFile, importText, retryImport } from "../../lib/api";
import type { Task, TextImportResult } from "../../types/api";
import { ImportPage } from "./ImportPage";

vi.mock("../../app/useTimeZone", () => ({ useTimeZone: () => ({ timeZone: "Australia/Sydney" }) }));
vi.mock("../../lib/api", () => ({
  fetchImport: vi.fn(), fetchImports: vi.fn(), importText: vi.fn(), retryImport: vi.fn(), importFile: vi.fn(),
}));
const base: TextImportResult = {
  raw_item_id: 42, subject: "Budget request", processing_status: "queued", processing_error: "",
  error_stage: "", can_retry: false, queue_pending: false, dispatch_attempts: 1,
  received_at: "2026-10-04T01:00:00Z", updated_at: "2026-10-04T01:00:00Z", tasks: [], attempts: [], deliveries: [],
};
let clients: QueryClient[] = [];
function mount(path = "/import?import=42") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  clients.push(client);
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}><ImportPage /></MemoryRouter></QueryClientProvider>);
  return client;
}
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(fetchImports).mockResolvedValue([]);
  vi.mocked(fetchImport).mockResolvedValue(base);
  clients = [];
});
afterEach(() => { cleanup(); clients.forEach((client) => client.clear()); });

describe("import feedback loop", () => {
  it("explains why promotional email produced no tasks while retaining the original", async () => {
    vi.mocked(fetchImport).mockResolvedValue({ ...base, processing_status: "ignored", filtering_reason: "Promotional email" });
    mount();
    expect(await screen.findByText("Filtered: Promotional email. The original email is saved; no new tasks were generated.")).toBeInTheDocument();
  });
  it("shows the saved deterministic Zoom transcript summary", async () => {
    const summary = "Extractive transcript summary (not an LLM summary): Selected source excerpts: Alice: Please send the slides.";
    vi.mocked(fetchImport).mockResolvedValue({ ...base, source_provider: "zoom", event_type: "meeting_transcript", processing_status: "processed", transcript_summary: summary });
    mount();
    expect(await screen.findByRole("region", { name: "Meeting transcript summary" })).toBeInTheDocument();
    expect(screen.getByText(summary)).toBeInTheDocument();
  });
  it("does not show stale transcript summaries while a new attempt is processing", async () => {
    vi.mocked(fetchImport).mockResolvedValue({ ...base, source_provider: "zoom", event_type: "meeting_transcript", transcript_summary: "stale summary" });
    mount();
    expect(await screen.findByText("The transcript is saved. Its summary will appear when processing completes.")).toBeInTheDocument();
    expect(screen.queryByText("stale summary")).not.toBeInTheDocument();
  });
  it("explains missing summaries after failed processing", async () => {
    vi.mocked(fetchImport).mockResolvedValue({ ...base, source_provider: "zoom", event_type: "meeting_transcript", processing_status: "failed", transcript_summary: null });
    mount();
    expect(await screen.findByText("A transcript summary is not available for this processing attempt.")).toBeInTheDocument();
  });
  it("does not display extraction reasoning on ordinary imports", async () => {
    vi.mocked(fetchImport).mockResolvedValue({ ...base, source_provider: "gmail", event_type: "email", processing_status: "processed", transcript_summary: "Internal reasoning" });
    mount();
    await screen.findByRole("heading", { name: "Completed" });
    expect(screen.queryByText("Internal reasoning")).not.toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Meeting transcript summary" })).not.toBeInTheDocument();
  });
  it("restores the selected import from the URL and does not label queued work as no tasks", async () => {
    mount();
    await screen.findByRole("heading", { name: "Queued" });
    expect(fetchImport).toHaveBeenCalledWith(42);
    expect(screen.queryByText(/No actionable task was found/)).not.toBeInTheDocument();
    expect(screen.getByText(/Processing is not complete yet/)).toBeInTheDocument();
  });
  it("polls to completion and invalidates calendar and task caches", async () => {
    const client = mount();
    client.setQueryData(["tasks"], ["old"]);
    client.setQueryData(["calendar-range", "September"], ["old"]);
    client.setQueryData(["today-tasks", "2026-10-04"], ["old"]);
    await screen.findByRole("heading", { name: "Queued" });
    vi.mocked(fetchImport).mockResolvedValue({ ...base, processing_status: "processed" });
    await screen.findByRole("heading", { name: "Completed" }, { timeout: 4500 });
    await waitFor(() => expect(client.getQueryState(["tasks"])?.isInvalidated).toBe(true));
    expect(client.getQueryState(["calendar-range", "September"])?.isInvalidated).toBe(true);
    expect(client.getQueryState(["today-tasks", "2026-10-04"])?.isInvalidated).toBe(true);
  });
  it("does not refresh work caches when opening an already finished import", async () => {
    vi.mocked(fetchImport).mockResolvedValue({ ...base, processing_status: "processed" });
    const client = mount();
    client.setQueryData(["tasks"], ["old"]);
    await screen.findByRole("heading", { name: "Completed" });
    await act(async () => {});
    expect(client.getQueryState(["tasks"])?.isInvalidated).toBe(false);
  });
  it("distinguishes ignored from a status request failure and allows status refresh", async () => {
    vi.mocked(fetchImport).mockRejectedValue(new Error("Network unavailable"));
    mount();
    await screen.findByRole("heading", { name: "Status unavailable" });
    expect(screen.queryByText(/No actionable task was found/)).not.toBeInTheDocument();
    vi.mocked(fetchImport).mockResolvedValue({ ...base, processing_status: "ignored" });
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByRole("heading", { name: "No actionable tasks" });
    expect(screen.getByText(/original text was still saved/)).toBeInTheDocument();
  });
  it("shows the engine's failure cause and when it will retry automatically", async () => {
    vi.mocked(fetchImport).mockResolvedValue({ ...base, processing_status: "failed", can_retry: true, error_stage: "extraction", queue_pending: true,
      next_retry_at: "2026-10-06T05:12:00Z", processing_error: "DeepSeek account balance is insufficient. Your source is saved; TaskFlow will retry automatically." });
    mount();
    expect(await screen.findByText(/DeepSeek account balance is insufficient/)).toBeInTheDocument();
    expect(screen.getByText(/TaskFlow will retry automatically at/)).toBeInTheDocument();
    expect(screen.queryByText(/Queue recovery is pending/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry processing" })).toBeInTheDocument();
  });
  it("retries the saved source ID and retains a visible retry error", async () => {
    vi.mocked(fetchImport).mockResolvedValue({ ...base, processing_status: "failed", can_retry: true, processing_error: "Task extraction failed." });
    vi.mocked(retryImport).mockRejectedValueOnce(new Error("Queue unavailable"));
    mount();
    fireEvent.click(await screen.findByRole("button", { name: "Retry processing" }));
    await screen.findByText("Queue unavailable");
    expect(vi.mocked(retryImport).mock.calls[0][0]).toBe(42);
    expect(screen.getByText("Task extraction failed.")).toBeInTheDocument();
  });
  it("uses the same request key for a network retry, but a new key for changed content", async () => {
    vi.mocked(importText).mockRejectedValue(new Error("Network unavailable"));
    mount("/import");
    fireEvent.change(screen.getByLabelText("Content"), { target: { value: "Please send budget." } });
    fireEvent.click(screen.getByRole("button", { name: "Generate tasks" }));
    await screen.findByText("Network unavailable");
    const first = vi.mocked(importText).mock.calls[0][0];
    fireEvent.click(screen.getByRole("button", { name: "Generate tasks" }));
    await waitFor(() => expect(importText).toHaveBeenCalledTimes(2));
    expect(vi.mocked(importText).mock.calls[1][0].request_id).toBe(first.request_id);
    await act(async () => {});
    fireEvent.change(screen.getByLabelText("Content"), { target: { value: "Please send notes." } });
    fireEvent.click(screen.getByRole("button", { name: "Generate tasks" }));
    await waitFor(() => expect(importText).toHaveBeenCalledTimes(3));
    expect(vi.mocked(importText).mock.calls[2][0].request_id).not.toBe(first.request_id);
  });
  it("shows file read errors instead of silently ignoring them", async () => {
    mount("/import");
    const file = new File(["hello"], "request.txt", { type: "text/plain" });
    Object.defineProperty(file, "text", { value: () => Promise.reject(new Error("read failed")) });
    fireEvent.change(screen.getByLabelText("Source file"), { target: { files: [file] } });
    await screen.findByText(/Could not read this file/);
    expect(importText).not.toHaveBeenCalled();
  });
  it("loads an ics file and submits it as calendar content", async () => {
    vi.mocked(importText).mockResolvedValue(base);
    mount("/import");
    const text = "BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR";
    const file = new File([text], "review.ics", { type: "text/calendar" });
    Object.defineProperty(file, "text", { value: () => Promise.resolve(text) });
    fireEvent.change(screen.getByLabelText("Source file"), { target: { files: [file] } });
    await waitFor(() => expect(screen.getByLabelText("Format")).toHaveValue("icalendar"));
    fireEvent.click(screen.getByRole("button", { name: "Generate tasks" }));
    await waitFor(() => expect(importText).toHaveBeenCalled());
    expect(vi.mocked(importText).mock.calls[0][0]).toMatchObject({ content_format: "icalendar", content: text });
  });
  it("shows a specific confirmation request for incomplete meeting time", async () => {
    const task = { id: 1, title: "Team meeting", status: "needs_review", priority: "normal", description: "", source: null, review_reasons: ["missing_meeting_end"], due_at: null, due_date: "2026-09-21", starts_at: null, ends_at: null } as Task;
    vi.mocked(fetchImport).mockResolvedValue({ ...base, processing_status: "processed", tasks: [task] });
    mount();
    expect(await screen.findByText("Confirm the meeting end time.")).toBeInTheDocument();
    expect(screen.getByText("Due Sep 21, 2026")).toBeInTheDocument();
  });
  it("shows the chosen attachment name and size and rejects wrong types", async () => {
    mount("/import");
    const pdf = new File([new Uint8Array(128).fill(37)], "report.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("PDF or image attachment"), { target: { files: [pdf] } });
    await waitFor(() => expect(screen.getByLabelText("PDF or image attachment").parentElement).toHaveTextContent("report.pdf"));
    const wrong = new File(["hello"], "notes.txt", { type: "text/plain" });
    fireEvent.change(screen.getByLabelText("PDF or image attachment"), { target: { files: [wrong] } });
    expect(await screen.findByText("Choose a PDF or image file.")).toBeInTheDocument();
    expect(importFile).not.toHaveBeenCalled();
  });
  it("submits a chosen attachment through the file import endpoint", async () => {
    vi.mocked(importFile).mockResolvedValue(base);
    mount("/import");
    const pdf = new File([new Uint8Array(64).fill(37)], "report.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("PDF or image attachment"), { target: { files: [pdf] } });
    fireEvent.click(screen.getByRole("button", { name: "Generate tasks" }));
    await waitFor(() => expect(importFile).toHaveBeenCalled());
    expect(vi.mocked(importFile).mock.calls[0][0].file).toBe(pdf);
  });
});
