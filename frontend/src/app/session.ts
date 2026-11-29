import { createContext, useContext } from "react";
import type { SessionUser } from "../types/api";

export const SessionContext = createContext<{ user: SessionUser; logout: () => Promise<void> } | null>(null);

export function useSession() {
  const session = useContext(SessionContext);
  if (!session) throw new Error("SessionProvider is required.");
  return session;
}
