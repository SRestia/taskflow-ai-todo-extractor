import { useMutation, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext } from "react";

import { refreshWorkQueries } from "../lib/workQueries";
import type { Task } from "../types/api";

export const TaskDeletionContext = createContext<((taskId: number) => Promise<Task>) | null>(null);

export function useTaskDeletion() {
  const remove = useContext(TaskDeletionContext);
  const client = useQueryClient();
  if (!remove) throw new Error("TaskDeletionProvider is required.");
  return useMutation({ mutationFn: remove, onSettled: () => refreshWorkQueries(client) });
}
