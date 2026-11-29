import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { TimeConflictDetails, TaskSourceLine, TaskTiming } from "./TaskDisplay";
import type { TaskEvidence } from "../types/api";

const evidence: TaskEvidence = { id: 1, raw_item: 1, provider: "gmail", source_label: "Gmail", raw_item_subject: "Invitation", excerpt: "Please attend", created_at: "2026-10-05T00:00Z", permalink: "https://mail.google.com/mail/u/0/#all/abc", sender: { name: "Alex", email: "alex@example.test", is_self: false }, account: { id: 5, label: "work@example.test", email: "work@example.test" } };
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", { configurable: true, value: function () { this.setAttribute("open", ""); } });
  Object.defineProperty(HTMLDialogElement.prototype, "close", { configurable: true, value: function () { this.removeAttribute("open"); } });
});
afterEach(cleanup);

describe("task display components", () => {
  it("uses sender name and connected mailbox, and opens original mail in the correct account", () => {
    render(<TaskSourceLine evidence={[evidence]} />);
    expect(screen.getByRole("link")).toHaveTextContent("From Alex \u00b7 Gmail");
    expect(screen.getByRole("link")).toHaveAttribute("href", "https://mail.google.com/mail/?authuser=work%40example.test#all/abc");
    expect(screen.getByText("work@example.test")).toBeInTheDocument();
  });
  it("falls back to email and renders From you only with an explicit ownership signal", () => {
    const { rerender } = render(<TaskSourceLine evidence={[{ ...evidence, sender: { ...evidence.sender!, name: "" } }]} />);
    expect(screen.getByRole("link")).toHaveTextContent("From alex@example.test");
    rerender(<TaskSourceLine evidence={[{ ...evidence, sender: { ...evidence.sender!, is_self: true } }]} />);
    expect(screen.getByRole("link")).toHaveTextContent("From you");
  });
  it("opens local evidence when there is no safe original link, and closes without editing", () => {
    render(<TaskSourceLine evidence={[{ ...evidence, permalink: "javascript:alert(1)" }]} />);
    fireEvent.click(screen.getByRole("button", { name: /From Alex/ }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Please attend");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Close source evidence" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
  it("shows all evidence for merged tasks rather than choosing one original email", () => {
    render(<TaskSourceLine evidence={[evidence, { ...evidence, id: 2, excerpt: "Follow-up", account: { id: 6, label: "home@example.test", email: "home@example.test" } }]} />);
    fireEvent.click(screen.getByRole("button", { name: /2|sources/ }));
    expect(screen.getByRole("dialog")).toHaveTextContent("Follow-up");
    expect(screen.getByRole("dialog")).toHaveTextContent("home@example.test");
  });
  it("distinguishes manual tasks and unknown imported authors", () => {
    const { rerender } = render(<TaskSourceLine evidence={[]} createdByAI={false} />);
    expect(screen.getByText("Manually created")).toBeInTheDocument();
    rerender(<TaskSourceLine evidence={[{ ...evidence, sender: undefined }]} />);
    expect(screen.getByRole("link")).toHaveTextContent("Imported \u00b7 Gmail");
  });
  it("shows converted local time and a source-timezone row only when different", () => {
    const task = { starts_at: "2026-10-08T03:00Z", ends_at: "2026-10-08T04:00Z", due_at: null, due_date: null, time_interpretation: { source_timezone: "Europe/London", timezone_basis: "explicit" } };
    const { rerender } = render(<TaskTiming task={task} timeZone="Australia/Sydney" />);
    expect(screen.getByText("2:00 \u2013 3:00 PM AEDT")).toBeInTheDocument();
    expect(screen.getByText(/Europe\/London/)).toHaveTextContent("Oct 8, 2026, 4:00 \u2013 5:00 AM BST");
    rerender(<TaskTiming task={{ ...task, time_interpretation: { source_timezone: "Australia/Sydney" } }} timeZone="Australia/Sydney" />);
    expect(screen.queryByText(/Europe\/London/)).not.toBeInTheDocument();
  });
  it("wraps long sender and mailbox text without nested interactive elements", () => {
    render(<TaskSourceLine evidence={[{ ...evidence, sender: { ...evidence.sender!, name: "A".repeat(200) } }]} />);
    expect(screen.getByRole("link").querySelector("span span")).toHaveClass("[overflow-wrap:anywhere]");
    expect(screen.getByRole("link").querySelector("button,a")).toBeNull();
  });
});


it("shows all conflicting source statements and clears the active warning after confirmation", () => {
  const interpretation = { time_conflict_evidence: ["明天（25号）给我ppt", "记得24号给我ppt"] };
  const { rerender } = render(<TimeConflictDetails interpretation={interpretation} />);
  expect(screen.getByRole("region", { name: "Time conflict" })).toHaveTextContent("No time has been scheduled");
  expect(screen.getByText("明天（25号）给我ppt")).toBeInTheDocument();
  expect(screen.getByText("记得24号给我ppt")).toBeInTheDocument();
  rerender(<TimeConflictDetails interpretation={{ ...interpretation, timezone_basis: "user_confirmed" }} />);
  expect(screen.queryByRole("region", { name: "Time conflict" })).not.toBeInTheDocument();
});
