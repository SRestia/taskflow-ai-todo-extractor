import type { Priority, Provider, TaskStatus } from "../types/api";
import { t } from "./i18n";

// Signal colours appear as text and hairlines only, never as filled blocks.
export const priorityClass: Record<Priority, string> = {
  urgent: "bg-berry/10 text-berry",
  high: "bg-saffron/15 text-saffron",
  normal: "bg-sea/10 text-sea",
};

export const priorityDot: Record<Priority, string> = {
  urgent: "bg-berry",
  high: "bg-saffron",
  normal: "bg-sea",
};

export const sourceClass: Record<Provider, string> = {
  gmail: "bg-mist text-steel",
  outlook: "bg-mist text-steel",
  teams: "bg-mist text-steel",
  slack: "bg-mist text-steel",
  zoom: "bg-mist text-steel",
};

// Getters so every read follows the current language.
export const statusLabel: Record<TaskStatus, string> = {
  get todo() { return t("Todo", "待办"); },
  get needs_review() { return t("Needs review", "待确认"); },
  get completed() { return t("Completed", "已完成"); },
  get dismissed() { return t("Dismissed", "已删除"); },
};

export const priorityLabel: Record<Priority, string> = {
  get urgent() { return t("Urgent", "紧急"); },
  get high() { return t("High", "高"); },
  get normal() { return t("Normal", "普通"); },
};

export const statusClass: Record<TaskStatus, string> = {
  todo: "bg-mist text-steel",
  needs_review: "bg-saffron/15 text-saffron",
  completed: "bg-sea/10 text-sea",
  dismissed: "bg-mist text-faint",
};
