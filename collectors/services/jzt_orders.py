from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import unquote

from django.conf import settings
from django.utils import timezone as django_timezone

from .local_env import configured


LOGIN_URL = (
    "https://jzt.jd.com/gw/index?ReturnUrl="
    "https%3A%2F%2Fjzt.jd.com%2Fjtk%2F%23%2Fcid-order"
)
XINQUXIAN_LOGIN_URL = (
    "https://jzt.jd.com/gw/index?ReturnUrl="
    "https%3A%2F%2Fjzt.jd.com%2Fjtk%2F%23%2Fcid-data"
)
FINANCIAL_LOGIN_URL = (
    "https://jzt.jd.com/gw/index?ReturnUrl="
    "https%3A%2F%2Fjzt.jd.com%2Faccount%2F%23%2FfinancialRecord"
)
API_ROOT = "https://jzt-api.jd.com/union"
FINANCE_API_ROOT = "https://atoms-api.jd.com/financecore/account"
EXPORT_DIR = Path(settings.BASE_DIR) / "jzt_exports"
STORAGE_DIR = Path(settings.BASE_DIR) / "jzt_sessions"


@dataclass(frozen=True)
class JztAccount:
    key: str
    display_name: str
    username_env: str
    password_env: str
    login_url: str = ""


ACCOUNTS = {
    "xinquxian": JztAccount(
        "xinquxian",
        "新曲线",
        "JZT_XINQUXIAN_USERNAME",
        "JZT_XINQUXIAN_PASSWORD",
        XINQUXIAN_LOGIN_URL,
    ),
    "rongfa": JztAccount(
        "rongfa", "荣发", "JZT_RONGFA_USERNAME", "JZT_RONGFA_PASSWORD"
    ),
    "rongfa_finance": JztAccount(
        "rongfa_finance",
        "荣发_养血1",
        "JZT_RONGFA_FINANCE_USERNAME",
        "JZT_RONGFA_FINANCE_PASSWORD",
        FINANCIAL_LOGIN_URL,
    ),
}

FINANCE_ASSIGNMENT_ENDPOINTS = {
    "cash": "cashassign/list",
    "award": "awardassign/list",
    "commission": "commissionassign/list",
}


class JingzhuntongError(RuntimeError):
    pass


class _TaskNotReady(JingzhuntongError):
    pass


def _credentials(account_key: str) -> tuple[JztAccount, str, str]:
    try:
        account = ACCOUNTS[account_key]
    except KeyError as exc:
        raise JingzhuntongError(f"未知京准通账号：{account_key}") from exc
    username = configured(account.username_env)
    password = configured(account.password_env)
    if not username or not password:
        raise JingzhuntongError(
            f"缺少 {account.display_name} 京准通凭据，请在本机 .env 配置对应账号项。"
        )
    return account, username, password


def _storage_state_path(account_key: str) -> Path:
    return STORAGE_DIR / f"login_state_jzt_{account_key}.json"


def _matches_account(context: Any, username: str) -> bool:
    try:
        cookies = context.cookies(["https://jzt.jd.com", "https://passport.jd.com"])
    except Exception:
        cookies = context.cookies()
    return any(
        cookie.get("name") in {"pin", "_pst"}
        and unquote(str(cookie.get("value") or "")) == username
        for cookie in cookies
    )


def _is_logged_in(context: Any, page: Any) -> bool:
    try:
        cookies = context.cookies(["https://jzt.jd.com", "https://jzt-api.jd.com"])
    except Exception:
        cookies = context.cookies()
    auth_cookie_names = {"thor", "pin", "pinId", "3AB9D23F7A4B3C9B"}
    if any(cookie.get("name") in auth_cookie_names and cookie.get("value") for cookie in cookies):
        return True
    try:
        body = page.locator("body").inner_text(timeout=1_000)
    except Exception:
        return False
    return "退出登录" in body or "退出" in body and "京准通" in body


