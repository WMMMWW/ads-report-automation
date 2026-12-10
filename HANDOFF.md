# 项目交接文档（HANDOFF）

> 更新日期：2026-12-10
>
> **以本仓库当前代码、配置与本文档为准。** 历史聊天记录与旧脚本仅供背景参考，切勿按历史记录恢复已下线产品、已删表或旧取数口径。

---

## 1. 项目概览与仓库信息

- **项目定位**：广告日报与店铺订单自动化 Web 工具（Django + Playwright + 飞书开放平台 API），覆盖腾讯广告日报、CID 商品、荣发/新曲线 JDS 与财务、聚好麦订单、巨量引擎日报、抖音商城订单导出与解析。
- **本机工作目录**：`C:\Users\Administrator\Desktop\pytest`
- **GitHub 仓库**：`https://github.com/WMMMWW/ads-report-automation.git`（默认分支 `main`）
- **历史旧项目隔离**：`D:\自动做表代码\cord` 是独立的历史定时脚本项目；本机 `8000` 端口可能运行其他项目。**禁止覆盖旧项目，禁止误杀非 `8010` 的进程。**
- **时区与本地数据库**：`Asia/Shanghai`；`db.sqlite3` 为本机状态（保存默认标签配置等），不纳入 Git。

---

## 2. 运行环境与部署/重启方式

### 2.1 首次安装（新机器）
Windows 环境若 `python` 指向失效的 WindowsApps 占位程序，请统一使用 `py -3` 或 `py -3.12`：

```powershell
cd C:\Users\Administrator\Desktop\pytest
py -3.12 -m pip install -r requirements.txt
py -3.12 -m playwright install chromium
py -3.12 manage.py migrate
py -3.12 manage.py runserver 127.0.0.1:8010 --noreload
```

- **本地访问地址**：`http://127.0.0.1:8010/`
- **健康检查接口**：`GET http://127.0.0.1:8010/health/`（返回 `{"ok": true}`）

### 2.2 代码更新后重新加载服务（重要）
本机生产/日常运行实例通常以 `--noreload` 启动（避免 Playwright 浏览器上下文与并发锁在热重载时异常）。**每次修改 Python 代码后，必须定向重启 8010 监听进程**：

1. 通过端口 `8010` 定位当前 PID，并核验命令行确实是 `pytest` 的 `manage.py runserver 127.0.0.1:8010`；
2. 仅停止该 PID，重新在 `C:\Users\Administrator\Desktop\pytest` 下启动 `py -3.12 manage.py runserver 127.0.0.1:8010 --noreload`；
3. 访问 `/health/` 与 `/reports/tencent-ads/` 确认均返回 `HTTP 200`。

### 2.3 浏览器自动化与 CDP 配置
- 浏览器自动化基于 Playwright，复用本机 Chrome CDP（默认 `127.0.0.1:9222`，用户数据目录 `C:\pw-cdp-profile`，可通过 `.env` 调整）。
- 启动带调试端口的 Chrome 可参考 [start_group_d_chrome.ps1](start_group_d_chrome.ps1)，或使用 `py -3.12 manage.py collect_login_states --keep-open`。
- 登录态与会话文件与机器/浏览器环境强绑定，**严禁通过 Git 复制登录态文件**，换机后需在新机器重新登录生成。

---

## 3. 当前有效业务范围与取数口径

### 3.1 腾讯广告常规日报 & CID 商品
- **常规日报**：瑞隆安、荣发、百年尚氏（标签映射：调经膏 → `京万红`，葡萄糖酸钙 → `葡萄糖`，百年尚氏 → `百年`）。
- **CID 商品**：肠胃宁、咽炎片、天麻胶囊、调经膏、葡萄糖酸钙。
- **已下线/不纳入默认同步**：`桂圆` 已从项目移除；历史产品 `珍疏服`、`沙棘`、`乌鸡白凤丸` 不在默认同步范围内。
- **限流控制**：所有腾讯接口经过 [tencent_throttle.py](collectors/services/tencent_throttle.py) 限流；遇限流提示先等待，不要连续点击。

