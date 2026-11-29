import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ManualPage } from "./ManualPage";

function showManual(url = "/manual") {
  const router = createMemoryRouter([{ path: "/manual", element: <ManualPage /> }], { initialEntries: [url] });
  render(<RouterProvider router={router} />);
  return router;
}

describe("native manual", () => {
  beforeEach(() => { vi.spyOn(window, "scrollTo").mockImplementation(() => {}); });

  it("opens a chapter from the overview and returns using browser history", async () => {
    const router = showManual();
    fireEvent.click(screen.getByRole("link", { name: /Google \/ Gmail/ }));
    expect(await screen.findByRole("heading", { name: "Connect Gmail" })).toHaveFocus();
    expect(screen.getByRole("img", { name: /English Gmail API service details/ })).toHaveAttribute("src", "/guides/connect-accounts/images/google-02-gmail-api.png");
    await router.navigate(-1);
    expect(await screen.findByRole("heading", { name: "Your accounts. Your workspace." })).toBeInTheDocument();
  });

  it("supports provider deep links, chapter selection and cross-chapter instructions", async () => {
    showManual("/manual#slack");
    expect(screen.getByRole("heading", { name: "Connect your workspace" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "section 7" }));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "Choose a manual chapter" })).toHaveValue("activate"));
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "zoom" } });
    expect(await screen.findByRole("heading", { name: "Connect meetings and transcripts" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Printable manual" })).toHaveAttribute("href", "/guides/connect-accounts/index.html#zoom");
  });

  it("keeps previous/next navigation within the manual", async () => {
    showManual("/manual#gmail");
    expect(screen.getByRole("link", { name: "Previous guide Verify & disconnect" })).toHaveAttribute("href", "/manual#verify");
    expect(screen.getByRole("link", { name: "Google / Gmail" })).toHaveAttribute("aria-current", "page");
    fireEvent.click(screen.getByRole("link", { name: "Next guide Slack" }));
    expect(await screen.findByRole("heading", { name: "Connect your workspace" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("link", { name: "All guides" }));
    expect(await screen.findByRole("navigation", { name: "Manual chapters" })).toBeInTheDocument();
  });

  it("returns to the overview at both ends of the chapter sequence", async () => {
    showManual("/manual#start");
    expect(screen.getByRole("link", { name: "Overview All guides" })).toHaveAttribute("href", "/manual");
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "sources" } });
    const finish = await screen.findByRole("link", { name: "Finished reading Back to all guides" });
    expect(screen.queryByRole("link", { name: /^Next guide/ })).not.toBeInTheDocument();
    fireEvent.click(finish);
    expect(await screen.findByRole("navigation", { name: "Manual chapters" })).toBeInTheDocument();
  });

  it("offers the overview for unknown chapter links", () => {
    showManual("/manual#missing");
    expect(screen.getByRole("navigation", { name: "Manual chapters" })).toBeInTheDocument();
  });

  it("preserves line breaks when users copy setup commands", () => {
    showManual("/manual#local");
    const command = screen.getByText(/docker compose up -d --build/);
    expect(command.textContent).toBe("docker compose up -d --build\ndocker compose ps\ncurl.exe http://localhost:5173/api/health/");
  });
});
