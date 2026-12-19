# Katabump-Renewal

基于 GitHub Actions + SeleniumBase 的 Katabump 自动续期脚本，支持多账号、可选代理与 Telegram 通知。

## 1. 仓库结构

- `/home/runner/work/Katabump-Renewal/Katabump-Renewal/main.py`：登录、验证、续期主逻辑
- `/home/runner/work/Katabump-Renewal/Katabump-Renewal/proxy_handler.py`：解析 `PROXY_URL` 并生成 sing-box `config.json`
- `/home/runner/work/Katabump-Renewal/Katabump-Renewal/.github/workflows/renew.yml`：定时/手动运行的工作流
- `/home/runner/work/Katabump-Renewal/Katabump-Renewal/login.json.template`：账号 JSON 示例

---

## 2. 环境变量

### 2.1 必填：账号配置（二选一）

#### 方式 A：`USERS_JSON`（推荐，多账号）

- 变量名：`USERS_JSON`
- 类型：JSON 字符串数组
- 支持字段：`username` 或 `email`，以及 `password`

示例：

```json
[{"username": "your_email@example.com", "password": "your_password"}, {"username": "another@example.com", "password": "pwd"}]
```

#### 方式 B：单账号

- `KATABUMP_EMAIL`
- `KATABUMP_PASSWORD`

> 脚本会优先读取 `USERS_JSON`；若未配置，再回退到 `KATABUMP_EMAIL` / `KATABUMP_PASSWORD`。

### 2.2 可选变量

