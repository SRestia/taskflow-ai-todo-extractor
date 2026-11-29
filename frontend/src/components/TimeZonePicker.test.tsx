import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { TimeZonePicker } from "./TimeZonePicker";

describe("TimeZonePicker", () => {
  it("finds a time zone by city alias and selects it", () => {
    const onChange = vi.fn();
    render(<TimeZonePicker value="Australia/Sydney" onChange={onChange} label="Planning time zone" />);

    const input = screen.getByRole("combobox", { name: "Planning time zone" });
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "Beijing" } });
    fireEvent.click(screen.getByRole("option", { name: "Beijing, China (Asia/Shanghai)" }));

    expect(onChange).toHaveBeenCalledWith("Asia/Shanghai");
    expect(input).toHaveAttribute("aria-expanded", "false");
  });

  it("shows Beijing in the selected value while keeping the IANA time zone", () => {
    render(<TimeZonePicker value="Asia/Shanghai" onChange={vi.fn()} label="Planning time zone" />);

    expect(screen.getByRole("combobox", { name: "Planning time zone" })).toHaveValue("Beijing, China (Asia/Shanghai)");
  });

  it("supports keyboard selection and keeps the current zone when search has no results", () => {
    const onChange = vi.fn();
    render(<TimeZonePicker value="Australia/Sydney" onChange={onChange} label="Planning time zone" />);

    const input = screen.getByRole("combobox", { name: "Planning time zone" });
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: "not-a-time-zone" } });
    expect(screen.getByText("No matching time zones")).toBeInTheDocument();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.change(input, { target: { value: "Asia/Tokyo" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).toHaveBeenCalledWith("Asia/Tokyo");
  });
});