### 3.2 荣发与新曲线 JDS 消耗取数口径（2026-12-09 ~ 12-10 最新）
荣发 JDS 与新曲线 JDS 的消耗**不再统一读本地 Pivot**，已按日期分流为两套腾讯官方接口（历史其他日期才回退 Pivot）：

| 维度 | 新曲线 JDS | 荣发 JDS | 核心代码 |
|---|---|---|---|
| **昨日消耗** | `https://e.qq.com/agp/report/get_cost_rpt_list`<br>广告主页 `/ams/agency/report-finance/advertiser`<br>固定 `agency_uid=68044314`、`group_name=管佳康`、`group_by[]=uid` | `https://e.qq.com/agp/report/get_cost_rpt_list`<br>代理商汇总页 `/ams/agency/report-finance/agency`<br>固定并强校验 `agency_uid=69092276`、`group_by[]=agency_uid` | [tencent_agency_finance.py](collectors/services/tencent_agency_finance.py) |
| **今日消耗** | `https://ad.qq.com/api/v3.0/integrated_list_multiaccount/get`<br>动态翻页搜索 `广东储牌药业`，强校验全部账户名均为 `广东储牌药业有限公司` | `https://ad.qq.com/api/v3.0/integrated_list_multiaccount/get`<br>动态翻页搜索 `上海盟耀信息科技有限公司`，强校验全部账户名均为 `上海盟耀信息科技有限公司` | [tencent_jds_spend.py](collectors/services/tencent_jds_spend.py) |
| **风控/异常保护** | 绝不把 110018/空列表/名不符静默当 0 写入 | 绝不把账号错配/110018/空列表静默当 0 写入 | 同上 |

**关键实现细节（排错必看）**：
1. **`e.qq.com` 与 `ad.qq.com` 的 `g_tk` 不能混用**：[tencent_agency_finance.py](collectors/services/tencent_agency_finance.py) 打开对应财务页后，直接监听并捕获 `e.qq.com` 真实发出的 `/agp/report/get_cost_rpt_list` 请求里的 `g_tk`，再在同源页面内 `fetch`。
2. **双代理商共存**：浏览器当前 Cookie 停在荣发 `agency_uid=69092276` 时，查询荣发会强校验当前会话 UID 匹配；查询新曲线则会固定发送 `agency_uid=68044314` + `管佳康`，无需人工来回切代理商账号。
3. **汇总字段优先**：代理商财务接口有时 `list` 为空但 `data.summary.cost` 有准确汇总值，代码优先读取 `summary.cost`。
4. **多账户接口 CSRF 头**：`ad.qq.com` 的账号列表与多账户汇总接口都必须携带 `mp-tk: 5381` 与 `g-tk`，否则会触发 `check csrf fail`。

### 3.3 荣发订单与财务流水分工
- **常规“同步到飞书”**：荣发消耗走上述新接口，**跳过** `养血3` 京准通订单导出（沿用腾讯报告订单/退款字段），同时用 `养血1` 查财务充值与赠款赔付。
- **“查询并同步荣发数据”**：荣发完整单表同步——腾讯消耗 + `养血3` 京准通自动导出解析订单/实付 GMV/退款 + `养血1` 财务充值与赠款赔付，写入荣发飞书表（保留账户余额公式/结构）。
- **“查询荣发京准通订单”**：仅用 `养血3` 导出并解析昨天/今天订单数、实付 GMV、退款次数、退款金额，页面展示，不写飞书。
- **“查询并同步荣发金额数据”**：仅用 `养血1` 独立财务会话查询昨天和今天的充值与赠款赔付，**仅更新荣发表的 N 列（充值）与 P 列（赠款赔付）**，不改动 O 列账户余额及其他列。
- **重要隔离**：`养血3`（订单）与 `养血1`（财务）是两套独立京准通会话，切勿混登。

