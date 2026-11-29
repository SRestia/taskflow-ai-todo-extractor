import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronDown, ExternalLink, Hash, Mail, MessageSquare, MoreHorizontal, Plus, PlugZap, RefreshCcw, Unplug, UploadCloud, Video } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { Bi } from "../../components/Bilingual";
import { ErrorState, LoadingState } from "../../components/StateViews";
import { useTimeZone } from "../../app/useTimeZone";
import { apiSync, disconnectSource, fetchConnections, mockConnect, mockSync, startOAuthConnection } from "../../lib/api";
import { t } from "../../lib/i18n";
import { refreshWorkQueries } from "../../lib/workQueries";
import type { Provider, SourceConnection } from "../../types/api";
import { connectionState, exactSyncTime, syncAge } from "./connectionDisplay";
import { ExtractionEngine } from "./ExtractionEngine";
import { connectionEntryUrl, navigateToConnection } from "./connectionNavigation";
import { ConnectionGuideIntro, ConnectionSetup } from "./ConnectionSetup";

const platforms: { provider: Provider; name: string; description: [en: string, zh: string] }[] = [
  { provider: "gmail", name: "Gmail", description: ["Your inbox, read-only. Ads, codes and notifications never become tasks.", "只读访问你的收件箱。广告、验证码和通知不会变成任务。"] },
  { provider: "outlook", name: "Outlook", description: ["Inbox of Outlook.com and Microsoft 365 accounts, read-only.", "只读访问 Outlook.com 和 Microsoft 365 账号的收件箱。"] },
  { provider: "slack", name: "Slack", description: ["Messages in the channels you belong to, read-only.", "只读访问你所在频道中的消息。"] },
  { provider: "teams", name: "Teams", description: ["Microsoft Teams chats and meetings.", "Microsoft Teams 聊天和会议。"] },
  { provider: "zoom", name: "Zoom", description: ["Scheduled meetings plus Zoom's own cloud transcripts, when recording is on.", "已安排的会议，以及开启录制时 Zoom 生成的云端转录。"] },
];

