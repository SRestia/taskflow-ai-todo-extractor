import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { SidebarClock } from "./SidebarClock";
import { setLanguage } from "../lib/i18n";

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-10-20T01:34:55.250Z"));
});
afterEach(() => { cleanup(); setLanguage("en"); vi.useRealTimers(); });

it("updates at the second boundary and follows the planning time zone", () => {
  const view = render(<SidebarClock timeZone="Australia/Sydney" />);
  expect(screen.getByText("12:34:55")).toBeInTheDocument();
  act(() => { vi.advanceTimersByTime(749); });
  expect(screen.getByText("12:34:55")).toBeInTheDocument();
  act(() => { vi.advanceTimersByTime(1); });
  expect(screen.getByText("12:34:56")).toBeInTheDocument();
  act(() => { vi.advanceTimersByTime(4000); });
  expect(screen.getByText("12:35:00")).toBeInTheDocument();
  view.rerender(<SidebarClock timeZone="UTC" />);
  expect(screen.getByText("01:35:00")).toBeInTheDocument();
  view.unmount();
  expect(vi.getTimerCount()).toBe(0);
});

it("resynchronizes immediately when returning after sleep or an inactive window", () => {
  render(<SidebarClock timeZone="Australia/Sydney" />);
  vi.setSystemTime(new Date("2026-10-20T04:08:21Z"));
  fireEvent.focus(window);
  expect(screen.getByText("15:08:21")).toBeInTheDocument();
  act(() => { vi.advanceTimersByTime(1000); });
  expect(screen.getByText("15:08:22")).toBeInTheDocument();
});

it("changes the date and weekday at midnight in the planning time zone", () => {
  vi.setSystemTime(new Date("2026-10-20T12:59:59.500Z"));
  render(<SidebarClock timeZone="Australia/Sydney" />);
  expect(screen.getByText("23:59:59")).toBeInTheDocument();
  expect(screen.getByText("Tue, 20 Oct 2026")).toBeInTheDocument();
  act(() => { vi.advanceTimersByTime(500); });
  expect(screen.getByText("00:00:00")).toBeInTheDocument();
  expect(screen.getByText("Wed, 21 Oct 2026")).toBeInTheDocument();
  act(() => { setLanguage("zh"); });
  expect(screen.getByText("2026年10月21日 周三")).toBeInTheDocument();
});