### 3.4 新曲线完整流程与聚好麦
- 入口按钮“查询新曲线数据”在 `_YIXIKEJI_FLOW_LOCK` 互斥锁下串行执行三步：
  1. 腾讯普通分段（`新曲线`、`-通`）消耗写入 D 列；
  2. 新曲线 JDS：上述昨日/今日消耗 + `xinquxian` 京准通自动导出订单，写入 JDS 分段（D/F/G/K/O/P）；
  3. 新曲线聚好麦：分别导出并解析昨天、今天订单压缩包，写入 F/G/K/O/P（总订单、支付订单、支付金额、退款订单、退款金额）。
- **站内信弹窗处理**（2026-12-10 修复）：聚好麦下载中心若出现 `.station-message-detail-modal` 强制阅读通知，代码会自动将 `.detail-content.common_scroll_y` 滚到底部并派发 `scroll` 事件以解禁“我已知悉”，随后触发 DOM 点击并等待弹窗关闭。
- **原始未解析 Excel 保留**：每次解压后会在解析前保留原始 Excel，页面提供 `/reports/xinquxian/raw-file/?path=...` 下载链接供人工复核。若聚好麦某天失败，页面报错提示，**绝不当 0 写入**。

### 3.5 巨量引擎与抖音商城
- **巨量引擎日报**（`/reports/oceanengine/`）：按 `展示名=搜索关键词` 查询今天/昨天 ROI2、flow cost 与共享钱包核对（含北国熊宝 `zy` 前缀校验），核对无红错再写飞书。
- **抖音商城导单与解析**（`/reports/douyin-mall-files/`、`/reports/douyin-mall-parser/`）：
  - 导单阶段依赖手机端 OTP 桥接服务（默认 `http://127.0.0.1:8787`，公网/Tailscale 可配 `OTP_BRIDGE_PUBLIC_URL`），手机端 APK/服务需单独启动。
  - 解析阶段按 [douyin_order_products.json](douyin_order_products.json) 的商品 ID / 投放人映射汇总并对比巨量数据；`普安` 不永久跳过，仅当日无 ZIP 时在页面勾选本次跳过。

---

## 4. 目录与核心文件索引

| 路径 | 职责 |
|---|---|
| [site_automation/urls.py](site_automation/urls.py) | 页面路由、`/health/`、飞书 OAuth 回调、新曲线原始文件下载 |
| [collectors/urls.py](collectors/urls.py) | `/api/` 下的 JSON 接口路由 |
| [collectors/views.py](collectors/views.py) | 所有页面视图、按钮动作分发、串行锁 `_YIXIKEJI_FLOW_LOCK`、飞书 OAuth 续跑 |
| [collectors/services/tencent_ads_reports.py](collectors/services/tencent_ads_reports.py) | 腾讯广告常规日报查询、账户聚合、`120009` 登录态失效识别 |
| [collectors/services/tencent_agency_finance.py](collectors/services/tencent_agency_finance.py) | `e.qq.com` 代理商财务昨日消耗查询（动态捕获 `g_tk`、荣发/新曲线分流） |
| [collectors/services/tencent_jds_spend.py](collectors/services/tencent_jds_spend.py) | `ad.qq.com` 多账户今日 JDS 消耗查询（动态搜账户 + 名称强校验） |
| [collectors/services/jzt_orders.py](collectors/services/jzt_orders.py) | 京准通多账号登录隔离、订单导出解析、荣发资金流水与荣发/新曲线汇总 |
| [collectors/services/xinquxian_jds.py](collectors/services/xinquxian_jds.py) | 新曲线 JDS 归因 CSV 解析、消耗路由（昨代理商/今多账户/旧 Pivot）与飞书核对写入 |
| [collectors/services/juhuomai_xinquxian.py](collectors/services/juhuomai_xinquxian.py) | 新曲线聚好麦导出、站内信弹窗处理、原始 Excel 留存与解析 |
| [collectors/services/feishu_sheets.py](collectors/services/feishu_sheets.py) | 飞书 OAuth、表格读写底层封装、当前飞书文档 Token 映射 |
| [collectors/services/feishu_tencent_sync.py](collectors/services/feishu_tencent_sync.py) | 腾讯常规表/荣发表同步、跨月建表、余额快照与公式保护 |
| [collectors/services/feishu_cid_sync.py](collectors/services/feishu_cid_sync.py) | CID 拼多多全店表同步 |
| [collectors/services/feishu_xinquxian_sync.py](collectors/services/feishu_xinquxian_sync.py) | 新曲线消耗与聚好麦订单飞书写入 |
| [collectors/services/feishu_tencent_images.py](collectors/services/feishu_tencent_images.py) | 飞书应用机器人发图（管理命令 `send_feishu_tencent_images`） |
| [collectors/services/oceanengine_reports.py](collectors/services/oceanengine_reports.py) | 巨量引擎查询与核对 |
| [collectors/services/douyin_mall_files.py](collectors/services/douyin_mall_files.py) | 抖音商城订单导出与 OTP 桥接 |
| [collectors/services/douyin_order_parser.py](collectors/services/douyin_order_parser.py) | 抖音商城 ZIP 解压解析与飞书同步 |
| [OPERATIONS.md](OPERATIONS.md) | 各页面每个按钮的详细用途与注意事项 |