export function ConnectionsPage() {
  const { timeZone } = useTimeZone();
  const queryClient = useQueryClient();
  const [now, setNow] = useState(Date.now);
  const [message, setMessage] = useState(() => {
    const result = new URLSearchParams(window.location.search).get("authorization");
    return result === "connected" ? t("Authorization returned. Check your account status below.", "授权已返回，请在下方查看账号状态。") : result === "failed" ? t("Authorization was not completed. Reconnect and try again.", "授权未完成，请重新连接后再试。") : "";
  });
  // Arriving from another origin: offer one explicit click to continue (OAuth never starts from the URL alone).
  const [setupPlatform, setSetupPlatform] = useState(() => platforms.find((item) => item.provider === new URLSearchParams(window.location.search).get("setup")) ?? null);
  const [disconnecting, setDisconnecting] = useState<SourceConnection | null>(null);
  const query = useQuery({ queryKey: ["connections"], queryFn: fetchConnections, refetchInterval: (state) => state.state.data?.some((item) => item.sync?.status === "queued" || item.sync?.status === "started" || item.authorization_status === "revocation_pending") ? 3000 : 30000 });
  useEffect(() => {
    const url = new URL(window.location.href);
    if (url.searchParams.has("authorization") || url.searchParams.has("setup")) {
      url.searchParams.delete("authorization");
      url.searchParams.delete("setup");
      window.history.replaceState(null, "", url.pathname + url.search + url.hash);
    }
    const timer = window.setInterval(() => setNow(Date.now()), 60000);
    return () => window.clearInterval(timer);
  }, []);
  const refresh = () => Promise.all([queryClient.invalidateQueries({ queryKey: ["connections"] }), refreshWorkQueries(queryClient)]);
  const oauth = useMutation({
    mutationFn: async ({ provider, id }: { provider: Provider; id?: number }) => {
      // Adding must start from the neutral launcher, never a verified account's reconnect flow.
      const connections = await queryClient.fetchQuery({ queryKey: ["connections"], queryFn: fetchConnections, staleTime: 0 });
      const launcher = connections.find((item) => item.provider === provider && (id === undefined ? item.identity_kind !== "provider" : item.id === id));
      if (!launcher) {
        const name = platforms.find((item) => item.provider === provider)?.name ?? provider;
        throw new Error(t(`${name} setup is unavailable. Refresh and try again.`, `${name} 暂时无法设置，请刷新后再试。`));
      }
      const entry = connectionEntryUrl(launcher, window.location.origin);
      if (entry) return { entry_url: entry };
      return startOAuthConnection(launcher.id);
    },
    onSuccess: (result) => {
      if ("entry_url" in result) navigateToConnection(result.entry_url);
      else if (result.authorization_url) window.location.assign(result.authorization_url);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["connections"] }),
    onError: (error) => setMessage(error.message),
  });
  const disconnect = useMutation({ mutationFn: (id: number) => disconnectSource(id), onSettled: refresh, onSuccess: () => setDisconnecting(null), onError: (error) => setMessage(error.message) });

  if (query.isLoading) return <LoadingState label={t("Loading connections", "正在加载连接")} />;
  if (query.isError) return <ErrorState message={query.error.message} onRetry={() => void query.refetch()} />;
  const connections = query.data ?? [];
  const accounts = connections.filter((item) => item.identity_kind === "provider" && item.authorization_status !== "revoked");
  const demos = connections.filter((item) => item.identity_kind === "mock");

  return <section className="min-w-0">
    {setupPlatform ? <div role="status" className="mb-5 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-sea/30 bg-sea/10 px-5 py-4">
      <div className="min-w-0">
        <p className="text-[15.5px] font-semibold">{t(`Continue connecting ${setupPlatform.name}`, `继续连接 ${setupPlatform.name}`)}</p>
        <p className="mt-1 text-[14px] text-steel">{t(`You are now on the connection page for ${setupPlatform.name}. Continue to sign in with the account you want to add.`, `你已进入 ${setupPlatform.name} 的连接页面。请继续登录要添加的账号。`)}</p>
      </div>
      <div className="flex items-center gap-2">
        <button type="button" className="secondary-button" onClick={() => setSetupPlatform(null)}>{t("Not now", "暂不")}</button>
        <button type="button" className="primary-button" disabled={oauth.isPending} onClick={() => { setMessage(""); oauth.mutate({ provider: setupPlatform.provider }); }}>
          {t(`Continue with ${setupPlatform.name}`, `继续连接 ${setupPlatform.name}`)}<ExternalLink className="h-4 w-4" aria-hidden />
        </button>
      </div>
    </div> : null}
    {message ? <p role="status" className="mb-4 rounded-lg border border-saffron/40 bg-saffron/10 p-3 text-sm text-ink [overflow-wrap:anywhere]">{message}</p> : null}
    <ConnectionGuideIntro />
    <ExtractionEngine />
    <div className="grid min-w-0 items-stretch gap-4 md:grid-cols-2 xl:grid-cols-3">
      {platforms.map((platform) => {
        if (platform.provider === "teams") return <PlatformCard key={platform.provider} name={platform.name} provider={platform.provider} badge={<span className="pill shrink-0 border-line bg-mist text-steel">{t("Coming soon", "即将推出")}</span>}><p className="mt-4 text-sm leading-6 text-steel">{t(...platform.description)}</p></PlatformCard>;
        const platformAccounts = accounts.filter((item) => item.provider === platform.provider);
        const connectedCount = platformAccounts.filter((item) => item.authorization_status === "authorized" && item.status !== "disconnected").length;
        const oauthBusy = oauth.isPending && oauth.variables.provider === platform.provider;
        const setup = connections.find((item) => item.provider === platform.provider)?.oauth_setup;
        return <PlatformCard key={platform.provider} name={platform.name} provider={platform.provider} badge={connectedCount > 0 ? <span className="pill shrink-0 border-sea/30 bg-sea/10 text-sea">{t(`${connectedCount} connected`, `已连接 ${connectedCount} 个`)}</span> : null}>
          <p className="mt-4 text-sm leading-6 text-steel">{t(...platform.description)}</p>
          <ConnectionSetup provider={platform.provider} setup={setup} />
          {platformAccounts.length ? <ul className="my-4 divide-y divide-line">{platformAccounts.map((connection) => <AccountRow key={connection.id} connection={connection} timeZone={timeZone} now={now} refresh={refresh} onError={setMessage} onReconnect={() => { setMessage(""); oauth.mutate({ provider: platform.provider, id: connection.id }); }} oauthBusy={oauthBusy} onDisconnect={() => setDisconnecting(connection)} />)}</ul> : <div className="my-5 rounded-lg border border-dashed border-line px-4 py-4"><h3 className="text-sm font-medium text-steel">{t(`No ${platform.name} accounts connected`, `尚未连接 ${platform.name} 账号`)}</h3></div>}
          <div className="mt-auto pt-2"><button type="button" className="secondary-button w-full" disabled={oauthBusy || setup?.configured === false} onClick={() => { setMessage(""); oauth.mutate({ provider: platform.provider }); }}><Plus className="h-4 w-4" aria-hidden />{t("Add account", "添加账号")}</button></div>
        </PlatformCard>;
      })}
      <PlatformCard name={t("Other email", "其他邮箱")} dashed>
        <p className="mt-4 text-sm leading-6 text-steel">{t("QQ, 163, iCloud or any other mailbox: paste or upload a message and TaskFlow extracts the tasks.", "QQ、163、iCloud 或其他任意邮箱：粘贴或上传邮件，TaskFlow 会从中提取任务。")}</p>
        <div className="mt-auto pt-6"><Link className="secondary-button w-full" to="/import"><UploadCloud className="h-4 w-4 shrink-0" aria-hidden />{t("Paste or upload email", "粘贴或上传邮件")}</Link></div>
      </PlatformCard>
    </div>
    <details className="group mt-6 border-t border-line">
      <summary className="eyebrow flex cursor-pointer list-none items-center gap-2 py-4"><ChevronDown className="h-4 w-4 transition-transform group-open:rotate-180" aria-hidden /><span><Bi en="Demo sources" zh="演示数据源" /></span></summary>
      {demos.length ? <ul className="divide-y divide-line border-t border-line">{demos.map((connection) => <DemoRow key={connection.id} connection={connection} refresh={refresh} onError={setMessage} />)}</ul> : <p className="pb-4 text-sm text-steel">{t("No demo sources available.", "暂无可用的演示数据源。")}</p>}
    </details>
    {disconnecting ? <DisconnectDialog connection={disconnecting} busy={disconnect.isPending} onCancel={() => setDisconnecting(null)} onConfirm={() => disconnect.mutate(disconnecting.id)} /> : null}
  </section>;
}

