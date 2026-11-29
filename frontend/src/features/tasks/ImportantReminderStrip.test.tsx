import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchImportantReminders, updateTask } from "../../lib/api";
import type { Task } from "../../types/api";
import { ImportantReminderStrip } from "./ImportantReminderStrip";

vi.mock("../../lib/api", () => ({ fetchImportantReminders: vi.fn(), updateTask: vi.fn() }));
vi.mock("../../lib/workQueries", () => ({ refreshWorkQueries: vi.fn() }));

const task: Task = {
  id: 1, title: "Send budget", description: "", status: "todo", is_starred: false, priority: "normal",
  due_at: null, due_date: null, starts_at: null, ends_at: null, time_interpretation: {},
  assignee: "", confidence: "0.9", created_by_ai: true, user_modified: false, review_reasons: [],
  important_sender: { label: "Boss", pattern: "lisa" }, completed_at: null, created_at: "2026-10-04T01:00:00Z",
  updated_at: "2026-10-04T01:00:00Z", meeting_url: "", duplicate_candidates: [], source: null,
  evidence: [{ id: 1, raw_item: 1, provider: "gmail", source_label: "Gmail", raw_item_subject: "Budget", excerpt: "Send budget", permalink: "", created_at: "2026-10-04T01:00:00Z", sender: { name: "Lisa Chen", email: "lisa@example.test", is_self: false } }],
};

let client: QueryClient;
beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.mocked(fetchImportantReminders).mockResolvedValue([task]);
  vi.mocked(updateTask).mockResolvedValue(task);
});
afterEach(() => { cleanup(); client.clear(); });

describe("important reminder strip", () => {
  it("shows the sender label, name and title, and opens the task", async () => {
    const onOpen = vi.fn();
    render(<QueryClientProvider client={client}><ImportantReminderStrip onOpen={onOpen} /></QueryClientProvider>);
    const openButton = await screen.findByRole("button", { name: /Send budget/ });
    expect(openButton).toHaveTextContent("Boss (Lisa Chen)");
    fireEvent.click(openButton);
    expect(onOpen).toHaveBeenCalledWith(1);
  });

  it("marks the reminder seen", async () => {
    render(<QueryClientProvider client={client}><ImportantReminderStrip onOpen={() => {}} /></QueryClientProvider>);
    await screen.findByRole("button", { name: /Send budget/ });
    fireEvent.click(screen.getByRole("button", { name: "Seen" }));
    await waitFor(() => expect(updateTask).toHaveBeenCalledWith(1, { important_reminder_seen: true }));
  });

  it("caps the visible reminders and offers a +N more control", async () => {
    const tasks = Array.from({ length: 7 }, (_, i) => ({ ...task, id: i + 1, title: `Task ${i + 1}` }));
    vi.mocked(fetchImportantReminders).mockResolvedValue(tasks);
    render(<QueryClientProvider client={client}><ImportantReminderStrip onOpen={() => {}} /></QueryClientProvider>);
    await screen.findByRole("button", { name: /Task 1\b/ });
    expect(screen.queryByRole("button", { name: /Task 4/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "+4 more" }));
    expect(await screen.findByRole("button", { name: /Task 6/ })).toBeInTheDocument();
  });

  it("can collapse and reopen reminders without marking them seen", async () => {
    render(<QueryClientProvider client={client}><ImportantReminderStrip onOpen={() => {}} /></QueryClientProvider>);
    await screen.findByRole("button", { name: /Send budget/ });
    fireEvent.click(screen.getByRole("button", { name: "Collapse important reminders" }));
    expect(screen.queryByRole("region", { name: "From important senders" })).not.toBeInTheDocument();
    expect(updateTask).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Show important reminders (1)" }));
    expect(await screen.findByRole("button", { name: /Send budget/ })).toBeInTheDocument();
  });

  it("renders nothing when there are no reminders", () => {
    vi.mocked(fetchImportantReminders).mockResolvedValue([]);
    render(<QueryClientProvider client={client}><ImportantReminderStrip onOpen={() => {}} /></QueryClientProvider>);
    expect(screen.queryByRole("region", { name: "From important senders" })).not.toBeInTheDocument();
  });
});
