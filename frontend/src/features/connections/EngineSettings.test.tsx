import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchAiSettings, fetchLocalModel, fetchLocalOcr, installLocalModel, installLocalOcr, removeLocalModel, removeLocalOcr, updateAiSettings, verifyAiKey } from "../../lib/api";
import type { AddonStatus, AiProviderOption, AiSettings } from "../../types/api";
import { EngineSettings } from "./EngineSettings";

vi.mock("../../lib/api", () => ({
  fetchAiSettings: vi.fn(), updateAiSettings: vi.fn(), verifyAiKey: vi.fn(),
  fetchLocalModel: vi.fn(), installLocalModel: vi.fn(), removeLocalModel: vi.fn(),
  fetchLocalOcr: vi.fn(), installLocalOcr: vi.fn(), removeLocalOcr: vi.fn(),
}));

const api = (id: AiProviderOption["id"], label: string, model: string, extra: Partial<AiProviderOption> = {}): AiProviderOption => ({
  id, label, kind: "api", host: `api.${id}.com`, model, default_model: model, suggested_models: [model], key_source: "none", key_hint: "", key_url: "https://example.invalid/keys", ...extra,
});
const settings: AiSettings = {
  provider: "deepseek", image_provider: "", chosen_by_user: false, server_default: "deepseek", local_enabled: true,
  ocr_available: false, ocr_status: "not_installed", local_model_status: "not_installed",
  providers: [
    api("deepseek", "DeepSeek", "deepseek-flash", { key_source: "server" }),
    api("openai", "OpenAI GPT", "gpt-5-mini"),
    api("anthropic", "Claude", "claude-opus-5-5", { key_source: "user", key_hint: "abcd" }),
    { ...api("qwen35", "Qwen3.5 (local)", "Qwen3.5-4B (Q4_K_M)"), kind: "local", available: false },
  ],
};
const notInstalled: AddonStatus = { status: "not_installed", size_bytes: 0, install: null };
const job = (extra: Partial<NonNullable<AddonStatus["install"]>>): AddonStatus["install"] => ({
  status: "running", stage: "download", percent: 46, completed_bytes: 1.4e9, total_bytes: 2.8e9, message: "Downloading the model.", updated_at: "2026-10-30T09:00:00Z", ...extra,
});

let client: QueryClient;
beforeEach(() => {
  vi.clearAllMocks();
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  vi.mocked(fetchAiSettings).mockResolvedValue(settings);
  vi.mocked(fetchLocalModel).mockResolvedValue(notInstalled);
  vi.mocked(fetchLocalOcr).mockResolvedValue(notInstalled);
});
afterEach(() => { cleanup(); client.clear(); });
const mount = (onClose = vi.fn()) => render(<QueryClientProvider client={client}><EngineSettings onClose={onClose} /></QueryClientProvider>);
const remount = () => { cleanup(); client.clear(); return mount(); };
const card = async (name: string) => within(await screen.findByRole("region", { name }));
const openLocal = async () => fireEvent.click(await screen.findByRole("radio", { name: /Local \(private\)/ }));