---

## 5. 飞书文档与工作表映射

当前文档 Token 统一维护在 [collectors/services/feishu_sheets.py](collectors/services/feishu_sheets.py) 的 `FEISHU_DOCS` 中。**行号会随月份与插入变化，严禁硬编码行号代替日期定位。**

| 业务表 | 飞书链接 |
|---|---|
| 瑞隆安 | https://rcn61yb2sxgc.feishu.cn/wiki/IHOEwuFABiRGNdkygilcftPOncb |
| 荣发 | https://rcn61yb2sxgc.feishu.cn/wiki/DBzMwX65bi99QFkW7iZczlLSnpb |
| 百年尚氏 | https://rcn61yb2sxgc.feishu.cn/wiki/Xm2IwDb2DiPrBQkYFXGcTpE8n2U |
| 新曲线 | https://rcn61yb2sxgc.feishu.cn/wiki/MsNfwxH3IiD3Xqk4ldAcoDLZnKf |
| 肠胃宁 / 咽炎片 / 天麻胶囊 / 葡萄糖酸钙 / 巨量起起 | https://rcn61yb2sxgc.feishu.cn/wiki/Nam1ww7txikBqTkaaFRcRHlGnJg |
| 京万红调经膏 | https://rcn61yb2sxgc.feishu.cn/wiki/EOJ3w3YsqiZvsokdryocIGZMnmf |
| 巨量引擎日报 | https://rcn61yb2sxgc.feishu.cn/wiki/SO99w705wiuJdfkd5P4cxRjdnph |

---

## 6. 凭据、密钥与本机配置文件（安全边界）

> **⚠️ 安全声明**：本仓库为**公开（Public）仓库**，严禁将任何账号密码、Cookie、Token、飞书 `app_secret` 或机器人密钥写入代码、文档、Issue 或 Git 提交记录。实际凭据请通过团队内部加密通道/密码管理器向项目负责人离线获取。若历史上误提交过凭据，必须立即轮换密码与密钥。

### 6.1 `.env`（复制自 [.env.example](.env.example)，已被 `.gitignore` 忽略）
需在本机项目根目录创建 `.env` 并填入以下分组变量：
- **Django 基础**：`DJANGO_SECRET_KEY`、`DJANGO_DEBUG`、`DJANGO_ALLOWED_HOSTS`
- **京准通三套隔离账号**：
  - `JZT_XINQUXIAN_USERNAME` / `JZT_XINQUXIAN_PASSWORD`（新曲线 JDS）
  - `JZT_RONGFA_USERNAME` / `JZT_RONGFA_PASSWORD`（荣发_养血3 JDS 订单）
  - `JZT_RONGFA_FINANCE_USERNAME` / `JZT_RONGFA_FINANCE_PASSWORD`（荣发_养血1 财务流水）
- **聚好麦 & 一品特棉**：
  - `YIXIKEJI_USERNAME` / `YIXIKEJI_PASSWORD`
  - `YIXIKEJI_XINQUXIAN_USERNAME` / `YIXIKEJI_XINQUXIAN_PASSWORD`
  - `YIPINTEMIAN_ACCOUNT` / `YIPINTEMIAN_PASSWORD`