function PlatformCard({ name, provider, badge, dashed = false, children }: { name: string; provider?: Provider; badge?: ReactNode; dashed?: boolean; children: ReactNode }) {
  return <article aria-label={name} className={`surface flex min-h-40 min-w-0 flex-col rounded-xl p-6 transition md:min-h-64 ${dashed ? "border-dashed bg-cloud/60 shadow-none" : "hover:shadow-panel"}`}>
    <header className="flex min-w-0 flex-wrap items-center justify-between gap-2">
      <div className="flex min-w-0 items-center gap-3"><span className={`grid h-10 w-10 shrink-0 place-items-center rounded-xl ${providerTile[provider ?? "other"]}`}><ProviderGlyph provider={provider} /></span><h2 className="display text-[17px]">{name}</h2></div>
      {badge}
    </header>
    {children}
  </article>;
}

function AccountRow({ connection, timeZone, now, refresh, onError, onReconnect, oauthBusy, onDisconnect }: {
  connection: SourceConnection; timeZone: string; now: number; refresh: () => Promise<unknown>; onError: (message: string) => void; onReconnect: () => void; oauthBusy: boolean; onDisconnect: () => void;
}) {
  const menu = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const closeOutside = (event: PointerEvent) => { if (menu.current && !menu.current.contains(event.target as Node)) menu.current.open = false; };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, []);
  const sync = useMutation({ mutationFn: () => apiSync(connection.id), onSettled: refresh, onError: (error) => onError(error.message) });
  const state = connectionState(connection, sync.isPending);
  const pending = state.kind === "syncing" || state.kind === "disconnecting";
  const syncResult = connection.sync?.status === "finished" ? t(`${connection.sync.created_count} imported, ${connection.sync.skipped_count} skipped${connection.sync.failed_count ? `, ${connection.sync.failed_count} failed` : ""}`, `导入 ${connection.sync.created_count} 条，跳过 ${connection.sync.skipped_count} 条${connection.sync.failed_count ? `，失败 ${connection.sync.failed_count} 条` : ""}`) : "";
  const lastSync = syncAge(connection.last_sync_at, timeZone, now, state.kind === "reauth");
  const secondary = state.kind === "connected" ? connection.sync_warning ? t("Sync warning", "同步警告") : lastSync : state.label;
  const syncAction = state.kind === "reauth" ? t("Reconnect", "重新连接") : state.kind === "disconnecting" ? t("Disconnecting...", "正在断开…") : state.kind === "syncing" ? t("Syncing...", "同步中…") : t("Sync now", "立即同步");
  const statusDetail = [state.reason, connection.sync_warning, exactSyncTime(connection.last_sync_at, timeZone)].filter(Boolean).join(" \u00b7 ");
  return <li aria-label={t(`${connection.display_name} ${connection.provider_label} account`, `${connection.display_name} ${connection.provider_label} 账号`)} className="flex min-w-0 items-start gap-2 py-3">
    <span aria-label={state.label} className={`mt-1 h-2.5 w-2.5 shrink-0 self-start rounded-full ${state.tone === "red" ? "bg-berry" : state.tone === "amber" ? "bg-saffron" : "bg-sea"}`} />
    <div className="min-w-0 flex-1">
      <p title={connection.display_name} className="truncate text-[14px] font-semibold">{connection.display_name}</p>
      <p role="status" title={statusDetail} className={`mt-1 truncate text-xs leading-5 ${state.tone === "red" ? "text-berry" : state.tone === "amber" ? "text-saffron" : "text-steel"}`}>
        {secondary}
        {state.reason ? ` \u00b7 ${state.reason}` : ""}
        {state.kind === "syncing" && connection.sync && connection.sync.received_count > 0 ? ` \u00b7 ${t(`${connection.sync.received_count} received`, `已接收 ${connection.sync.received_count} 条`)}` : ""}
      </p>
    </div>
    <div className="flex shrink-0 items-center gap-1">
      <button type="button" title={syncAction} aria-label={syncAction} className={state.kind === "reauth" ? "secondary-button px-2 text-xs" : "secondary-button h-10 w-10 p-0"} disabled={pending || oauthBusy} onClick={state.kind === "reauth" ? onReconnect : () => { onError(""); sync.mutate(); }}>
        {state.kind === "reauth" ? <><ExternalLink className="h-3.5 w-3.5" aria-hidden />{t("Reconnect", "重新连接")}</> : state.kind === "disconnecting" ? <Unplug className="h-4 w-4" aria-hidden /> : <RefreshCcw className={`h-4 w-4 ${state.kind === "syncing" ? "animate-spin" : ""}`} aria-hidden />}
      </button>
      <details ref={menu} className="relative" onKeyDown={(event) => { if (event.key === "Escape" && menu.current) { menu.current.open = false; menu.current.querySelector("summary")?.focus(); } }} onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget) && menu.current) menu.current.open = false; }}>
        <summary aria-label={t(`More actions for ${connection.display_name}`, `${connection.display_name} 的更多操作`)} title={t("More actions", "更多操作")} className="secondary-button h-10 w-8 cursor-pointer list-none p-0"><MoreHorizontal className="h-4 w-4" aria-hidden /></summary>
        <div className="absolute right-0 top-full z-20 mt-1 w-64 max-w-[calc(100vw-32px)] rounded-lg border border-line bg-cloud p-1 shadow-lg">
          <div className="border-b border-line px-3 py-2 text-xs leading-5 text-steel [overflow-wrap:anywhere]">
            <p className="font-semibold text-ink">{t("Sync details", "同步详情")}</p>
            <p>{exactSyncTime(connection.last_sync_at, timeZone)}</p>
            {connection.sync ? <p>{syncResult || t(`${connection.sync.created_count} imported, ${connection.sync.skipped_count} skipped, ${connection.sync.failed_count} failed`, `导入 ${connection.sync.created_count} 条，跳过 ${connection.sync.skipped_count} 条，失败 ${connection.sync.failed_count} 条`)}</p> : null}
            {state.reason ? <p className={state.tone === "red" ? "text-berry" : "text-saffron"}>{state.reason}</p> : null}
            {connection.sync_warning ? <p className="text-saffron">{connection.sync_warning}</p> : null}
            {connection.sync?.next_retry_at ? <p>{t("Retry:", "重试时间：")} {exactSyncTime(connection.sync.next_retry_at, timeZone)}</p> : null}
          </div>
          <button type="button" className="flex w-full items-center gap-2 rounded px-3 py-2 text-sm text-berry hover:bg-berry/10 disabled:opacity-50" disabled={pending || oauthBusy} onClick={() => { if (menu.current) menu.current.open = false; onDisconnect(); }}><Unplug className="h-4 w-4" aria-hidden />{t("Disconnect", "断开连接")}</button>
        </div>
      </details>
    </div>
  </li>;
}

