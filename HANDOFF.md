# Project Handoff

Updated: 2026-12-08. This repository's current code and configuration define the active business scope. Older scripts and chat history are background only; do not restore removed products or tables based on historical references.

## Runtime

- Project directory: `C:\Users\Administrator\Desktop\pytest`
- Local UI: `http://127.0.0.1:8010/`
- Time zone: `Asia/Shanghai`; `db.sqlite3` is local state and is not versioned.
- Install/run: `py -m pip install -r requirements.txt`, `py -m playwright install chromium`, `py manage.py migrate`, then `py manage.py runserver 127.0.0.1:8010`.
- Browser automation uses Playwright and the configured Chrome/CDP profile. Login sessions must be recreated on each machine; do not copy session files through Git.
- `D:\自动做表代码\cord` is a separate legacy automation project. Do not overwrite it or treat it as the current app.

## Active Scope

- Tencent daily reports: 瑞隆安、荣发、百年尚氏, plus CID-backed 肠胃宁、咽炎片、天麻胶囊、调经膏、葡萄糖酸钙.
- New Curve is a separate flow: Tencent spend, Jingzhuntong JDS data, and Juhomai order exports/parsing, followed by reconciliation and Feishu sync.
- Rongfa daily spend is read from Pivot. The standard flow skips the `养血3` Jingzhuntong order export and uses Tencent report order/refund fields; `养血1` is a separate Jingzhuntong finance session for recharge and grant-compensation amounts. The `养血3` login action is retained, but the current daily flow does not create its order-export task.
- 桂圆 has been removed from the active project. Historical products such as 珍疏服、沙棘 and 乌鸡白凤丸 are not part of the default sync.
- Douyin parsing processes shops that have matching source archives. 普安 is not permanently skipped; skip it only for a run when its archive is absent.

## Credentials and Local Secrets

This is a public repository. It intentionally contains **no account usernames/passwords, bot webhook URLs, app secrets, access tokens, or browser sessions**. Obtain credentials from the team's approved private password manager or administrator; do not add them to source, documentation, issues, or commits.

Create a local `.env` from `.env.example` and enter credentials out-of-band. `.env` is ignored by Git. Current variable groups include `JZT_*`, `YIXIKEJI_*`, `YIPINTEMIAN_*`, and local Django/browser settings. Feishu application credentials and user tokens stay in ignored `feishu_local.json` and `feishu_user_token.json` files.

For Feishu OAuth on a new machine, start the app locally and open `http://127.0.0.1:8010/feishu/oauth/start/`. Ensure the OAuth callback can reach the local server. Add the Feishu application bot to the target chat and grant the permissions required by the application; image messages use the application bot, not the retired custom-webhook flow.

If an account or token was ever committed to a repository, rotate it even after the commit history is rewritten.

## Local-Only Files

These are deliberately excluded from version control and should be configured or recreated on the destination machine:

- `.env`, `feishu_local.json`, `feishu_user_token.json`, `yipintemian_token.json`
- `login_state_*.json`, `login_state_*.txt`, `jzt_sessions/`, `tencent_ads_api_state.json`
- `db.sqlite3`, `jzt_exports/`, browser profiles, captured API responses, reports, and downloaded archives
- Douyin OTP bridge service; default local endpoint is `http://127.0.0.1:8787`. The phone-side APK/service must be started separately.

The Douyin product-ID/operator mapping is stored in `douyin_order_products.json`; review personal information before adding new mappings.

## Current Feishu Documents

Document links and sheet mappings are maintained in `collectors/services/feishu_sheets.py`. Row numbers are not stable identifiers and must not be hardcoded as permanent locations.

- Rongfa: https://rcn61yb2sxgc.feishu.cn/wiki/DBzMwX65bi99QFkW7iZczlLSnpb
- OceanEngine daily report: https://rcn61yb2sxgc.feishu.cn/wiki/SO99w705wiuJdfkd5P4cxRjdnph
- New Curve: https://rcn61yb2sxgc.feishu.cn/wiki/MsNfwxH3IiD3Xqk4ldAcoDLZnKf
- 肠胃宁/咽炎片/天麻胶囊/葡萄糖酸钙: https://rcn61yb2sxgc.feishu.cn/wiki/Nam1ww7txikBqTkaaFRcRHlGnJg
- 京万红调经膏: https://rcn61yb2sxgc.feishu.cn/wiki/EOJ3w3YsqiZvsokdryocIGZMnmf
