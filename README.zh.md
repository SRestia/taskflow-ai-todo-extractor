# TaskFlow：从邮件、聊天和会议里自动抽取待办

TaskFlow 以只读方式读取 Gmail、Outlook、Slack 和 Zoom，用大模型从消息里找出真正要做的事和会议，显示在任务看板和日历上；每条任务都能追溯到原文里的那一句话。

团队毕设项目（悉尼大学 COMP5703 capstone）。分工见下方"我的分工"。English: [README.md](README.md)

> 截图 / 演示动图：`docs/screenshot.png`（待补）。

## 功能

- **只读数据源接入**：Gmail、Outlook（Microsoft Graph）、Slack 频道、Zoom 会议与云端转写稿，OAuth 2.0 + PKCE；令牌加密存储（Fernet，可轮换密钥）并自动刷新；Celery Beat 定时增量同步，按账号显示状态并可重试。
- **可切换的大模型抽取**：每个用户自选 DeepSeek / GPT / Claude 并填自己的 API Key（加密保存，接口永不返回）；也可在应用内一键下载本地模型（llama.cpp 上的 Qwen3.5），下载后校验哈希并自测通过才启用。
- **防提示注入**：消息正文放在由其内容哈希生成的围栏里，模型输出严格校验，每条任务必须在原文里逐字找到出处；输出格式不对按失败处理，而不是当作"没有任务"。
- **邮件清理**：（非大模型引擎用的）促销、验证码、摘要邮件过滤；去掉引用的历史回复；抽取失败自动重试。
- **会议链接防仿冒**：只认真正的 Zoom / Teams / Meet / Webex 域名，`zoom.us@evil.example` 这类仿冒链接会被拒绝。
- **时间处理**：截止时间、时间段、只有日期三类区分；按用户时区计算；夏令时跳变等拿不准的情况进复核队列，不瞎猜；日历冲突检测。
- **复核队列**：时间不确定、疑似重复、从图片识别出的任务先等用户确认。
- **界面**：任务看板、日历、Day List、重要事项页、导入页和内置手册；日夜主题，中英文切换。
- **用户隔离**：会话登录 + CSRF；所有接口和后台任务都按用户隔离并复查归属。

## 快速开始

需要 Docker Desktop（或 Docker Engine + Compose v2）。

```bash
cp .env.example .env
docker compose up -d --build
```

打开 <http://127.0.0.1:5173/>，注册账号，到 **Connections** 选择抽取引擎并填入自己的 API Key。Windows 双击 `Start-TaskFlow.cmd`、macOS 双击 `Start-TaskFlow.command` 也能一键启动（会自动生成本地密钥）。

轻量开发模式（规则模拟抽取，不下载任何模型）：

```bash
docker compose -f compose.dev.yml up -d --build --wait
```

连接真实的 Gmail / Outlook / Slack / Zoom 账号需要各平台自己的 OAuth 应用和本地 HTTPS 网关，带截图的步骤见应用内 **Manual** 页面或 `frontend/public/guides/connect-accounts/`。没有 OAuth 应用也能用演示数据源、导入页（粘贴文字、上传文件、`.ics`）或 `python manage.py seed_demo_messages --username <用户名>` 试用。

## 测试

见英文 README 的 Tests 一节（全部在 Docker 里跑：Django 检查、迁移、PostgreSQL 上的 pytest，前端 eslint / tsc / vitest / 构建）。团队最后一次记录的本地全量运行（2026-10-13）：后端 693 个、前端 125 个测试通过。

## 我的分工

团队项目，系统主体由我完成，组员主要负责测试。我做的部分：

- 数据源接入和 API 对接：先做了 Google、Outlook、Slack 三个独立接口原型（`*-api-spike` 目录），再把 Outlook、Slack、Zoom 以只读方式接入主应用（OAuth2 + PKCE），包括 Slack 需要的本地 HTTPS 网关和统一 OAuth 回调。
- DeepSeek 抽取适配器：消息和指令隔开以防提示注入，任务必须在原文逐字找到出处。
- 邮件过滤、去引用历史、失败重试。
- 界面重做：日夜主题、中英切换、待复核队列。
- 三家模型按用户切换、本地模型可选下载。
- 修复"仿冒会议链接被当成真链接"的安全问题。

我负责设计和拆分任务，用 AI 编码代理实现了其中大部分，并逐项验收和测试。

## 致谢

感谢 COMP5703 毕设小组的组员，他们主要负责测试。

字体：本机装了 MiSans 就用，否则退到微软雅黑 / 苹方 / 系统字体；仓库不附带字体文件。

## 许可证

项目代码采用 [MIT](LICENSE)；第三方资源沿用各自许可证。