- **浏览器 CDP 与目录**：`CHROME_CDP_HOST`、`CHROME_CDP_PORT`、`CHROME_PROFILE_DIR`、`LOGIN_STATE_DIR`、`TENCENT_ADS_API_STATE_FILE`
- **OTP 桥接**：`OTP_BRIDGE_URL`、`OTP_BRIDGE_PUBLIC_URL`

### 6.2 飞书应用凭据与 OAuth / 机器人配置（均为本机 gitignored 文件）
1. **`feishu_local.json`**（放在项目根目录）：
   ```json
   {
     "app_id": "<飞书自建应用 App ID>",
     "app_secret": "<飞书自建应用 App Secret>"
   }
   ```
2. **`feishu_user_token.json`**（OAuth 自动生成与刷新）：
   - 启动 `8010` 后访问 `http://127.0.0.1:8010/feishu/oauth/start/` 完成授权，回调地址为 `http://127.0.0.1:8010/feishu/oauth/callback/`；
   - 所需权限范围见 `feishu_sheets.py` 中 `FEISHU_OAUTH_SCOPES`（含 `sheets:spreadsheet`、`drive:export:readonly`、`docs:document:export`、`wiki:node:read`、`offline_access`）。
3. **飞书应用机器人发图**：
   - 旧版自定义 Webhook 已废弃，现统一使用飞书自建应用机器人（需拉入“腾讯日报表”群并开通图片上传/消息发送权限）；
   - 页面无独立按钮，通过命令触发：`py -3.12 manage.py send_feishu_tencent_images`。

### 6.3 其他仅本机保留的文件/目录（不入 Git）
- 登录态与会话：`login_state_*.json`、`login_state_*.txt`、`jzt_sessions/`、`tencent_ads_api_state.json`、`yipintemian_token.json`
- 运行数据与产物：`db.sqlite3`、`jzt_exports/`、下载/解压压缩包、调试截图、日志文件

---

## 7. 验证、测试与常见故障排查

### 7.1 自动化测试与系统检查
```powershell
cd C:\Users\Administrator\Desktop\pytest
py -3.12 manage.py check
py -3.12 manage.py test collectors.tests --verbosity 1
```

### 7.2 常见问题速查
| 现象 / 报错 | 根因 | 处理方式 |
|---|---|---|
| `120009 - Ticket/Token is expired` | 腾讯广告登录票据过期 | 在 `/reports/tencent-ads/` 点击“重新登录腾讯广告”并在 Chrome 完成登录 |
| `110018`（代理商财务接口拒绝） | `e.qq.com` 代理商页环境风控、跨站混用了 `ad.qq.com` 的 `g_tk`、或浏览器当前代理商身份异常 | 确认 8010 已重启加载最新代码；在 Chrome 打开 `e.qq.com` 代理商汇总页确认登录及安全验证后重试 |
| `check csrf fail` | `ad.qq.com` 请求缺失 `mp-tk` 或 `g-tk` 过期 | 确认使用最新代码并刷新腾讯广告登录态 |
| `账户名校验警告` | 腾讯多账户关键词搜索结果混入了非目标公司名称 | 人工在腾讯广告后台核对账户名，**不要跳过校验强行写入** |
| 聚好麦下载按钮被弹窗遮挡 | 下载中心强制阅读站内信未滚到底部 | 确认 8010 已加载 2026-12-10 的 `_dismiss_station_message_modal` 修复；若文案变化可在 Chrome 手动点“我已知悉”后重试 |
| 京准通 `code=1` 创建导出任务失败 | 京准通对应子账号会话失效或验证码拦截 | 点击对应账号的“重新登录京准通（...）”按钮（注意区分新曲线 / 养血3 / 养血1） |
| 飞书接口报 `99991661/99991663/unauthorized` | `feishu_user_token.json` 过期或权限不足 | 页面会自动跳飞书 OAuth 授权，或手动访问 `/feishu/oauth/start/` 后重试 |
| 改完代码页面行为没变化 | 8010 进程用了 `--noreload` 仍在跑旧代码 | 按第 2.2 节重启 8010 进程 |
