import type { QueryClient } from "@tanstack/react-query";
import type { ProcessingStatus } from "../types/api";

export const workQueryKeys = ["tasks", "calendar-range", "today-tasks", "imports", "import", "deleted-tasks", "important-reminders"];

export function isImportPending(status: ProcessingStatus) {
  return ["received", "queued", "processing", "retrying"].includes(status);
}

export async function refreshWorkQueries(client: QueryClient, broadcast = true) {
  await Promise.all(workQueryKeys.map((key) => client.invalidateQueries({ queryKey: [key] })));
  if (broadcast && typeof BroadcastChannel !== "undefined") {
    const channel = new BroadcastChannel("taskflow-work");
    channel.postMessage("changed");
    channel.close();
  }
}