def _first_visible(page: Any, selectors: tuple[str, ...]) -> Any | None:
    for selector in selectors:
        locator = page.locator(selector)
        for index in range(min(locator.count(), 6)):
            candidate = locator.nth(index)
            try:
                if candidate.is_visible() and candidate.is_enabled():
                    return candidate
            except Exception:
                continue
    return None


def _login_controls(page: Any) -> tuple[Any | None, Any | None, Any | None]:
    for frame in page.frames:
        username = _first_visible(frame, (
            'input[placeholder*="账号"]',
            'input[placeholder*="手机号"]',
            'input[placeholder*="邮箱"]',
            'input[name*="username"]',
            'input[name*="loginname"]',
        ))
        password = _first_visible(frame, (
            'input[type="password"]',
            'input[placeholder*="密码"]',
        ))
        login_button = _first_visible(frame, (
            'button:has-text("登录")',
            '[role="button"]:has-text("登录")',
            'input[type="submit"]',
            'input[type="button"]',
        ))
        if username is None:
            username = _first_visible(frame, ('input[type="text"]',))
        if username is not None and password is not None and login_button is not None:
            return username, password, login_button
    return None, None, None


def _open_login_page(browser: Any) -> tuple[Any, Any]:
    context = browser.new_context(viewport=None)
    page = context.new_page()
    try:
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)
    except Exception as exc:
        if "Frame has been detached" not in str(exc):
            context.close()
            raise JingzhuntongError(f"打开京准通登录页失败：{exc}") from exc
        page = context.new_page()
        try:
            page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)
        except Exception as retry_exc:
            context.close()
            raise JingzhuntongError(f"京准通页面导航失败：{retry_exc}") from retry_exc
    return context, page


def _ensure_login(context: Any, page: Any, account: JztAccount, username: str, password: str) -> None:
    state_path = _storage_state_path(account.key)
    if _matches_account(context, username) and _is_logged_in(context, page):
        context.storage_state(path=str(state_path))
        return

    username_input, password_input, login_button = _login_controls(page)
    form_deadline = time.monotonic() + 15
    while (
        (username_input is None or password_input is None or login_button is None)
        and time.monotonic() < form_deadline
    ):
        page.wait_for_timeout(500)
        if _matches_account(context, username) and _is_logged_in(context, page):
            context.storage_state(path=str(state_path))
            return
        username_input, password_input, login_button = _login_controls(page)
    if username_input is None or password_input is None or login_button is None:
        if _matches_account(context, username) and _is_logged_in(context, page):
            context.storage_state(path=str(state_path))
            return
        raise JingzhuntongError(
            f"未识别到京准通{account.display_name}登录表单；请检查当前页面是否要求人工处理。"
        )

    username_input.fill(username)
    password_input.fill(password)
    login_button.click()

    # Do not solve or bypass JD's slider/verification challenge. Leave the
    # visible browser available for the user and allow one minute to complete it.
    try:
        page.evaluate(
            "title => { document.title = title; }",
            f"京准通 {account.display_name} 登录：请完成人工验证（60 秒）",
        )
    except Exception:
        pass
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if _matches_account(context, username) and _is_logged_in(context, page):
            context.storage_state(path=str(state_path))
            return
        page.wait_for_timeout(1_000)
    raise JingzhuntongError(
        f"京准通（{account.display_name}）登录未确认。若出现验证码/滑块，请在已打开的浏览器中完成后重试；已等待 60 秒。"
    )


def _request_headers() -> dict[str, str]:
    return {
        "accept": "application/json, text/plain, */*",
        "content-type": "application/json",
        "origin": "https://jzt.jd.com",
        "referer": "https://jzt.jd.com/",
        "language": "zh_CN",
        "siteid": "0",
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
        ),
    }