describe("engine settings: API tab", () => {
  it("shows text and images as two separate cards, and what is in use", async () => {
    mount();
    expect(await screen.findByRole("radio", { name: /API \(default\)/ })).toHaveAttribute("aria-checked", "true");
    const inUse = screen.getByLabelText("In use now");
    expect(inUse).toHaveTextContent("Text and PDFs: DeepSeek");
    expect(inUse).toHaveTextContent("Images: same as text (DeepSeek)");
    const text = await card("Text and PDFs");
    expect(text.getByRole("radio", { name: /DeepSeek/ })).toHaveTextContent("Server key");
    expect(text.getByRole("radio", { name: /OpenAI GPT/ })).toHaveTextContent("No key yet");
    expect(text.getByRole("radio", { name: /Claude/ })).toHaveTextContent("Your key ••••abcd");
    const images = await card("Images");
    expect(images.getByRole("radio", { name: /Same as text/ })).toHaveAttribute("aria-checked", "true");
    expect(images.queryByRole("radio", { name: /Local OCR/ })).not.toBeInTheDocument();
  });

  it("needs a key before switching text to a provider without one, then saves it", async () => {
    const onClose = vi.fn();
    vi.mocked(updateAiSettings).mockResolvedValue({ ...settings, provider: "openai" });
    mount(onClose);
    fireEvent.click((await card("Text and PDFs")).getByRole("radio", { name: /OpenAI GPT/ }));
    const use = screen.getByRole("button", { name: "Use OpenAI GPT" });
    expect(use).toBeDisabled();
    fireEvent.change(screen.getByLabelText("API key"), { target: { value: " sk-test-only-0000 " } });
    fireEvent.change(screen.getByLabelText("Model"), { target: { value: "gpt-5" } });
    fireEvent.click(use);
    await waitFor(() => expect(updateAiSettings).toHaveBeenCalledWith({ provider: "openai", model: "gpt-5", api_key: "sk-test-only-0000" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("checks and removes a saved key", async () => {
    vi.mocked(verifyAiKey).mockResolvedValue({ ok: false, message: "Claude rejected the API key." });
    vi.mocked(updateAiSettings).mockResolvedValue(settings);
    mount();
    fireEvent.click((await card("Text and PDFs")).getByRole("radio", { name: /Claude/ }));
    fireEvent.click(screen.getByRole("button", { name: "Check key" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Claude rejected the API key.");
    fireEvent.click(screen.getByRole("button", { name: "Remove my key" }));
    await waitFor(() => expect(updateAiSettings).toHaveBeenCalledWith({ provider: "anthropic", clear_key: true }));
  });

  it("chooses another API for images, asking for its key", async () => {
    vi.mocked(updateAiSettings).mockResolvedValue({ ...settings, image_provider: "openai" });
    mount();
    fireEvent.click((await card("Images")).getByRole("radio", { name: /OpenAI GPT/ }));
    const save = screen.getByRole("button", { name: "Save image engine" });
    expect(save).toBeDisabled();
    expect(screen.getByText("Images are sent to api.openai.com with model gpt-5-mini.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("OpenAI GPT API key for images"), { target: { value: "sk-test-only-1111" } });
    fireEvent.click(save);
    await waitFor(() => expect(updateAiSettings).toHaveBeenCalledWith({ image_provider: "openai", api_key: "sk-test-only-1111" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved.");
  });

  it("names no engine as in use when nothing can run", async () => {
    vi.mocked(fetchAiSettings).mockResolvedValue({ ...settings, providers: settings.providers.map((item) => item.id === "deepseek" ? { ...item, key_source: "none" } : item) });
    mount();
    const inUse = await screen.findByLabelText("In use now");
    expect(inUse).toHaveTextContent("Text and PDFs: none yet");
    expect(inUse).toHaveTextContent("Images: none yet");
    expect((await card("Text and PDFs")).queryByText("In use")).not.toBeInTheDocument();
    const images = await card("Images");
    expect(images.queryByText("In use")).not.toBeInTheDocument();
    expect(images.getByRole("radio", { name: /Same as text/ })).toHaveTextContent("No text engine yet");
  });

  it("can stop reading images", async () => {
    vi.mocked(updateAiSettings).mockResolvedValue({ ...settings, image_provider: "off" });
    mount();
    fireEvent.click((await card("Images")).getByRole("radio", { name: /Don't read images/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save image engine" }));
    await waitFor(() => expect(updateAiSettings).toHaveBeenCalledWith({ image_provider: "off" }));
  });
});

describe("engine settings: Local tab", () => {
  it("holds exactly the two add-ons, Qwen3.5 for text and local OCR for images", async () => {
    mount();
    await openLocal();
    expect(await screen.findByRole("heading", { name: "Text and PDFs: Qwen3.5" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Images: local OCR" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Install Qwen3.5" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Install Local OCR" })).toBeInTheDocument();
    expect(screen.queryByText(/Ollama/)).not.toBeInTheDocument();
    expect(screen.queryByRole("radiogroup", { name: "API provider" })).not.toBeInTheDocument();
  });

  it("installs the local model with its steps and a progress bar", async () => {
    vi.mocked(installLocalModel).mockResolvedValue({ ...notInstalled, install: job({}) });
    mount();
    await openLocal();
    fireEvent.click(await screen.findByRole("button", { name: "Install Qwen3.5" }));
    await waitFor(() => expect(installLocalModel).toHaveBeenCalled());
    const progress = await screen.findByRole("status", { name: "Qwen3.5 install progress" });
    expect(progress).toHaveTextContent("1.Download2.Unpack3.Test");
    expect(progress).toHaveTextContent("46%");
    expect(progress).toHaveTextContent("1.4 GB / 2.8 GB");
    expect(screen.getByRole("progressbar", { name: "Qwen3.5 install progress" })).toHaveAttribute("aria-valuenow", "46");
  });

  it("explains a failed install that was cleaned up, and installs again", async () => {
    vi.mocked(fetchLocalModel).mockResolvedValue({ ...notInstalled, install: job({ status: "failed", message: "Downloading the model failed. Check the internet connection. Everything it downloaded was removed; you can install again." }) });
    mount();
    await openLocal();
    expect(await screen.findByRole("alert")).toHaveTextContent("Everything it downloaded was removed");
    expect(screen.getByRole("button", { name: "Install again" })).toBeEnabled();
  });

  it("uses an installed add-on, and removes it only when not in use", async () => {
    vi.mocked(fetchLocalModel).mockResolvedValue({ status: "ready", size_bytes: 2.8e9, install: job({ status: "succeeded", percent: 100 }) });
    vi.mocked(fetchLocalOcr).mockResolvedValue({ status: "ready", size_bytes: 2.0e9, install: null });
    vi.mocked(fetchAiSettings).mockResolvedValue({ ...settings, ocr_available: true, ocr_status: "ready", local_model_status: "ready" });
    vi.mocked(updateAiSettings).mockResolvedValue({ ...settings, provider: "qwen35", local_model_status: "ready" });
    vi.mocked(removeLocalOcr).mockResolvedValue(notInstalled);
    mount();
    await openLocal();
    const text = await card("Text and PDFs");
    expect(await text.findByText("Installed (2.8 GB)")).toBeInTheDocument();
    fireEvent.click(text.getByRole("button", { name: "Use for text" }));
    await waitFor(() => expect(updateAiSettings).toHaveBeenCalledWith({ provider: "qwen35" }));

    const images = await card("Images");
    fireEvent.click(await images.findByRole("button", { name: "Remove Local OCR" }));
    await waitFor(() => expect(removeLocalOcr).toHaveBeenCalled());

    vi.mocked(fetchAiSettings).mockResolvedValue({ ...settings, provider: "qwen35", image_provider: "ocr", ocr_available: true, ocr_status: "ready", local_model_status: "ready" });
    vi.mocked(fetchLocalOcr).mockResolvedValue({ status: "ready", size_bytes: 2.0e9, install: null });
    remount();
    expect(await screen.findByRole("radio", { name: /Local \(private\)/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Both text and images are read on this computer: nothing is sent out.")).toBeInTheDocument();
    // An add-on in use can still be removed; the page says what it switches back to.
    expect(await screen.findByText("Removing it switches text back to an API engine.")).toBeInTheDocument();
    vi.mocked(removeLocalModel).mockResolvedValue(notInstalled);
    fireEvent.click(screen.getByRole("button", { name: "Remove Qwen3.5" }));
    await waitFor(() => expect(removeLocalModel).toHaveBeenCalled());
  });

  it("installs local OCR and offers it for images", async () => {
    vi.mocked(installLocalOcr).mockResolvedValue({ ...notInstalled, install: job({ stage: "models", percent: 85 }) });
    mount();
    await openLocal();
    fireEvent.click(await screen.findByRole("button", { name: "Install Local OCR" }));
    const progress = await screen.findByRole("status", { name: "Local OCR install progress" });
    expect(progress).toHaveTextContent("Download models");
    expect(progress).toHaveTextContent("85%");
  });

  it("explains why the cloud has no local engines", async () => {
    vi.mocked(fetchAiSettings).mockResolvedValue({ ...settings, local_enabled: false, ocr_status: "unavailable", local_model_status: "unavailable" });
    mount();
    await openLocal();
    expect(await screen.findByText(/Local engines are not available on this server/)).toBeInTheDocument();
    expect(screen.getByText(/Start-TaskFlow.cmd/)).toBeInTheDocument();
    expect(fetchLocalModel).not.toHaveBeenCalled();
    expect(fetchLocalOcr).not.toHaveBeenCalled();
  });
});