- `PROXY_URL`：代理节点分享链接；配置后工作流会启动 sing-box，并通过 `http://127.0.0.1:8080` 出站
- `格式示例:
- `vmess：vmess://base64EncodedJSON
- `vless：vless://uuid@host:port?security=tls&type=ws&...#name
- `hy2：hy2://password@host:port?sni=xxx
- `sock5：socks5://user:pass@host:port
- 
- 支持在 `PROXY_URL` 中填写**多个节点链接**（换行 / 逗号 / 分号分隔）：脚本会生成 `node-1..node-N`，workflow 启动 sing-box 后逐个探测节点并自动切换到第一个可用节点（`proxy_handler.py --list-nodes / --current-final / --set-final <tag>`），主程序重试时从当前节点开始继续往后轮换，并在切换后校验出口 IP 是否真的变化；只有 1 个节点时不会做无意义的重复重试。
  - **记住可用节点**：某个节点成功完成登录/续期后，会把节点 tag 写入 `.session_cache/preferred_node.txt`（随 `actions/cache` 跨运行保存）；下次运行的健康检查会优先使用该节点（出口 IP 曾被 Turnstile 放行），不可达时再按原顺序尝试其它节点。
  - **坏节点快速失败**：多节点模式下，Turnstile 复选框点击 2 次（约 18 秒）仍拿不到 token 就判定该出口 IP 被风控，跳过键盘/盲点/25 秒收尾/刷新重试，直接切换下一个节点（单节点模式仍会走完整重试流程）。
- `KATABUMP_COOKIES`：已登录账号的 Cookie，配置后优先用它直接进入 `/dashboard`，**跳过登录页和 Turnstile**；未生效/过期时自动回退账号密码登录
  - 获取方式：用 `tools/export_katabump_cookies.js` 在浏览器控制台导出（贴到 DevTools Console 运行；`katabump_s`/`kata_t` 若为 HttpOnly，按脚本内说明用 `kbCookiesFromCurl(\`...\`)` 从 Copy as cURL 文本里提取）
  - 也可以手动：DevTools → Network → 复制 `/dashboard` 请求的整行 `Cookie:` 值（`name=value; name2=value2`），或直接粘贴 JSON 对象/数组
  - 使用前脚本会先用纯 HTTP 请求校验 `/dashboard` 的跳转链：使用带 Cookie Jar 的 `requests.Session` 跟随跳转（能正确处理“302 回同一 URL + 刷新 Cookie”的站点行为，日志会标出每跳的 Set-Cookie 名字）；被单独判定失效的 Cookie 会被剔除，只有全部组合都明确跳转到 `/auth/login` 才会跳过浏览器直接回退账号密码登录，`loop`/被 CF 质询等情况仍交给浏览器验证
  - **自动保存复用**：账号密码登录（或 Cookie 登录成功）后会把会话 Cookie 保存到 `.session_cache/katabump_cookies.txt`（日志会打印保存项的有效期与未缓存的第一方 Cookie 名），工作流通过 `actions/cache` 跨运行保存；下次运行即使没配 `KATABUMP_COOKIES`（或配置的已失效）也会自动用它免登录（仅单账号模式启用，缓存不会上传到 Artifact）
- `TG_BOT_TOKEN`：Telegram Bot Token（通知可选）
- `TG_CHAT_ID`：Telegram Chat ID（通知可选）——多节点重试时只在账号最终结果确定后推送一条（成功/未到时间，或“节点尝试均失败”并附每个节点的失败原因），中间失败尝试不再单独推送
- `NODE_ATTEMPTS`：每个账号的最大节点重试次数，默认 `3`（实际生效次数不超过可用节点数；单节点时恒为 1）

### 2.3 工作流内部变量（无需手动配置）

以下变量由工作流自动注入给脚本，不需要在 Secrets 中手动添加：

- `IS_PROXY`
- `PROXY_SERVER`

---

## 3. GitHub 部署教程（详细步骤）

### 步骤 1：Fork 并启用 Actions

1. Fork 本仓库到你的 GitHub 账号。
2. 进入你自己的仓库页面，确认 `Actions` 功能已启用。

### 步骤 2：配置 Secrets

1. 打开：`Settings -> Secrets and variables -> Actions`
2. 点击 `New repository secret`，逐个添加：
   - 必填（二选一）：
     - `USERS_JSON`，或
     - `KATABUMP_EMAIL` + `KATABUMP_PASSWORD`
   - 可选：
     - `PROXY_URL`
     - `KATABUMP_COOKIES`（推荐：复用已登录 Cookie，跳过登录 Turnstile）
     - `TG_BOT_TOKEN`
     - `TG_CHAT_ID`
     - `NODE_ATTEMPTS`（不填默认 3；单节点时自动只跑 1 次）

### 步骤 3：手动首次运行

1. 打开 `Actions` 页。
2. 选择工作流：`Katabump Auto Renew`。
3. 点击 `Run workflow` 执行一次，检查日志是否正常。

### 步骤 4：定时运行

- 当前默认定时：每天 UTC `00:00`（北京时间 `08:00`）。
- 如需调整，编辑文件：
  `/home/runner/work/Katabump-Renewal/Katabump-Renewal/.github/workflows/renew.yml`
  中的 `cron` 表达式。

### 步骤 5：查看结果与排错文件

工作流会上传 `renew-artifacts`，常见文件包括：

- `screenshots/` 与 `*.png`：页面截图（失败时另存同名 `.html` 页面源码）
- `singbox.log`：代理日志（启用代理时）
- `renew.log`：主程序完整运行日志（含 Cookie 探测/节点切换/Turnstile 处理过程）
- 注意：`config.json`（含节点凭据）和 `.session_cache/`（含登录 Cookie）均不会上传到 Artifact

---

## 4. 本地部署与运行

### 4.1 环境准备

- Python 3.12（建议）
- Chrome 浏览器
- Linux 下建议可用 Xvfb（无头环境）

### 4.2 安装依赖

```bash
pip install seleniumbase requests
seleniumbase install chromedriver
```

### 4.3 设置环境变量并运行

#### 多账号示例

```bash
export USERS_JSON='[{"username":"user@example.com","password":"your_password"}]'
python3 /home/runner/work/Katabump-Renewal/Katabump-Renewal/main.py
```

#### 单账号示例

```bash
export KATABUMP_EMAIL='user@example.com'
export KATABUMP_PASSWORD='your_password'
python3 /home/runner/work/Katabump-Renewal/Katabump-Renewal/main.py
```

#### 启用代理（可选）

```bash
export PROXY_URL='你的代理链接'
python3 /home/runner/work/Katabump-Renewal/Katabump-Renewal/proxy_handler.py
```

---

## 5. 常见问题

### Q1：日志提示“未配置 USERS_JSON 或 KATABUMP_EMAIL/KATABUMP_PASSWORD”

- 原因：账号变量未配置，或 JSON 格式错误。
- 处理：优先检查 `USERS_JSON` 是否为合法 JSON 数组，且每项包含账号和密码。

### Q2：代理启动失败或连通性失败

- 检查 `PROXY_URL` 是否有效。
- 在 Actions Artifact 中下载 `singbox.log` 查看失败原因。

### Q3：没有收到 Telegram 通知

- 检查 `TG_BOT_TOKEN` 与 `TG_CHAT_ID` 是否正确。
- 未配置这两个变量时，脚本会跳过通知，但不影响续期。

---

## 6. 安全建议

- 所有账号和令牌仅放在 GitHub Secrets，不要写入仓库文件。
- 建议先用测试账号验证流程，再切换正式账号。
