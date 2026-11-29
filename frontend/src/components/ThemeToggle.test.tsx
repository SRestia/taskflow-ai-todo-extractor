import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ThemeToggle } from "./ThemeToggle";

afterEach(() => {
  cleanup();
  delete document.documentElement.dataset.theme;
  localStorage.clear();
});

describe("theme toggle", () => {
  it("switches between day and night and remembers the choice", () => {
    render(<ThemeToggle />);
    fireEvent.click(screen.getByRole("button", { name: "Switch to night theme" }));
    expect(document.documentElement.dataset.theme).toBe("night");
    expect(localStorage.getItem("taskflow-theme")).toBe("night");
    fireEvent.click(screen.getByRole("button", { name: "Switch to day theme" }));
    expect(document.documentElement.dataset.theme).toBe("day");
    expect(localStorage.getItem("taskflow-theme")).toBe("day");
  });
});
