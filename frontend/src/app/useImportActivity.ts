import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchImports } from "../lib/api";
import { isImportPending, refreshWorkQueries } from "../lib/workQueries";

export function useImportActivity() {
  const client = useQueryClient();
  const previous = useRef<Map<number, string> | null>(null);
  const query = useQuery({
    queryKey: ["imports"], queryFn: fetchImports,
    refetchInterval: (state) => state.state.data?.some((item) => isImportPending(item.processing_status)) ? 2000 : 30000,
  });
  useEffect(() => {
    if (!query.data) return;
    const next = new Map(query.data.map((item) => [item.raw_item_id, `${item.processing_status}:${item.updated_at}`]));
    const changed = previous.current && query.data.some((item) =>
      !isImportPending(item.processing_status) && previous.current?.get(item.raw_item_id) !== next.get(item.raw_item_id),
    );
    previous.current = next;
    if (changed) void refreshWorkQueries(client);
  }, [client, query.data]);
  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return;
    const channel = new BroadcastChannel("taskflow-work");
    channel.onmessage = () => void refreshWorkQueries(client, false);
    return () => channel.close();
  }, [client]);
}
