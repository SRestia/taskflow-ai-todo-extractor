import { ArrowRight, Eye, EyeOff } from "lucide-react";
import { useState } from "react";
import type { FormEvent } from "react";

import { BrandMark } from "../../components/BrandMark";
import { ThemeToggle } from "../../components/ThemeToggle";
import { registerAccount, signIn } from "../../lib/api";
import { t, useLanguage } from "../../lib/i18n";
import type { SessionPayload } from "../../types/api";

export function AuthPage({ onAuthenticated }: { onAuthenticated: (session: SessionPayload) => void }) {
  const [language, setLanguage] = useLanguage();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [visible, setVisible] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    setError("");
    try {
      const session = mode === "login" ? await signIn({ username, password })
        : await registerAccount({ username, password, password_confirm: confirmation });
      setPassword("");
      setConfirmation("");
      onAuthenticated(session);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Could not connect. Please try again.", "无法连接，请重试。"));
    } finally {
      setPending(false);
    }
  }

  const login = mode === "login";
  const input = "field h-11 bg-paper/50";
  return (
    <main className="flex min-h-[var(--screen)] flex-col bg-paper px-6 py-5 text-ink">
      <div className="flex items-center justify-end gap-1">
        <button type="button" className="h-9 rounded-full px-3 text-[13px] text-faint transition hover:bg-mist hover:text-ink"
          aria-label={t("Switch language", "切换语言")} onClick={() => setLanguage(language === "zh" ? "en" : "zh")}>
          {language === "zh" ? "English" : "中文"}
        </button>
        <ThemeToggle />
      </div>

      <section className="grid flex-1 place-items-center py-10">
        <div className="w-full max-w-[400px]">
          <div className="flex flex-col items-center text-center">
            <BrandMark className="h-11 w-11 text-ink" />
            <p className="display mt-4 text-[26px] leading-8">TaskFlow</p>
            <p className="mt-2 max-w-[320px] text-[15px] leading-6 text-steel">{t("Every ask from your inbox, chat and meetings, in one calm list.", "收件箱、聊天和会议里的每一项请求，汇成一份从容的清单。")}</p>
          </div>

          <div className="surface mt-10 rounded-2xl p-7 shadow-panel sm:p-8">
            <h1 className="display text-[22px] leading-7">{login ? t("Sign in", "登录") : t("Create your account", "注册账号")}</h1>
            <p className="mt-1.5 text-[14px] leading-5 text-steel">{login ? t("Welcome back. Use your TaskFlow account on this machine.", "欢迎回来。请使用本机上的 TaskFlow 账号登录。") : t("Your account and data stay on this machine.", "你的账号和数据只保存在本机。")}</p>

            <form onSubmit={submit} className="mt-7 space-y-5" aria-label={login ? t("Sign in", "登录") : t("Create account", "注册")}>
              <div>
                <label className="field-label" htmlFor="auth-username">{t("Username", "用户名")}</label>
                <input id="auth-username" className={input} value={username} autoComplete="username" required maxLength={150}
                  disabled={pending} onChange={(event) => setUsername(event.target.value)} />
              </div>
              <div>
                <label className="field-label" htmlFor="auth-password">{t("Password", "密码")}</label>
                <div className="relative">
                  <input id="auth-password" className={`${input} pr-11`} type={visible ? "text" : "password"} value={password}
                    autoComplete={login ? "current-password" : "new-password"} required maxLength={128} disabled={pending}
                    onChange={(event) => setPassword(event.target.value)} />
                  <button type="button" className="absolute right-0 top-0 grid h-11 w-11 place-items-center text-faint transition hover:text-ink" title={visible ? t("Hide password", "隐藏密码") : t("Show password", "显示密码")}
                    aria-label={visible ? t("Hide password", "隐藏密码") : t("Show password", "显示密码")} onClick={() => setVisible(!visible)}>
                    {visible ? <EyeOff className="h-4 w-4" aria-hidden /> : <Eye className="h-4 w-4" aria-hidden />}
                  </button>
                </div>
              </div>
              {mode === "register" ? <div>
                <label className="field-label" htmlFor="auth-confirmation">{t("Confirm password", "确认密码")}</label>
                <input id="auth-confirmation" className={input} type={visible ? "text" : "password"} value={confirmation}
                  autoComplete="new-password" required maxLength={128} disabled={pending} onChange={(event) => setConfirmation(event.target.value)} />
              </div> : null}
              {error ? <p className="break-words rounded-lg bg-berry/10 px-3.5 py-2.5 text-[14px] text-berry" role="alert">{error}</p> : null}
              <button className="primary-button h-11 w-full" type="submit" disabled={pending}>
                {pending ? t("Connecting...", "连接中…") : login ? t("Sign in", "登录") : t("Create account", "注册")}
                {pending ? null : <ArrowRight className="h-4 w-4" aria-hidden />}
              </button>
            </form>
          </div>

          <p className="mt-6 text-center text-[14px] text-steel">
            {login ? t("New to TaskFlow?", "还没有 TaskFlow 账号？") : t("Already have an account?", "已有账号？")}{" "}
            <button type="button" className="font-semibold text-ink underline decoration-ink/25 underline-offset-4 transition hover:decoration-ink" disabled={pending}
              onClick={() => { setMode(login ? "register" : "login"); setError(""); setPassword(""); setConfirmation(""); }}>
              {login ? t("Create an account", "注册账号") : t("Sign in", "登录")}
            </button>
          </p>
        </div>
      </section>

      <footer className="pb-1 text-center text-[12.5px] leading-5 text-faint">
        {t("Connected sources are read-only and tokens stay encrypted on this machine · Typeface MiSans © Xiaomi", "已连接的数据源均为只读，令牌加密保存在本机 · 字体 MiSans © 小米")}
      </footer>
    </main>
  );
}