def _post(context: Any, path: str, payload: dict[str, Any]) -> Any:
    from .juhuomai_throttle import wait_for_juhuomai_request

    wait_for_juhuomai_request()
    response = context.request.post(
        f"{API_ROOT}{path}?requestFrom=0",
        data=payload,
        headers=_request_headers(),
        timeout=45_000,
    )
    if not response.ok:
        raise JingzhuntongError(f"京准通接口 HTTP {response.status}：{path}")
    return response


def _json_response(
    response: Any,
    endpoint: str,
    *,
    allow_code_one_success: bool = False,
) -> dict[str, Any]:
    try:
        payload = response.json()
    except Exception as exc:
        raise JingzhuntongError(f"京准通 {endpoint} 返回非 JSON。") from exc
    if not isinstance(payload, dict):
        raise JingzhuntongError(f"京准通 {endpoint} 返回格式异常。")
    data = payload.get("data")
    response_sources = [payload]
    if isinstance(data, dict):
        response_sources.append(data)
    code = next(
        (
            source.get(key)
            for source in response_sources
            for key in ("code", "retCode", "resultCode", "statusCode")
            if source.get(key) not in (None, "")
        ),
        None,
    )
    message = next(
        (
            source.get(key)
            for source in response_sources
            for key in ("message", "msg", "error", "retMsg", "resultMsg", "subMsg", "errorMsg", "detail")
            if source.get(key) not in (None, "")
        ),
        None,
    )
    code_one_message = str(message or "").strip().lower()
    code_one_has_payload = any(
        payload.get(key) not in (None, "", {}, [])
        for key in ("data", "content", "result", "records", "list")
    )
    code_one_success = (
        allow_code_one_success
        and code in (1, "1")
        and (
            code_one_message in {"成功", "success", "ok"}
            or (message is None and code_one_has_payload)
        )
    )
    code_success = code in (None, 0, "0", 200, "200", "000000") or code_one_success
    if not code_success or payload.get("success") is False:
        detail = str(message) if message is not None else "接口未提供错误说明"
        if code is not None:
            detail += f"（code={code}）"
        elif message is None:
            detail += f"（响应字段：{', '.join(map(str, payload.keys())) or '无'}）"
        raise JingzhuntongError(f"京准通 {endpoint} 失败：{detail}")
    return payload


def fetch_jzt_finance_assignments(
    account_key: str,
    begin_date: date,
    end_date: date,
) -> dict[str, dict[str, Any]]:
    """Fetch the three Rongfa finance ledgers using its isolated JD session."""
    account, username, _password = _credentials(account_key)
    if account_key != "rongfa_finance":
        raise JingzhuntongError("财务流水接口只允许使用荣发_养血1登录态。")
    state_path = _storage_state_path(account_key)
    from playwright.sync_api import sync_playwright
    from .browser import cdp_url, start_chrome

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        if not browser.contexts:
            raise JingzhuntongError("Chrome 中没有可用的京准通会话。")

        shared_context = browser.contexts[0]
        use_shared_context = _matches_account(shared_context, username)
        if not use_shared_context and not state_path.exists():
            raise JingzhuntongError("请先点击‘重新登录京准通（荣发_养血1）’建立独立登录态。")
        context = (
            shared_context
            if use_shared_context
            else browser.new_context(storage_state=str(state_path), viewport=None)
        )
        page = context.new_page()
        try:
            try:
                page.goto(account.login_url or LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)
            except Exception as exc:
                if "Frame has been detached" not in str(exc):
                    raise
                page = context.new_page()
                page.goto(account.login_url or LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)
            if not _matches_account(context, username):
                raise JingzhuntongError(
                    "京准通当前会话不是荣发_养血1；请先重新登录该账号，不会切换其他JDS账号。"
                )

            context.storage_state(path=str(state_path))
            headers = {
                **_request_headers(),
                "referer": account.login_url or LOGIN_URL,
                "loginmode": "0",
            }
            result: dict[str, dict[str, Any]] = {}
            for index, (name, endpoint) in enumerate(FINANCE_ASSIGNMENT_ENDPOINTS.items()):
                if index:
                    time.sleep(2)
                page_size = 100
                page = 1
                records: list[dict[str, Any]] = []
                total: int | None = None
                while page <= 500:
                    payload = {
                        "beginDate": begin_date.isoformat(),
                        "endDate": end_date.isoformat(),
                        "page": page,
                        "pageSize": page_size,
                        "pin": username,
                        "assignType": "",
                        "isAllPin": 0,
                        "walletJdMediaUserIds": [],
                    }
                    response = context.request.post(
                        f"{FINANCE_API_ROOT}/{endpoint}",
                        data=payload,
                        headers=headers,
                        timeout=45_000,
                    )
                    page_result = _json_response(
                        response,
                        f"财务流水 {name}",
                        allow_code_one_success=True,
                    )
                    page_records, page_total = _finance_page_records(page_result)
                    records.extend(page_records)
                    if page_total is not None:
                        total = page_total
                    if not page_records or (
                        total is not None and len(records) >= total
                    ) or len(page_records) < page_size:
                        break
                    page += 1
                else:
                    raise JingzhuntongError(f"京准通财务流水 {name} 翻页超过上限。")
                result[name] = {"records": records, "total": total if total is not None else len(records)}
            return result
        except JingzhuntongError:
            raise
        except Exception as exc:
            raise JingzhuntongError(f"京准通荣发财务流水查询失败：{exc}") from exc
        finally:
            try:
                page.close()
            except Exception:
                pass
            if not use_shared_context:
                try:
                    context.close()
                except Exception:
                    pass