function DemoRow({ connection, refresh, onError }: { connection: SourceConnection; refresh: () => Promise<unknown>; onError: (message: string) => void }) {
  const connect = useMutation({ mutationFn: () => mockConnect(connection.id), onSettled: refresh, onError: (error) => onError(error.message) });
  const sync = useMutation({ mutationFn: () => mockSync(connection.id), onSettled: refresh, onError: (error) => onError(error.message) });
  const busy = connect.isPending || sync.isPending;
  return <li aria-label={t(`${connection.display_name} demo source`, `${connection.display_name} 演示数据源`)} className="flex min-w-0 flex-wrap items-center gap-3 py-4">
    <ProviderGlyph provider={connection.provider} />
    <div className="min-w-0 flex-1"><p className="text-sm font-medium [overflow-wrap:anywhere]">{connection.display_name}</p><p className="text-xs text-steel">{t("Mock", "模拟")} &middot; {connection.status}</p></div>
    {connection.provider !== "zoom" ? <div className="flex flex-wrap gap-2"><button type="button" className="secondary-button" disabled={busy} onClick={() => connect.mutate()}><PlugZap className="h-4 w-4" aria-hidden />{t("Demo connect", "演示连接")}</button><button type="button" className="secondary-button" disabled={busy || connection.status !== "connected"} onClick={() => sync.mutate()}><RefreshCcw className="h-4 w-4" aria-hidden />{t("Demo sync", "演示同步")}</button></div> : null}
  </li>;
}

