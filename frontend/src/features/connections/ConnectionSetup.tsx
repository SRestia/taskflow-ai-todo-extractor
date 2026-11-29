import { BookOpen } from "lucide-react";
import { Link } from "react-router-dom";
import { t } from "../../lib/i18n";
import type { Provider, SourceConnection } from "../../types/api";

export const accountGuide = "/manual";

export function ConnectionGuideIntro() {
  return <div className="surface mb-6 rounded-xl p-5">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="max-w-2xl">
        <h2 className="display text-lg">{t("Connect your own accounts", "连接你自己的账号")}</h2>
        <p className="mt-2 text-sm leading-6 text-steel">{t("Choose an AI engine and save your API key below. For Gmail, Outlook, Slack and Zoom, sign in and authorize access with Add account.", "在下方选择 AI 引擎并保存你的 API Key。Gmail、Outlook、Slack 和 Zoom 则通过“添加账号”登录并授权。")}</p>
      </div>
      <Link className="secondary-button" to={accountGuide}><BookOpen className="h-4 w-4" aria-hidden />{t("Connection guide", "连接说明书（英文）")}</Link>
    </div>
    <details className="mt-3 text-sm">
      <summary className="cursor-pointer font-medium">{t("Running TaskFlow locally?", "自己在本地部署？")}</summary>
      <p className="mt-2 leading-6 text-steel">{t("First create an OAuth app in each provider's developer console and configure its Client ID and Client Secret on your TaskFlow server. Then each user connects their account. These app credentials are separate from your personal AI API key.", "先在各平台开发者后台创建 OAuth 应用，将 Client ID 和 Client Secret 配置到 TaskFlow 服务端，然后每位用户再连接自己的账号。应用凭证和个人 AI API Key 是两类不同的配置。")}</p>
      <p className="mt-2 leading-6 text-steel">{t("The calendar shows tasks extracted by TaskFlow. Google Calendar and Outlook Calendar account sync are not supported yet.", "日历展示 TaskFlow 提取的任务，目前还不支持同步 Google Calendar 或 Outlook Calendar 账号。")}</p>
    </details>
  </div>;
}

export function ConnectionSetup({ provider, setup }: { provider: Provider; setup?: SourceConnection["oauth_setup"] }) {
  return <div className="mt-3 rounded-lg bg-mist/60 px-3 py-3 text-xs leading-5">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <span className={setup && !setup.configured ? "font-medium text-berry" : "text-steel"}>
        {setup ? setup.configured ? t("App configuration ready", "应用配置已就绪") : t("App configuration needed", "需要配置应用") : t("Connect with OAuth", "通过 OAuth 连接")}
      </span>
      <Link className="font-medium text-sea underline underline-offset-4" to={`${accountGuide}#${provider}`}>{t("Setup guide", "配置教程")}</Link>
    </div>
    {setup && !setup.configured ? <>
      <p className="mt-2 text-steel">{t("The deployer needs to complete server settings before accounts can connect.", "部署者完成服务端配置后，即可添加账号。")}</p>
      <details className="mt-2 text-steel">
        <summary className="cursor-pointer">{t("Settings to check", "查看待检查的配置")}</summary>
        {setup.missing_settings.length > 0 ? <p className="mt-1 break-words">{t("Missing: ", "缺少：")}{setup.missing_settings.join(", ")}</p> : null}
        {setup.invalid_settings.length > 0 ? <p className="mt-1 break-words">{t("Invalid: ", "格式无效：")}{setup.invalid_settings.join(", ")}</p> : null}
      </details>
    </> : null}
  </div>;
}