def _finance_page_records(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int | None]:
    data = payload.get("data")
    if isinstance(data, list):
        records = data
        metadata: Any = payload
    elif isinstance(data, dict):
        records = []
        for key in ("data", "list", "records", "rows", "items", "result"):
            candidate = data.get(key)
            if isinstance(candidate, list):
                records = candidate
                break
        metadata = data
    else:
        records = []
        metadata = payload

    paginator = metadata.get("paginator") if isinstance(metadata, dict) else None
    total: int | None = None
    for source in (paginator, metadata, payload):
        if not isinstance(source, dict):
            continue
        for key in ("total", "totalCount", "total_count", "recordCount"):
            value = source.get(key)
            if value not in (None, ""):
                try:
                    total = int(value)
                    break
                except (TypeError, ValueError):
                    pass
        if total is not None:
            break
    return [row for row in records if isinstance(row, dict)], total


def apply_rongfa_finance_metrics(report: dict[str, Any], days: list[date]) -> dict[str, Any]:
    """Attach Rongfa recharge and grant-compensation totals by creation date."""
    if not days:
        return {"skipped": True, "reason": "未指定日期。"}

    ledgers = fetch_jzt_finance_assignments("rongfa_finance", min(days), max(days))
    recharge_by_day: dict[date, Any] = {}
    grant_by_day: dict[date, Any] = {}
    recharge_counts: dict[date, int] = {}
    grant_counts: dict[date, int] = {}

    for record in ledgers.get("cash", {}).get("records", []):
        created_day = _finance_created_day(record)
        if created_day not in days or not _is_merchant_source(record):
            continue
        recharge_by_day[created_day] = recharge_by_day.get(created_day, 0) + _finance_amount(record)
        recharge_counts[created_day] = recharge_counts.get(created_day, 0) + 1

    for ledger_name in ("award", "commission"):
        for record in ledgers.get(ledger_name, {}).get("records", []):
            created_day = _finance_created_day(record)
            if created_day not in days:
                continue
            grant_by_day[created_day] = grant_by_day.get(created_day, 0) + _finance_amount(record)
            grant_counts[created_day] = grant_counts.get(created_day, 0) + 1

    applied = []
    for day in days:
        daily = next(
            (item for item in report.get("daily_results", []) if item.get("date") == day.isoformat()),
            None,
        )
        if daily is None:
            raise JingzhuntongError(f"腾讯日报缺少荣发 {day.isoformat()} 数据行。")
        target = next(
            (item for item in daily.get("reports", []) if item.get("name") == "荣发"),
            None,
        )
        if target is None:
            target = {"name": "荣发", "metrics": {}, "account_count": 0}
            daily.setdefault("reports", []).append(target)
        recharge = recharge_by_day.get(day, 0)
        grant_compensation = grant_by_day.get(day, 0)
        target["recharge"] = recharge
        target["grant_compensation"] = grant_compensation
        applied.append({
            "date": day.isoformat(),
            "recharge": f"{recharge:.2f}",
            "recharge_records": recharge_counts.get(day, 0),
            "grant_compensation": f"{grant_compensation:.2f}",
            "grant_records": grant_counts.get(day, 0),
        })

    return {
        "account": "荣发_养血1",
        "ledgers": {name: data.get("total", 0) for name, data in ledgers.items()},
        "applied": applied,
    }