function DisconnectDialog({ connection, busy, onCancel, onConfirm }: { connection: SourceConnection; busy: boolean; onCancel: () => void; onConfirm: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} onCancel={(event) => { event.preventDefault(); if (!busy) onCancel(); }} aria-labelledby="disconnect-title" className="m-auto w-[calc(100%-32px)] max-w-md rounded-xl border border-line bg-cloud p-6 text-ink shadow-panel backdrop:bg-ink/40 backdrop:backdrop-blur-sm">
    <h2 id="disconnect-title" className="display text-[22px] leading-7">{t(`Disconnect ${connection.provider_label}?`, `断开 ${connection.provider_label} 连接？`)}</h2>
    <div className="rule mt-3" aria-hidden />
    <p className="mt-3 break-all text-sm text-steel">{connection.display_name}</p>
    <p className="mt-3 text-sm">{t("Existing imports and tasks will remain.", "已导入的内容和任务将会保留。")}</p>
    <div className="mt-5 flex justify-end gap-2"><button type="button" className="secondary-button" autoFocus disabled={busy} onClick={onCancel}>{t("Cancel", "取消")}</button><button type="button" className="primary-button" disabled={busy} onClick={onConfirm}><Unplug className="h-4 w-4" aria-hidden />{t("Disconnect", "断开连接")}</button></div>
  </dialog>;
}

const providerTile: Record<Provider | "other", string> = {
  gmail: "bg-mist text-ink", outlook: "bg-mist text-ink", slack: "bg-mist text-ink",
  teams: "bg-mist text-ink", zoom: "bg-mist text-ink", other: "bg-mist text-steel",
};

function ProviderGlyph({ provider }: { provider?: Provider }) {
  if (provider === "slack") return <Hash className="h-5 w-5 shrink-0" aria-hidden />;
  if (provider === "teams") return <MessageSquare className="h-5 w-5 shrink-0" aria-hidden />;
  if (provider === "zoom") return <Video className="h-5 w-5 shrink-0" aria-hidden />;
  return <Mail className="h-5 w-5 shrink-0" aria-hidden />;
}
