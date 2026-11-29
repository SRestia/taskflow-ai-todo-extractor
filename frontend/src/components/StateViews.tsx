import { AlertCircle, Inbox, RefreshCw } from "lucide-react";

import { t, useLanguage } from "../lib/i18n";

export function LoadingState({ label }: { label?: string }) {
  useLanguage();
  return (
    <div className="flex items-center justify-center gap-3 py-14 text-sm text-steel" role="status">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-sea" aria-hidden />
      {label ?? t("Loading", "加载中")}{t("...", "……")}
    </div>
  );
}

export function EmptyState({ title, description }: { title: string; description?: string }) {
  return (
    <div className="flex min-h-48 flex-col items-center justify-center rounded-xl border border-dashed border-line bg-cloud/60 px-8 py-10 text-center">
      <span className="grid h-11 w-11 place-items-center rounded-full bg-mist text-steel">
        <Inbox className="h-5 w-5" aria-hidden />
      </span>
      <p className="mt-4 text-sm font-semibold text-ink">{title}</p>
      {description ? <p className="mt-1 max-w-xs text-xs leading-5 text-steel">{description}</p> : null}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  useLanguage();
  return (
    <div role="alert" className="mb-3 flex items-start gap-3 rounded-lg border border-berry/30 bg-berry/10 px-4 py-3 text-sm text-berry">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-berry" aria-hidden />
      <div className="min-w-0 flex-1 break-words">
        <p>{message}</p>
        {onRetry ? <button className="secondary-button mt-2 min-h-8 px-3 text-xs" type="button" onClick={onRetry}><RefreshCw className="h-3.5 w-3.5" aria-hidden />{t("Retry", "重试")}</button> : null}
      </div>
    </div>
  );
}