def _finance_created_day(record: dict[str, Any]) -> date | None:
    from datetime import date, datetime
    from zoneinfo import ZoneInfo

    value = next(
        (record.get(key) for key in ("createTime", "create_time", "createdAt", "created_at", "gmtCreate") if record.get(key) not in (None, "")),
        None,
    )
    if value is None:
        return None
    if isinstance(value, (int, float)) or str(value).strip().isdigit():
        timestamp = float(value)
        if timestamp > 10_000_000_000:
            timestamp /= 1000
        return datetime.fromtimestamp(timestamp, ZoneInfo("Asia/Shanghai")).date()
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(ZoneInfo("Asia/Shanghai"))
    return parsed.date()


def _finance_amount(record: dict[str, Any]) -> Any:
    from decimal import Decimal

    for key in ("amount", "assignAmount", "money", "amountYuan", "outSum", "totalAmount"):
        value = record.get(key)
        if value not in (None, ""):
            text = str(value).replace(",", "").replace("¥", "").strip()
            try:
                return Decimal(text)
            except Exception as exc:
                raise JingzhuntongError(f"京准通财务流水金额格式异常：{key}={value!r}") from exc
    return Decimal("0")


def _is_merchant_source(record: dict[str, Any]) -> bool:
    for key in ("assignPinVo", "sourcePinVo", "fromPinVo", "outAccountVo"):
        account = record.get(key)
        if isinstance(account, dict):
            name = account.get("nickname") or account.get("pin") or account.get("name")
            if str(name or "").strip() == "商家账户":
                return True
    for key in ("assignPin", "sourceAccountName", "fromAccountName", "outAccountName"):
        if str(record.get(key) or "").strip() == "商家账户":
            return True
    return False


