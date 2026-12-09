from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote, urlencode
from urllib.parse import urlparse

from .tencent_session import resolve_tencent_api_state, with_tencent_context
from .tencent_throttle import wait_for_tencent_request


AGENCY_COST_URL = "https://e.qq.com/agp/report/get_cost_rpt_list"
AGENCY_REPORT_PATH = "/ams/agency/report-finance/advertiser"
AGENCY_BM_ID = "65889080"
AGENCY_UID_LIST = ("68044314", "69092276", "77593774")
AGENCY_COST_GROUPS = {
    "xinquxian": "管佳康",
    "rongfa": "陕西藏德康",
}
PAGE_SIZE = 10
MAX_PAGES = 100
_ROW_KEYS = ("list", "rows", "records", "items", "report_list", "reportList", "cost_rpt_list", "costRptList")
_COST_KEYS = ("cost", "total_cost", "stat_cost", "cost_sum", "spend")


class TencentAgencyFinanceError(RuntimeError):
    pass


def _referer(day: date, group_name: str) -> str:
    params = json.dumps(
        {
            "date": {"start_time": day.isoformat(), "end_time": day.isoformat()},
            "industry_id_list": [],
            "group_name": group_name,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return f"https://e.qq.com{AGENCY_REPORT_PATH}?params={quote(params, safe='')}"


def _form_fields(day: date, group_name: str, page: int, agency_uid: str) -> list[tuple[str, str]]:
    fields = [
        ("bm_id", AGENCY_BM_ID),
        ("agency_uid", agency_uid),
        ("begin_date", day.isoformat()),
        ("end_date", day.isoformat()),
        ("group_name", group_name),
        ("page", str(page)),
        ("page_size", str(PAGE_SIZE)),
        ("group_by[]", "uid"),
    ]
    fields.extend(("agency_uid_list[]", agency_uid) for agency_uid in AGENCY_UID_LIST)
    fields.append(("query_type", "2"))
    return fields


def _page_rows(data: Any) -> list[dict[str, Any]] | None:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in _ROW_KEYS:
            candidate = data.get(key)
            if isinstance(candidate, list):
                return [item for item in candidate if isinstance(item, dict)]
        for value in data.values():
            found = _page_rows(value)
            if found is not None:
                return found
    return None


def _pagination_value(payload: Any, keys: tuple[str, ...]) -> int | None:
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if value not in (None, ""):
                try:
                    return int(value)
                except (TypeError, ValueError):
                    pass
        for value in payload.values():
            result = _pagination_value(value, keys)
            if result is not None:
                return result
    return None


def _cost_value(row: dict[str, Any]) -> Decimal:
    for key in _COST_KEYS:
        value = row.get(key)
        if value not in (None, ""):
            try:
                return Decimal(str(value).replace(",", ""))
            except (InvalidOperation, ValueError) as exc:
                raise TencentAgencyFinanceError(f"代理商消耗字段 {key} 不是有效金额。") from exc
    raise TencentAgencyFinanceError(
        f"代理商消耗接口行中没有识别到消耗字段（可用字段：{', '.join(map(str, row.keys()))}）。"
    )


def _agency_uid_from_context(context: Any) -> str:
    cookies = context.cookies(["https://e.qq.com"])
    for cookie in cookies:
        if cookie.get("name") == "agency_uid" and cookie.get("value"):
            return str(cookie["value"])
    raise TencentAgencyFinanceError(
        "当前腾讯代理商登录态未提供 agency_uid；请在代理商后台重新登录后重试。"
    )


def _check_response(payload: Any, http_status: int) -> dict[str, Any]:
    if http_status < 200 or http_status >= 300:
        raise TencentAgencyFinanceError(f"腾讯代理商消耗接口 HTTP {http_status}。")
    if not isinstance(payload, dict):
        raise TencentAgencyFinanceError("腾讯代理商消耗接口返回了非 JSON 对象。")
    code = payload.get("code", payload.get("ret"))
    message = str(payload.get("msg") or payload.get("message") or "")
    if str(code) == "110018" or "网络环境可能有安全风险" in message:
        raise TencentAgencyFinanceError(
            "腾讯代理商财务接口拒绝当前会话（110018）；请在浏览器重新登录腾讯广告/代理商后台后重试。"
        )
    if code not in (None, 0, "0", 200, "200"):
        raise TencentAgencyFinanceError(message or f"腾讯代理商消耗接口失败（code={code}）。")
    return payload


def _request_page(
    page: Any,
    g_tk: str,
    day: date,
    group_name: str,
    page_number: int,
    agency_uid: str,
) -> dict[str, Any]:
    wait_for_tencent_request()
    raw = page.evaluate(
        """async ({url, gTk, fields}) => {
            const body = new URLSearchParams();
            for (const [key, value] of fields) body.append(key, value);
            const response = await fetch(`${url}?g_tk=${encodeURIComponent(gTk)}`, {
                method: 'POST',
                credentials: 'include',
                headers: {
                    'accept': '*/*',
                    'content-type': 'application/x-www-form-urlencoded; charset=UTF-8',
                    'x-requested-with': 'XMLHttpRequest'
                },
                body: body.toString()
            });
            const text = await response.text();
            let payload;
            try { payload = JSON.parse(text); }
            catch (_) { payload = null; }
            return {status: response.status, payload};
        }""",
        {
            "url": AGENCY_COST_URL,
            "gTk": g_tk,
            "fields": _form_fields(day, group_name, page_number, agency_uid),
        },
    )
    return _check_response(raw.get("payload"), int(raw.get("status") or 0))


def _find_or_open_report_page(context: Any, day: date, group_name: str) -> tuple[Any, bool]:
    for page in reversed(context.pages):
        try:
            parsed = urlparse(page.url)
        except Exception:
            continue
        if parsed.hostname == "e.qq.com" and AGENCY_REPORT_PATH in parsed.path:
            return page, False

    page = context.new_page()
    try:
        page.goto(_referer(day, group_name), wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(1200)
    except Exception as exc:
        try:
            page.close()
        except Exception:
            pass
        raise TencentAgencyFinanceError(f"无法打开腾讯代理商财务页面：{exc}") from exc

    if urlparse(page.url).hostname in {"sso.e.qq.com", "e.qq.com"} and "login" in page.url.lower():
        page.close()
        raise TencentAgencyFinanceError(
            "腾讯代理商财务登录态未就绪；请在浏览器登录后重试。"
        )
    return page, True


def fetch_agency_daily_cost(day: date, *, account: str) -> Decimal:
    """Sum yesterday's advertiser costs from the selected Tencent agency group."""
    try:
        group_name = AGENCY_COST_GROUPS[account]
    except KeyError as exc:
        raise TencentAgencyFinanceError(f"未知腾讯代理商消耗账号：{account}") from exc

    def run(context: Any) -> Decimal:
        agency_uid = _agency_uid_from_context(context)
        state = resolve_tencent_api_state(context)
        page, owned_page = _find_or_open_report_page(context, day, group_name)
        try:
            if urlparse(page.url).hostname != "e.qq.com":
                raise TencentAgencyFinanceError(
                    "腾讯代理商财务页面未登录；请在浏览器完成登录后重试。"
                )
            total_cost = Decimal("0")
            read_rows = 0
            for page_number in range(1, MAX_PAGES + 1):
                payload = _request_page(
                    page,
                    state.g_tk,
                    day,
                    group_name,
                    page_number,
                    agency_uid,
                )
                data = payload.get("data")
                summary = data.get("summary") if isinstance(data, dict) else None
                if isinstance(summary, dict) and any(
                    summary.get(key) not in (None, "") for key in _COST_KEYS
                ):
                    return _cost_value(summary)
                rows = _page_rows(data)
                if rows is None:
                    raise TencentAgencyFinanceError(
                        f"腾讯代理商消耗接口响应未识别到数据列表（字段：{', '.join(map(str, data.keys())) if isinstance(data, dict) else type(data).__name__}）。"
                    )
                total_cost += sum((_cost_value(row) for row in rows), Decimal("0"))
                read_rows += len(rows)
                total_pages = _pagination_value(data, ("total_page", "total_pages", "totalPage", "page_count", "pageCount"))
                total_rows = _pagination_value(data, ("total", "total_count", "totalCount", "record_count"))
                if not rows:
                    if total_rows == 0:
                        return total_cost
                    raise TencentAgencyFinanceError(
                        "腾讯代理商消耗接口明细为空，且未返回 summary.cost；拒绝将未知结果当成 0。"
                    )
                if total_pages is not None and page_number >= total_pages:
                    return total_cost
                if total_rows is not None and read_rows >= total_rows:
                    return total_cost
                if total_pages is None and total_rows is None and len(rows) < PAGE_SIZE:
                    return total_cost
            raise TencentAgencyFinanceError("腾讯代理商消耗接口翻页超过安全上限。")
        finally:
            if owned_page:
                try:
                    page.close()
                except Exception:
                    pass

    return with_tencent_context(run)
