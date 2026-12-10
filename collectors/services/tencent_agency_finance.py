from __future__ import annotations

import json
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlparse

from .tencent_session import with_tencent_context
from .tencent_throttle import wait_for_tencent_request


AGENCY_COST_URL = "https://e.qq.com/agp/report/get_cost_rpt_list"
AGENCY_REPORT_PATH = "/ams/agency/report-finance/agency"
ADVERTISER_REPORT_PATH = "/ams/agency/report-finance/advertiser"
AGENCY_BM_ID = "65889080"
AGENCY_UID_LIST = ("68044314", "69092276", "77593774")
XINQUXIAN_AGENCY_UID = "68044314"
RONGFA_AGENCY_UID = "69092276"
AGENCY_COST_GROUPS = {
    "xinquxian": "管佳康",
}
PAGE_SIZE = 10
MAX_PAGES = 100
CAPTURE_TIMEOUT_SECONDS = 15
_ROW_KEYS = ("list", "rows", "records", "items", "report_list", "reportList", "cost_rpt_list", "costRptList")
_COST_KEYS = ("cost", "total_cost", "stat_cost", "cost_sum", "spend")


class TencentAgencyFinanceError(RuntimeError):
    pass


def _referer(day: date, account: str) -> str:
    day_filter = {"start_time": day.isoformat(), "end_time": day.isoformat()}
    if account == "rongfa":
        path = AGENCY_REPORT_PATH
        params = {"date": day_filter}
    else:
        path = ADVERTISER_REPORT_PATH
        params = {
            "date": day_filter,
            "industry_id_list": [],
            "group_name": AGENCY_COST_GROUPS[account],
        }
    return f"https://e.qq.com{path}?params={quote(json.dumps(params, ensure_ascii=False, separators=(',', ':')), safe='')}"


def _form_fields(day: date, account: str, page: int, agency_uid: str) -> list[tuple[str, str]]:
    fields = [
        ("bm_id", AGENCY_BM_ID),
        ("agency_uid", agency_uid),
        ("begin_date", day.isoformat()),
        ("end_date", day.isoformat()),
        ("page", str(page)),
        ("page_size", str(PAGE_SIZE)),
    ]
    if account == "rongfa":
        fields.extend(
            (
                ("group_by[]", "agency_uid"),
                ("agency_uid_list[]", RONGFA_AGENCY_UID),
            )
        )
    else:
        fields.extend(
            (
                ("group_name", AGENCY_COST_GROUPS[account]),
                ("group_by[]", "uid"),
            )
        )
        fields.extend(("agency_uid_list[]", item) for item in AGENCY_UID_LIST)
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


def _capture_e_qq_request(page: Any, referer: str) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def on_request(request: Any) -> None:
        if captured or "/agp/report/get_cost_rpt_list" not in request.url:
            return
        parsed = urlparse(request.url)
        g_tk = (parse_qs(parsed.query).get("g_tk") or [""])[0]
        if not g_tk:
            return
        captured["g_tk"] = g_tk
        captured["fields"] = parse_qs(request.post_data or "")

    page.on("request", on_request)
    try:
        page.goto(referer, wait_until="domcontentloaded", timeout=30_000)
        deadline = time.monotonic() + CAPTURE_TIMEOUT_SECONDS
        while time.monotonic() < deadline and not captured:
            page.wait_for_timeout(250)
    except Exception as exc:
        raise TencentAgencyFinanceError(f"无法打开腾讯代理商财务页面：{exc}") from exc
    finally:
        try:
            page.remove_listener("request", on_request)
        except Exception:
            pass

    host = (urlparse(page.url).hostname or "").lower()
    if host != "e.qq.com":
        raise TencentAgencyFinanceError(
            "腾讯代理商财务登录态未就绪；请在代理商页面完成登录后重试。"
        )
    if not captured:
        raise TencentAgencyFinanceError(
            "未能从 e.qq.com 代理商财务页面取得当前 g_tk；未使用 ad.qq.com 的跨站 g_tk，也未写入消耗。"
        )
    return captured


def _check_response(payload: Any, http_status: int) -> dict[str, Any]:
    if http_status < 200 or http_status >= 300:
        raise TencentAgencyFinanceError(f"腾讯代理商消耗接口 HTTP {http_status}。")
    if not isinstance(payload, dict):
        raise TencentAgencyFinanceError("腾讯代理商消耗接口返回了非 JSON 对象。")
    code = payload.get("code", payload.get("ret"))
    message = str(payload.get("msg") or payload.get("message") or "")
    if str(code) == "110018" or "网络环境可能有安全风险" in message:
        raise TencentAgencyFinanceError(
            "腾讯代理商汇总接口返回 110018（环境/风控拒绝）；这不是消耗为 0，未写入数据。请在 e.qq.com 代理商汇总页确认当前账号和安全验证后重试。"
        )
    if str(code) == "120009" or "ticket/token is expired" in message.lower():
        raise TencentAgencyFinanceError(
            "腾讯代理商财务登录票据已过期（120009）；请重新登录代理商后台后重试。"
        )
    if code not in (None, 0, "0", 200, "200"):
        raise TencentAgencyFinanceError(message or f"腾讯代理商消耗接口失败（code={code}）。")
    return payload


def _request_page(
    page: Any,
    g_tk: str,
    day: date,
    account: str,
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
            "fields": _form_fields(day, account, page_number, agency_uid),
        },
    )
    return _check_response(raw.get("payload"), int(raw.get("status") or 0))


def fetch_agency_daily_cost(day: date, *, account: str) -> Decimal:
    """Fetch daily cost from the e.qq.com agency finance report page."""
    if account not in {"xinquxian", "rongfa"}:
        raise TencentAgencyFinanceError(f"未知腾讯代理商消耗账号：{account}")

    def run(context: Any) -> Decimal:
        session_agency_uid = _agency_uid_from_context(context)
        if account == "rongfa" and session_agency_uid != RONGFA_AGENCY_UID:
            raise TencentAgencyFinanceError(
                f"荣发代理商账号校验失败：预期 agency_uid={RONGFA_AGENCY_UID}，"
                f"当前登录 agency_uid={session_agency_uid}；未查询或写入。"
            )
        # These customer groups belong to distinct agency accounts. The shared
        # browser cookie can remain on Rongfa while querying New Curve.
        agency_uid = (
            RONGFA_AGENCY_UID
            if account == "rongfa"
            else XINQUXIAN_AGENCY_UID
        )

        page = context.new_page()
        try:
            captured = _capture_e_qq_request(page, _referer(day, account))
            page_agency_uid = (captured.get("fields", {}).get("agency_uid") or [""])[0]
            if account == "rongfa" and page_agency_uid and page_agency_uid != RONGFA_AGENCY_UID:
                raise TencentAgencyFinanceError(
                    f"荣发页面请求账号不匹配：预期 agency_uid={RONGFA_AGENCY_UID}，"
                    f"页面请求 agency_uid={page_agency_uid}；未查询或写入。"
                )
            g_tk = captured["g_tk"]

            total_cost = Decimal("0")
            read_rows = 0
            for page_number in range(1, MAX_PAGES + 1):
                payload = _request_page(
                    page,
                    g_tk,
                    day,
                    account,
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
            try:
                page.close()
            except Exception:
                pass

    return with_tencent_context(run)
