import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { apiSync, disconnectSource, fetchAiSettings, fetchAiStatus, fetchConnections, mockConnect, mockSync, startOAuthConnection } from "../../lib/api";
import type { AiStatus, SourceConnection } from "../../types/api";
import { ConnectionsPage } from "./ConnectionsPage";
import * as connectionNavigation from "./connectionNavigation";

vi.mock("../../app/useTimeZone", () => ({ useTimeZone: () => ({ timeZone: "Australia/Sydney" }) }));
vi.mock("../../lib/api", () => ({ fetchConnections: vi.fn(), fetchAiStatus: vi.fn(), fetchAiSettings: vi.fn(), updateAiSettings: vi.fn(), verifyAiKey: vi.fn(), fetchLocalModel: vi.fn(), installLocalModel: vi.fn(), fetchLocalOcr: vi.fn(), installLocalOcr: vi.fn(), removeLocalOcr: vi.fn(), removeLocalModel: vi.fn(), resetAiUsage: vi.fn(), mockConnect: vi.fn(), mockSync: vi.fn(), apiSync: vi.fn(), startOAuthConnection: vi.fn(), disconnectSource: vi.fn() }));
const demo: SourceConnection = { id: 1, provider: "gmail", provider_label: "Gmail", mode: "mock", mode_label: "Mock", identity_kind: "mock", account_namespace: "taskflow:mock", provider_account_id: "default", display_name: "Google", status: "connected", config: {}, last_sync_at: null, last_error: "" };
const account: SourceConnection = { ...demo, id: 2, mode: "polling", mode_label: "Polling", identity_kind: "provider", account_namespace: "private-namespace", provider_account_id: "internal-platform-id", display_name: "qa@example.invalid", authorization_status: "authorized", oauth_available: true, last_sync_at: "2026-10-05T03:55:00Z" };
const run = { id: 7, status: "finished" as const, created_count: 3, skipped_count: 1, received_count: 4, failed_count: 0, error_message: "", next_retry_at: null };
let client: QueryClient;
beforeEach(() => {
  vi.clearAllMocks();
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-10-05T04:00:00Z"));
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value: function () { this.setAttribute("open", ""); } });
});
afterEach(() => { cleanup(); client.clear(); vi.useRealTimers(); });
const engine: AiStatus = {
  text: { provider: "deepseek", label: "DeepSeek", kind: "api", model: "deepseek-flash", host: "api.deepseek.com", ready: true, judges_relevance: true },
  vision: { provider: "easyocr", label: "EasyOCR", kind: "local", model: "easyocr-en", ready: true, separate: false },
  usage: { days: 30, since: "2026-09-05T04:00:00Z", reset_at: null, runs: 12, failed: 0, by_provider: { deepseek: 12 }, last_run_at: null, tokens: { prompt_cache_hit_tokens: 9000, prompt_cache_miss_tokens: 1000, completion_tokens: 500 }, cache_hit_rate: 0.9, estimated_cost_usd: 0.0009,
    text: { tokens: { prompt_cache_hit_tokens: 9000, prompt_cache_miss_tokens: 1000, completion_tokens: 500 }, estimated_cost_usd: 0.0009 },
    images: { read: 0, read_with_text: 0, tokens: { prompt_cache_hit_tokens: 0, prompt_cache_miss_tokens: 0, completion_tokens: 0 }, estimated_cost_usd: 0 } },
};
function mount(data: SourceConnection[] = [demo, account], status = engine) {
  vi.mocked(fetchConnections).mockResolvedValue(data);
  vi.mocked(fetchAiStatus).mockResolvedValue(status);
  return render(<QueryClientProvider client={client}><MemoryRouter><ConnectionsPage /></MemoryRouter></QueryClientProvider>);
}
async function row(name = account.display_name) { return screen.findByRole("listitem", { name: `${name} Gmail account` }); }
function more(container: HTMLElement) { fireEvent.click(within(container).getByText("", { selector: "summary" })); }

