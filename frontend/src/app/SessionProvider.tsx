import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import { LoadingState } from "../components/StateViews";
import { AuthPage } from "../features/auth/AuthPage";
import { ApiError, fetchSession, resetApiSession, SESSION_EXPIRED_EVENT, signOut } from "../lib/api";
import { t, useLanguage } from "../lib/i18n";
import type { SessionPayload, SessionUser } from "../types/api";

import { SessionContext } from "./session";
import { TaskDeletionProvider } from "./TaskDeletionProvider";

function createQueryClient() {
  return new QueryClient({ defaultOptions: { queries: {
    retry: (attempt, error) => !(error instanceof ApiError && error.status === 401) && error.name !== "AbortError" && attempt < 2,
  } } });
}

export function SessionProvider({ children }: { children: ReactNode }) {
  useLanguage();
  const [user, setUser] = useState<SessionUser | null>(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState("");
  const [client, setClient] = useState(createQueryClient);
  const [epoch, setEpoch] = useState(0);
  const currentUser = useRef<SessionUser | null>(null);
  const currentClient = useRef(client);
  const refreshTicket = useRef(0);
  const retryLogout = useRef(false);
  const channel = useRef<BroadcastChannel | null>(null);

  const discardData = useCallback(() => {
    resetApiSession();
    void currentClient.current.cancelQueries();
    currentClient.current.clear();
    const fresh = createQueryClient();
    currentClient.current = fresh;
    setClient(fresh);
    setEpoch((value) => value + 1);
  }, []);

  const applySession = useCallback((session: SessionPayload, forceReset = false) => {
    if (forceReset || currentUser.current?.id !== session.user?.id) discardData();
    resetApiSession(session.csrf_token);
    currentUser.current = session.user;
    setUser(session.user);
    setError("");
    setChecking(false);
  }, [discardData]);

  const refresh = useCallback(async () => {
    if (retryLogout.current) return;
    const ticket = ++refreshTicket.current;
    resetApiSession();
    setChecking(true);
    try {
      const session = await fetchSession();
      if (ticket === refreshTicket.current) applySession(session);
    } catch (cause) {
      if (ticket !== refreshTicket.current) return;
      discardData();
      setError(cause instanceof Error ? t("Could not check your session. Please try again.", "无法检查登录状态，请重试。") : t("Connection unavailable.", "连接不可用。"));
      setChecking(false);
    }
  }, [applySession, discardData]);

  const logout = useCallback(async () => {
    ++refreshTicket.current;
    retryLogout.current = true;
    setChecking(true);
    discardData();
    try {
      const session = await signOut();
      retryLogout.current = false;
      applySession(session, true);
      channel.current?.postMessage("changed");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) {
        retryLogout.current = false;
        applySession({ user: null, csrf_token: "" }, true);
        channel.current?.postMessage("changed");
        return;
      }
      setError(t("Sign out could not be confirmed. Your data is hidden; please retry.", "无法确认退出登录。你的数据已隐藏，请重试。"));
      setChecking(false);
    }
  }, [applySession, discardData]);

  useEffect(() => {
    const tickets = refreshTicket;
    const expired = () => {
      ++refreshTicket.current;
      applySession({ user: null, csrf_token: "" }, true);
    };
    const focus = () => {
      if (!currentUser.current || retryLogout.current) return;
      const ticket = tickets.current;
      // Silent check: keep pending requests and mounted views unless the account changed.
      void fetchSession().then((session) => {
        if (ticket === tickets.current && !retryLogout.current && session.user?.id !== currentUser.current?.id) applySession(session);
      }).catch(() => undefined);
    };
    const accountChanged = () => { discardData(); void refresh(); };
    if (typeof BroadcastChannel !== "undefined") {
      channel.current = new BroadcastChannel("taskflow-account");
      channel.current.onmessage = accountChanged;
    }
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    window.addEventListener("focus", focus);
    const initialTicket = ++tickets.current;
    resetApiSession();
    void fetchSession().then((session) => {
      if (initialTicket === tickets.current) applySession(session);
    }).catch(() => {
      if (initialTicket !== tickets.current) return;
      discardData();
      setError(t("Could not check your session. Please try again.", "无法检查登录状态，请重试。"));
      setChecking(false);
    });
    return () => {
      ++tickets.current;
      resetApiSession();
      void currentClient.current.cancelQueries();
      currentClient.current.clear();
      window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
      window.removeEventListener("focus", focus);
      channel.current?.close();
      channel.current = null;
    };
  }, [applySession, discardData, refresh]);

  if (checking) return <main className="grid min-h-[var(--screen)] place-items-center"><LoadingState label={t("Checking session", "正在检查登录状态")} /></main>;
  if (error) return <main className="grid min-h-[var(--screen)] place-items-center px-5"><div className="w-full max-w-sm">
    <p className="mb-4 text-sm text-berry" role="alert">{error}</p>
    <button className="primary-button" type="button" onClick={() => void (retryLogout.current ? logout() : refresh())}>{t("Retry", "重试")}</button>
  </div></main>;
  if (!user) return <AuthPage onAuthenticated={(session) => { applySession(session, true); channel.current?.postMessage("changed"); }} />;
  return <QueryClientProvider client={client}>
    <SessionContext.Provider key={`${user.id}-${epoch}`} value={{ user, logout }}><TaskDeletionProvider>{children}</TaskDeletionProvider></SessionContext.Provider>
  </QueryClientProvider>;
}