def _walk_dicts(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_dicts(child)


def _task_pk(payload: Any) -> str:
    keys = ("pk", "taskPk", "taskPK", "taskId", "task_id", "exportTaskId")
    for item in _walk_dicts(payload):
        for key in keys:
            if item.get(key) not in (None, ""):
                return str(item[key])
    return ""


def _task_created_at(task: dict[str, Any]) -> float:
    for key in ("createTime", "createdAt", "create_time", "created_time", "applyTime", "startTime"):
        value = task.get(key)
        if value in (None, ""):
            continue
        if isinstance(value, (int, float)):
            return float(value) / (1000 if value > 10_000_000_000 else 1)
        text = str(value).strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except ValueError:
            continue
    return 0.0


def _fresh_task(payload: dict[str, Any], generated_pk: str, started_at: float) -> dict[str, Any] | None:
    candidates = []
    for task in _walk_dicts(payload):
        pk = _task_pk(task)
        if not pk:
            continue
        if generated_pk and pk == generated_pk:
            return task
        created = _task_created_at(task)
        if created and created >= started_at - 2:
            candidates.append(task)
    if not candidates:
        return None
    return max(candidates, key=_task_created_at)


def _filename_from_headers(response: Any) -> str:
    raw = response.headers.get("content-disposition", "")
    message = Message()
    message["content-disposition"] = raw
    filename = message.get_filename() or ""
    return Path(unquote(filename)).name


def _download_url(payload: Any) -> str:
    preferred = (
        "downloadUrl",
        "download_url",
        "fileUrl",
        "file_url",
        "downloadLink",
        "reJssUrl",
        "url",
        "content",
        "data",
    )
    for item in _walk_dicts(payload):
        for key in preferred:
            value = item.get(key)
            if isinstance(value, str) and value.startswith(("https://", "http://")):
                return value
    return ""


def _save_download(context: Any, response: Any, account: JztAccount, start_day: date, end_day: date) -> Path:
    content_type = (response.headers.get("content-type") or "").lower()
    body = response.body()
    if "json" in content_type or body.lstrip().startswith((b"{", b"[")):
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception as exc:
            raise _TaskNotReady("导出文件尚未生成。") from exc
        url = _download_url(payload)
        if url:
            response = context.request.get(url, headers={"referer": "https://jzt.jd.com/"}, timeout=60_000)
            if not response.ok:
                raise _TaskNotReady(f"京准通文件下载 HTTP {response.status}。")
            body = response.body()
            content_type = (response.headers.get("content-type") or "").lower()
        else:
            message = " ".join(str(item.get(key, "")) for item in _walk_dicts(payload) for key in ("message", "msg", "error") if item.get(key))
            raise _TaskNotReady(message or "导出任务仍在处理中。")

    if not body:
        raise _TaskNotReady("京准通导出文件为空，任务可能仍在处理中。")
    header_name = _filename_from_headers(response)
    suffix = Path(header_name).suffix.lower()
    if suffix not in {".csv", ".xlsx", ".xlsm", ".zip"}:
        suffix = ".csv" if "csv" in content_type or body[:3] == b"\xef\xbb\xbf" else ".xlsx"
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    target = EXPORT_DIR / (
        f"jzt_orders_{account.key}_{start_day.isoformat()}_{end_day.isoformat()}{suffix}"
    )
    target.write_bytes(body)
    return target


def _export_payload(start_day: date, end_day: date) -> dict[str, Any]:
    return {
        "startDate": start_day.isoformat(),
        "endDate": end_day.isoformat(),
        "platformList": [213, 390, 433],
        "accountName": "",
        "accountId": "",
        "adId": "",
        "taskId": "",
        "transmitBackDeductionReason": None,
        "executorPinType": None,
        "trackPoint": None,
        "orderStatus": None,
        "adName": "",
        "reportName": "归因订单明细",
        "moduleType": 8,
    }


def login_jzt_account(account_key: str) -> dict[str, str]:
    """Refresh one isolated 京准通 login state without starting an export."""
    account, username, password = _credentials(account_key)
    from playwright.sync_api import sync_playwright
    from .browser import cdp_url, start_chrome

    state_path = _storage_state_path(account_key)
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        if not browser.contexts:
            raise JingzhuntongError("Chrome 中没有可用的京准通会话。")

        shared_context = browser.contexts[0]
        use_shared_context = _matches_account(shared_context, username)
        context = (
            shared_context
            if use_shared_context
            else browser.new_context(
                storage_state=str(state_path) if state_path.exists() else None,
                viewport=None,
            )
        )
        page = context.new_page()
        try:
            try:
                page.goto(account.login_url or LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)
            except Exception as exc:
                if "Frame has been detached" not in str(exc):
                    raise
                page = context.new_page()
                page.goto(account.login_url or LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)

            if not (_matches_account(context, username) and _is_logged_in(context, page)):
                _ensure_login(context, page, account, username, password)
            if not _matches_account(context, username):
                raise JingzhuntongError(
                    f"京准通{account.display_name}登录后账号标识不匹配，未保存登录态。"
                )

            context.storage_state(path=str(state_path))
            return {
                "account": account.display_name,
                "session_file": str(state_path),
                "status": "已确认并保存",
            }
        except JingzhuntongError:
            raise
        except Exception as exc:
            raise JingzhuntongError(f"京准通{account.display_name}登录失败：{exc}") from exc
        finally:
            try:
                page.close()
            except Exception:
                pass
            if not use_shared_context:
                try:
                    context.close()
                except Exception:
                    pass


def export_jzt_order_file(account_key: str, start_day: date, end_day: date) -> dict[str, Any]:
    account, username, password = _credentials(account_key)
    from playwright.sync_api import sync_playwright
    from .browser import cdp_url, start_chrome

    state_path = _storage_state_path(account_key)
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        if not browser.contexts:
            raise JingzhuntongError("Chrome 中没有可用的京准通会话。")
        shared_context = browser.contexts[0]
        shared_account = _matches_account(shared_context, username)
        owns_context = not shared_account
        context = (
            shared_context
            if shared_account
            else browser.new_context(
                storage_state=str(state_path) if state_path.exists() else None,
                viewport=None,
            )
        )
        page = context.new_page()
        try:
            try:
                page.goto(account.login_url or LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)
            except Exception as exc:
                if "Frame has been detached" not in str(exc):
                    raise
                page = context.new_page()
                page.goto(account.login_url or LOGIN_URL, wait_until="domcontentloaded", timeout=45_000)
            if not _matches_account(context, username):
                _ensure_login(context, page, account, username, password)
            if not _matches_account(context, username):
                raise JingzhuntongError(
                    f"京准通{account.display_name}登录后账号标识不匹配，已停止后续操作。"
                )
            context.storage_state(path=str(state_path))
            started_at = time.time()
            generated = _json_response(
                _post(context, "/pop/asyncDownload/generateTask", _export_payload(start_day, end_day)),
                "创建导出任务",
                allow_code_one_success=True,
            )
            generated_pk = _task_pk(generated)
            deadline = time.monotonic() + 180
            last_error = ""
            while time.monotonic() < deadline:
                task_list = _json_response(
                    _post(context, "/pop/asyncDownload/getTaskList", {"pageIndex": 1, "pageSize": 20}),
                    "读取导出任务",
                    allow_code_one_success=True,
                )
                task = _fresh_task(task_list, generated_pk, started_at)
                if task:
                    pk = generated_pk or _task_pk(task)
                    status = " ".join(
                        str(task.get(key, ""))
                        for key in ("status", "taskStatus", "state", "exportStatus", "statusName")
                    ).lower()
                    if any(word in status for word in ("fail", "error", "失败")):
                        raise JingzhuntongError("本次京准通导出任务失败。")
                    try:
                        downloaded = _post(context, "/pop/asyncDownload/downloadReport", {"pk": pk})
                        output = _save_download(context, downloaded, account, start_day, end_day)
                        return {
                            "account": account.display_name,
                            "task_pk": pk,
                            "path": str(output),
                            "start_date": start_day.isoformat(),
                            "end_date": end_day.isoformat(),
                        }
                    except _TaskNotReady as exc:
                        last_error = str(exc)
                page.wait_for_timeout(2_000)
            raise JingzhuntongError(
                f"京准通{account.display_name}导出任务 180 秒内未完成。{last_error}"
            )
        except JingzhuntongError:
            raise
        except Exception as exc:
            raise JingzhuntongError(f"京准通{account.display_name}自动导出失败：{exc}") from exc
        finally:
            page.close()
            if owns_context:
                context.close()


def _export_and_parse_rongfa_jzt_orders(days: list[date]) -> tuple[dict[str, Any], dict[str, Any]]:
    from .xinquxian_jds import parse_attribution_file

    if not days:
        raise JingzhuntongError("未指定荣发京准通订单查询日期。")
    export = export_jzt_order_file("rongfa", min(days), max(days))
    parsed = parse_attribution_file(
        export["path"],
        days,
        require_tencent_platform=False,
    )
    return export, parsed


def query_rongfa_jzt_order_metrics(days: list[date]) -> dict[str, Any]:
    """Export and parse Rongfa JDS orders for display without writing Feishu."""
    export, parsed = _export_and_parse_rongfa_jzt_orders(days)
    return {
        "account": "荣发",
        "source_file": export["path"],
        "source_rows": parsed["source_rows"],
        "applied": [
            {
                "date": item["date"],
                "orders": item["total_orders"],
                "paid_gmv": f"{item['paid_gmv']:.2f}",
                "refund_count": item["refund_orders"],
                "refund_gmv": f"{item['refund_gmv']:.2f}",
            }
            for item in parsed["stats"]
        ],
    }


def apply_rongfa_jzt_metrics(
    report: dict[str, Any],
    days: list[date],
    *,
    include_orders: bool = True,
) -> dict[str, Any]:
    """Merge JDS/Pivot spend and optionally exported Jingzhuntong order metrics."""
    from .xinquxian_jds import _money, fetch_jds_spend
    from .tencent_agency_finance import fetch_agency_daily_cost
    from .tencent_jds_spend import fetch_integrated_jds_spend

    if not days:
        return {"skipped": True, "reason": "未指定日期。"}
    export = None
    stats_by_day = {}
    if include_orders:
        export, parsed = _export_and_parse_rongfa_jzt_orders(days)
        stats_by_day = {item["date"]: item for item in parsed["stats"]}
    requested_days = {day.isoformat() for day in days}
    applied = []
    for daily in report.get("daily_results") or []:
        day_text = str(daily.get("date") or "")
        if not day_text or day_text not in requested_days:
            continue
        if include_orders and day_text not in stats_by_day:
            continue
        target = next(
            (item for item in daily.get("reports", []) if item.get("name") == "荣发"),
            None,
        )
        if target is None:
            target = {
                "name": "荣发",
                "metrics": {"cost": True, "orders": True, "gmv": True},
                "account_count": 0,
                "recharge": None,
                "wallet_balance": None,
                "wallet_note": "",
            }
            daily.setdefault("reports", []).append(target)
        selected_day = date.fromisoformat(day_text)
        if selected_day == django_timezone.localdate() - timedelta(days=1):
            target["cost"] = fetch_agency_daily_cost(selected_day, account="rongfa")
            cost_source = "腾讯代理商财务（陕西藏德康）"
        elif selected_day == django_timezone.localdate():
            target["cost"] = fetch_integrated_jds_spend(selected_day, account="rongfa")
            cost_source = "腾讯 JDS 多账户（上海盟耀信息科技有限公司）"
        else:
            target["cost"] = fetch_jds_spend(
                selected_day,
                product="养血荣发",
                media_channel="",
                media_channel_exclude="京准通-JDS-巨量",
            )
            cost_source = "Pivot"
        item_result = {
            "date": day_text,
            "cost": f"{target['cost']:.2f}",
            "cost_source": cost_source,
        }
        if include_orders:
            stats = stats_by_day.get(day_text)
            target.update({
                "orders": _money(stats["total_orders"]),
                "gmv": _money(stats["paid_gmv"]),
                "refund_count": _money(stats["refund_orders"]),
                "refund_gmv": _money(stats["refund_gmv"]),
                "order_source": "京准通JDS订单",
                "refund_note": "京准通JDS退款订单",
            })
            item_result.update({
                "orders": stats["total_orders"],
                "gmv": f"{stats['paid_gmv']:.2f}",
                "refund_orders": stats["refund_orders"],
                "refund_gmv": f"{stats['refund_gmv']:.2f}",
            })
        applied.append(item_result)
    result = {
        "account": "荣发",
        "applied": applied,
    }
    if export:
        result["source_file"] = export["path"]
        result["task_pk"] = export["task_pk"]
        result["source_rows"] = parsed["source_rows"]
    else:
        result["order_export_skipped"] = True
        result["reason"] = "按当前荣发流程跳过京准通订单导出；订单及退款字段沿用腾讯报告结果。"
    return result

