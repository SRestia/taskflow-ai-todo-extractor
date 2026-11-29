import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fetchImportantSenders, fetchProtectedTimeRules, updateProtectedTimeRule } from "../../lib/api";
import type { ProtectedTimeRule } from "../../types/api";
import { PreferencesPage } from "./PreferencesPage";

vi.mock("../../app/useTimeZone", () => ({ useTimeZone: () => ({ timeZone: "Australia/Sydney", data: { auto_timezone: false } }) }));
vi.mock("../../lib/api", () => ({
  fetchProtectedTimeRules: vi.fn(), updateProtectedTimeRule: vi.fn(), createProtectedTimeRule: vi.fn(),
  deleteProtectedTimeRule: vi.fn(), updateTimePreference: vi.fn(),
  fetchImportantSenders: vi.fn(), createImportantSender: vi.fn(), deleteImportantSender: vi.fn(),
}));
const rule: ProtectedTimeRule = {
  id: 4, weekday: 0, weekday_label: "Mon", start_time: "12:00:00", end_time: "13:00:00", all_day: false, label: "Lunch", timezone: "Australia/Sydney", enabled: true,
};
let client: QueryClient;
beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.mocked(fetchProtectedTimeRules).mockResolvedValue([rule]);
  vi.mocked(updateProtectedTimeRule).mockImplementation(async (_id, payload) => ({ ...rule, ...payload }));
  vi.mocked(fetchImportantSenders).mockResolvedValue([]);
});
afterEach(() => { cleanup(); client.clear(); });

describe("rest rule editor", () => {
  it("does not save when a field is blurred without changes", async () => {
    render(<QueryClientProvider client={client}><PreferencesPage /></QueryClientProvider>);
    fireEvent.blur(await screen.findByLabelText("Protected time label"));
    fireEvent.blur(screen.getByLabelText("Start time"));
    fireEvent.blur(screen.getByLabelText("End time"));
    expect(updateProtectedTimeRule).not.toHaveBeenCalled();
  });

  it("saves a changed field and keeps the row mounted", async () => {
    vi.mocked(fetchProtectedTimeRules).mockResolvedValueOnce([rule]).mockResolvedValue([{ ...rule, label: "Break" }]);
    render(<QueryClientProvider client={client}><PreferencesPage /></QueryClientProvider>);
    const label = await screen.findByLabelText("Protected time label");
    fireEvent.change(label, { target: { value: "Break" } });
    fireEvent.blur(label);
    await waitFor(() => expect(updateProtectedTimeRule).toHaveBeenCalledWith(4, expect.objectContaining({ label: "Break", start_time: "12:00" })));
    await waitFor(() => expect(fetchProtectedTimeRules).toHaveBeenCalledTimes(2));
    expect(screen.getByLabelText("Protected time label")).toBe(label);
    expect(label).toHaveValue("Break");
  });
});