describe("platform connection cards", () => {
  it("explains missing server configuration before OAuth and links the provider guide", async () => {
    mount([{ ...demo, oauth_setup: { configured: false, missing_settings: ["GOOGLE_OAUTH_CLIENT_SECRET"], invalid_settings: [] } }]);
    const card = await screen.findByRole("article", { name: "Gmail" });
    expect(within(card).getByText("App configuration needed")).toBeVisible();
    expect(within(card).getByRole("button", { name: "Add account" })).toBeDisabled();
    expect(within(card).getByRole("link", { name: "Setup guide" })).toHaveAttribute("href", "/manual#gmail");
    fireEvent.click(within(card).getByText("Settings to check"));
    expect(within(card).getByText(/GOOGLE_OAUTH_CLIENT_SECRET/)).toBeVisible();
    expect(startOAuthConnection).not.toHaveBeenCalled();
  });

  it("keeps configured apps distinct from connected accounts", async () => {
    mount([{ ...demo, oauth_setup: { configured: true, missing_settings: [], invalid_settings: [] } }]);
    const card = await screen.findByRole("article", { name: "Gmail" });
    expect(within(card).getByText("App configuration ready")).toBeVisible();
    expect(within(card).getByText("No Gmail accounts connected")).toBeVisible();
    expect(within(card).getByRole("button", { name: "Add account" })).toBeEnabled();
    expect(screen.getByRole("link", { name: /Connection guide/ })).toHaveAttribute("href", "/manual");
    expect(startOAuthConnection).not.toHaveBeenCalled();
  });

  it("moves to the configured origin without starting OAuth with the wrong session", async () => {
    const navigation = vi.spyOn(connectionNavigation, "navigateToConnection").mockImplementation(() => {});
    const target = { ...demo, provider: "slack" as const, oauth_entry_url: "https://127.0.0.1:5174/connections?setup=slack" };
    mount([target]);
    const card = await screen.findByRole("article", { name: "Slack" });
    fireEvent.click(within(card).getByRole("button", { name: "Add account" }));
    await waitFor(() => expect(navigation).toHaveBeenCalledWith(target.oauth_entry_url));
    expect(startOAuthConnection).not.toHaveBeenCalled();
    navigation.mockRestore();
  });

  it("setup query explains the next click and never starts OAuth automatically", async () => {
    window.history.replaceState(null, "", "/connections?setup=outlook");
    mount();
    await row();
    expect(screen.getByText(/connection page for Outlook/).closest("[role=status]")).toBeInTheDocument();
    expect(startOAuthConnection).not.toHaveBeenCalled();
    expect(window.location.search).toBe("");
    window.history.replaceState(null, "", "/");
  });
  it("continues OAuth from the setup banner only after an explicit click", async () => {
    vi.mocked(startOAuthConnection).mockResolvedValue({ configured: true, connection: demo, authorization_url: "" });
    window.history.replaceState(null, "", "/connections?setup=gmail");
    mount();
    await row();
    expect(startOAuthConnection).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Continue with Gmail" }));
    await waitFor(() => expect(startOAuthConnection).toHaveBeenCalledWith(demo.id));
    window.history.replaceState(null, "", "/");
  });
  it("renders six platform cards in the requested order with no summary banners", async () => {
    mount();
    await row();
    expect(screen.getAllByRole("article").map((card) => card.getAttribute("aria-label"))).toEqual(["Gmail", "Outlook", "Slack", "Teams", "Zoom", "Other email"]);
    expect(screen.getByRole("article", { name: "Gmail" }).parentElement).toHaveClass("md:grid-cols-2", "xl:grid-cols-3", "items-stretch");
    for (const card of screen.getAllByRole("article")) expect(card).toHaveClass("min-h-40", "md:min-h-64");
    expect(screen.queryByText("Source accounts")).not.toBeInTheDocument();
    expect(screen.queryByText("Mode")).not.toBeInTheDocument();
  });
  it("keeps upcoming platforms informational and links other email to Import", async () => {
    mount();
    await row();
    for (const name of ["Teams"]) {
      const card = screen.getByRole("article", { name });
      expect(within(card).getByText("Coming soon")).toBeVisible();
      expect(within(card).queryByRole("button")).not.toBeInTheDocument();
      expect(within(card).queryByText(/disconnected|Mock|No date/)).not.toBeInTheDocument();
    }
    expect(screen.getByText("Inbox of Outlook.com and Microsoft 365 accounts, read-only.")).toBeVisible();
    const other = screen.getByRole("article", { name: "Other email" });
    expect(other).toHaveClass("border-dashed");
    expect(within(other).getByText("QQ, 163, iCloud or any other mailbox: paste or upload a message and TaskFlow extracts the tasks.")).toBeVisible();
    expect(within(other).getByRole("link", { name: "Paste or upload email" })).toHaveAttribute("href", "/import");
  });
  it("shows four real providers with independent counts and sync requests", async () => {
    const providers = ["gmail", "outlook", "slack", "zoom"] as const;
    const labels = ["Gmail", "Outlook", "Slack", "Zoom"];
    const realAccounts = providers.map((provider, index) => ({ ...account, id: index + 20, provider, provider_label: labels[index], display_name: `${provider} account` }));
    mount([...realAccounts, { ...account, id: 30, provider: "slack", provider_label: "Slack", display_name: "Expired workspace", authorization_status: "reauth_required" }]);
    vi.mocked(apiSync).mockResolvedValue({ detail: "Requested", run_id: 8, status: "queued" });
    await screen.findByRole("listitem", { name: "zoom account Zoom account" });
    for (const [index, name] of labels.entries()) {
      const card = screen.getByRole("article", { name });
      expect(within(card).getByText("1 connected")).toBeInTheDocument();
      fireEvent.click(within(card).getByRole("button", { name: "Sync now" }));
      await waitFor(() => expect(apiSync).toHaveBeenCalledWith(index + 20));
    }
    expect(apiSync).toHaveBeenCalledTimes(4);
  });
  it.each([
    { provider: "gmail", label: "Gmail" }, { provider: "outlook", label: "Outlook" },
    { provider: "slack", label: "Slack" }, { provider: "zoom", label: "Zoom" },
  ] as const)("routes $label add, reconnect and disconnect to the selected account", async ({ provider, label }) => {
    const target = { ...account, id: 21, provider, provider_label: label, authorization_status: "reauth_required" as const };
    mount([{ ...demo, id: 20, provider, provider_label: label }, target]);
    vi.mocked(startOAuthConnection).mockResolvedValue({ authorization_url: "" } as Awaited<ReturnType<typeof startOAuthConnection>>);
    const item = await screen.findByRole("listitem", { name: `${target.display_name} ${label} account` });
    fireEvent.click(within(screen.getByRole("article", { name: label })).getByRole("button", { name: "Add account" }));
    await waitFor(() => expect(startOAuthConnection).toHaveBeenCalledWith(20));
    await waitFor(() => expect(within(item).getByRole("button", { name: "Reconnect" })).toBeEnabled());
    fireEvent.click(within(item).getByRole("button", { name: "Reconnect" }));
    await waitFor(() => expect(startOAuthConnection).toHaveBeenCalledWith(21));
    await waitFor(() => expect(within(item).getByRole("button", { name: "Reconnect" })).toBeEnabled());
    more(item);
    fireEvent.click(within(item).getByRole("button", { name: "Disconnect" }));
    expect(screen.getByRole("dialog", { name: `Disconnect ${label}?` })).toBeVisible();
    vi.mocked(disconnectSource).mockResolvedValue({ ...target, authorization_status: "revoked" });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(disconnectSource).toHaveBeenCalledWith(21));
    expect(apiSync).not.toHaveBeenCalled();
  });
  it("shows healthy status, relative sync time, and a single account count", async () => {
    mount();
    const item = await row();
    expect(screen.getByText("1 connected")).toBeInTheDocument();
    expect(within(item).getByRole("status")).toHaveTextContent("Synced 5 min ago");
    expect(within(item).getByRole("button", { name: "Sync now" })).not.toHaveTextContent("Sync now");
    expect(within(item).getByLabelText("Connected")).toHaveClass("bg-sea");
    expect(screen.queryByText("internal-platform-id")).not.toBeInTheDocument();
    expect(screen.queryByText("private-namespace")).not.toBeInTheDocument();
    expect(screen.queryByText("Mode")).not.toBeInTheDocument();
    expect(screen.getByTitle(/Oct 5, 2026, 2:55 PM AEDT/)).toBeInTheDocument();
  });
  it("shows multiple accounts and syncs only the selected one", async () => {
    mount([demo, account, { ...account, id: 3, display_name: "second@example.invalid" }]);
    vi.mocked(apiSync).mockResolvedValue({ detail: "Requested", run_id: 8, status: "queued" });
    const second = await row("second@example.invalid");
    expect(screen.getByText("2 connected")).toBeInTheDocument();
    fireEvent.click(within(second).getByRole("button", { name: "Sync now" }));
    await waitFor(() => expect(apiSync).toHaveBeenCalledWith(3));
    expect(apiSync).toHaveBeenCalledTimes(1);
  });
  it.each(["queued", "started"] as const)("disables repeated sync while %s", async (status) => {
    mount([demo, { ...account, sync: { ...run, status } }]);
    const item = await row();
    expect(within(item).getByRole("button", { name: "Syncing..." })).toBeDisabled();
    expect(within(item).getByRole("status")).toHaveTextContent("4 received");
    expect(apiSync).not.toHaveBeenCalled();
  });
  it("locks the selected row while the sync request is in flight", async () => {
    mount();
    let resolve!: (value: Awaited<ReturnType<typeof apiSync>>) => void;
    vi.mocked(apiSync).mockImplementation(() => new Promise((done) => { resolve = done; }));
    fireEvent.click(within(await row()).getByRole("button", { name: "Sync now" }));
    expect(await screen.findByRole("button", { name: "Syncing..." })).toBeDisabled();
    resolve({ detail: "Requested", run_id: 8, status: "queued" });
    await waitFor(() => expect(screen.getByRole("button", { name: "Sync now" })).toBeEnabled());
  });
  it("shows sync failure in red and offers retry without reauthorization", async () => {
    mount([demo, { ...account, status: "error", sync: { ...run, status: "failed", error_message: "Mailbox temporarily unavailable" } }]);
    const item = await row();
    expect(within(item).getByRole("status")).toHaveTextContent("Sync failed \u00b7 Mailbox temporarily unavailable");
    expect(within(item).getByLabelText("Sync failed")).toHaveClass("bg-berry");
    expect(within(item).getByRole("button", { name: "Sync now" })).toBeEnabled();
    expect(within(item).queryByRole("button", { name: "Reconnect" })).not.toBeInTheDocument();
  });
  it("shows reauthorization in amber and reconnects the correct account", async () => {
    mount([demo, { ...account, authorization_status: "reauth_required", status: "error", sync: { ...run, status: "failed" } }]);
    vi.mocked(startOAuthConnection).mockResolvedValue({ authorization_url: "" } as Awaited<ReturnType<typeof startOAuthConnection>>);
    const item = await row();
    expect(within(item).getByLabelText("Reconnect required")).toHaveClass("bg-saffron");
    expect(within(item).getByRole("status")).toHaveTextContent("Reconnect required");
    expect(screen.queryByText("1 connected")).not.toBeInTheDocument();
    fireEvent.click(within(item).getByRole("button", { name: "Reconnect" }));
    await waitFor(() => expect(startOAuthConnection).toHaveBeenCalledWith(2));
    expect(apiSync).not.toHaveBeenCalled();
  });
  it("adds an account through the neutral OAuth launcher, not an existing account", async () => {
    mount();
    vi.mocked(startOAuthConnection).mockResolvedValue({ authorization_url: "" } as Awaited<ReturnType<typeof startOAuthConnection>>);
    fireEvent.click(within(await screen.findByRole("article", { name: "Gmail" })).getByRole("button", { name: "Add account" }));
    await waitFor(() => expect(startOAuthConnection).toHaveBeenCalledWith(1));
    expect(startOAuthConnection).not.toHaveBeenCalledWith(2);
  });
  it.each([{ data: [] }, { data: [demo] }, { data: [{ ...account, authorization_status: "revoked" as const }] }])("keeps the add-account entry in the empty state (%j)", async ({ data }) => {
    mount(data);
    expect(await screen.findByText("No Gmail accounts connected")).toBeInTheDocument();
    expect(screen.queryByText(/\d+ connected/)).not.toBeInTheDocument();
    expect(within(screen.getByRole("article", { name: "Gmail" })).getByRole("button", { name: "Add account" })).toBeEnabled();
  });
  it("reports a missing launcher instead of reconnecting a real account", async () => {
    mount([account]);
    fireEvent.click(within(await screen.findByRole("article", { name: "Gmail" })).getByRole("button", { name: "Add account" }));
    expect(await screen.findByText("Gmail setup is unavailable. Refresh and try again.")).toBeInTheDocument();
    expect(startOAuthConnection).not.toHaveBeenCalled();
  });
  it("does not count a disconnected account as connected", async () => {
    mount([demo, { ...account, status: "disconnected" }]);
    expect(within(await row()).getByRole("button", { name: "Reconnect" })).toBeEnabled();
    expect(screen.queryByText("1 connected")).not.toBeInTheDocument();
  });
  it("preserves the selected-account disconnect confirmation and cancel", async () => {
    mount();
    const item = await row();
    more(item);
    fireEvent.click(within(item).getByRole("button", { name: "Disconnect" }));
    expect(within(screen.getByRole("dialog")).getByText("Existing imports and tasks will remain.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(disconnectSource).not.toHaveBeenCalled();
    more(item);
    fireEvent.click(within(item).getByRole("button", { name: "Disconnect" }));
    vi.mocked(disconnectSource).mockResolvedValue({ ...account, authorization_status: "revoked" });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Disconnect" }));
    await waitFor(() => expect(disconnectSource).toHaveBeenCalledWith(2));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });
  it("locks actions while provider revocation is pending", async () => {
    mount([demo, { ...account, authorization_status: "revocation_pending", status: "disconnected" }]);
    const item = await row();
    expect(within(item).getByRole("button", { name: "Disconnecting..." })).toBeDisabled();
    more(item);
    expect(within(item).getByRole("button", { name: "Disconnect" })).toBeDisabled();
  });
  it("keeps demo controls folded and separate from real accounts", async () => {
    mount([demo, account, { ...demo, id: 4, provider: "outlook", display_name: "Outlook" }]);
    await row();
    const summary = screen.getByText("Demo sources");
    expect(summary.closest("details")).not.toHaveAttribute("open");
    expect(within(await row()).queryByRole("button", { name: /Demo/ })).not.toBeInTheDocument();
    fireEvent.click(summary);
    const source = screen.getByRole("listitem", { name: "Outlook demo source" });
    vi.mocked(mockConnect).mockResolvedValue(demo);
    fireEvent.click(within(source).getByRole("button", { name: "Demo connect" }));
    await waitFor(() => expect(mockConnect).toHaveBeenCalledWith(4));
    vi.mocked(mockSync).mockResolvedValue({ raw_item_id: 1, created: true, connection: demo });
    await waitFor(() => expect(within(source).getByRole("button", { name: "Demo sync" })).toBeEnabled());
    fireEvent.click(within(source).getByRole("button", { name: "Demo sync" }));
    await waitFor(() => expect(mockSync).toHaveBeenCalledWith(4));
    expect(screen.getAllByText("Coming soon")).toHaveLength(1);
    for (const card of screen.getAllByRole("article")) expect(within(card).queryByText(/Mock|Demo connect|Demo sync/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Coming soon" })).not.toBeInTheDocument();
  });
  it("moves sync statistics into the menu and still reports operation errors", async () => {
    mount([demo, { ...account, sync: run }]);
    await row();
    expect(screen.getByText("3 imported, 1 skipped")).not.toBeVisible();
    more(await row());
    expect(screen.getByText("3 imported, 1 skipped")).toBeVisible();
    more(await row());
    vi.mocked(apiSync).mockRejectedValue(new Error("Could not request sync. Try again."));
    fireEvent.click(screen.getByRole("button", { name: "Sync now" }));
    expect(await screen.findByText("Could not request sync. Try again.")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Sync now" })).toBeEnabled();
  });
  it("shows OAuth configuration errors", async () => {
    mount([demo]);
    vi.mocked(startOAuthConnection).mockRejectedValue(new Error("Missing OAuth settings: SOURCE_TOKEN_ENCRYPTION_KEYS"));
    fireEvent.click(within(await screen.findByRole("article", { name: "Gmail" })).getByRole("button", { name: "Add account" }));
    expect(await screen.findByText("Missing OAuth settings: SOURCE_TOKEN_ENCRYPTION_KEYS")).toBeInTheDocument();
  });
  it("closes the action menu on Escape", async () => {
    mount();
    const item = await row();
    more(item);
    const summary = within(item).getByText("", { selector: "summary" });
    expect(summary.closest("details")).toHaveAttribute("open");
    fireEvent.keyDown(summary, { key: "Escape" });
    expect(summary.closest("details")).not.toHaveAttribute("open");
    expect(summary).toHaveFocus();
  });
  it("closes the menu on an outside click", async () => {
    mount();
    const item = await row();
    more(item);
    const summary = within(item).getByText("", { selector: "summary" });
    fireEvent.pointerDown(document.body);
    expect(summary.closest("details")).not.toHaveAttribute("open");
  });
  it("truncates a long mailbox address with the full address on hover", async () => {
    const email = "very-long-mailbox-name".repeat(12) + "@example.invalid";
    mount([demo, { ...account, display_name: email }]);
    const item = await row(email);
    expect(within(item).getByText(email)).toHaveClass("truncate");
    expect(within(item).getByText(email)).toHaveAttribute("title", email);
    expect(item).toHaveClass("min-w-0");
  });
});

describe("task extraction engine", () => {
  it("shows the API engine, its model and recent cache use", async () => {
    mount();
    const panel = await screen.findByRole("region", { name: "Task extraction engine" });
    expect(await within(panel).findByRole("heading", { name: "DeepSeek" })).toBeInTheDocument();
    expect(within(panel).getByText("API")).toBeInTheDocument();
    expect(within(panel).getByText("deepseek-flash · api.deepseek.com")).toBeInTheDocument();
    expect(within(panel).getByText("90%")).toBeInTheDocument();
    expect(within(panel).getByText("Ready")).toBeInTheDocument();
  });
  it("splits usage into text and images", async () => {
    const tokens = { prompt_cache_hit_tokens: 0, prompt_cache_miss_tokens: 12000, completion_tokens: 0 };
    mount([demo, account], { ...engine, usage: { ...engine.usage, images: { read: 5, read_with_text: 2, tokens, estimated_cost_usd: 0.003 } } });
    const usage = await screen.findByLabelText("Usage by kind");
    expect(within(usage).getByText("10.5K tokens · US$0.001")).toBeInTheDocument();
    expect(within(usage).getByText("5 read · 12K tokens · US$0.003 · 2 counted in text")).toBeInTheDocument();
  });
  it("labels a local model and a missing key clearly", async () => {
    mount([demo, account], { ...engine, text: { ...engine.text, provider: "gliner", label: "GLiNER", kind: "local", model: "urchade/gliner_small-v2.1", host: "", judges_relevance: false } });
    const panel = await screen.findByRole("region", { name: "Task extraction engine" });
    expect(await within(panel).findByText("Local model")).toBeInTheDocument();
    expect(within(panel).getByText(/Runs entirely on this machine/)).toBeInTheDocument();
    cleanup();
    mount([demo, account], { ...engine, text: { ...engine.text, ready: false } });
    // With no key and no local model nothing can run, so no engine is named as in use.
    const unset = await screen.findByRole("region", { name: "Task extraction engine" });
    expect(await within(unset).findByRole("heading", { name: "No engine in use" })).toBeInTheDocument();
    expect(within(unset).getByText("Not set up")).toBeInTheDocument();
    expect(within(unset).queryByRole("heading", { name: "DeepSeek" })).not.toBeInTheDocument();
    expect(within(unset).getByText("None yet", { selector: "span" })).toBeInTheDocument();
  });
  it("names the current engine next to a clear switch button that opens the settings", async () => {
    vi.mocked(fetchAiSettings).mockResolvedValue({ provider: "deepseek", image_provider: "", chosen_by_user: false, server_default: "deepseek", local_enabled: false, ocr_available: false, ocr_status: "unavailable", local_model_status: "unavailable", providers: [] });
    mount();
    const panel = await screen.findByRole("region", { name: "Task extraction engine" });
    expect(await within(panel).findByText("Current engine")).toBeInTheDocument();
    expect(within(panel).getByText("DeepSeek · deepseek-flash", { exact: false })).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: "Switch engine (API / local model)" }));
    expect(await within(panel).findByRole("radiogroup", { name: "Engine type" })).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(within(panel).getByRole("button", { name: "Switch engine (API / local model)" })).toBeInTheDocument();
  });
});
