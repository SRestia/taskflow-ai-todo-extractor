import { useQuery } from "@tanstack/react-query";

import { fetchTimePreference } from "../lib/api";
import { DEFAULT_TIME_ZONE } from "../lib/timezone";

export function useTimeZone() {
  const query = useQuery({ queryKey: ["time-preference"], queryFn: fetchTimePreference });
  return { ...query, timeZone: query.data?.timezone ?? DEFAULT_TIME_ZONE };
}
