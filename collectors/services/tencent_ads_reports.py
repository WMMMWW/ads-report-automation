from __future__ import annotations

import json
import re
import time as time_module
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from django.conf import settings

from collectors.sites.yixikeji import ensure_logged_in, read_auth_storage

from .tag_config import (
    CID_PRODUCT_TAGS,
    WUJI_BAIFENGWAN_TAG,
    ZHENSHUFU_DETAIL_TAGS,
    configured_report_tag_options,
    default_metric_options_for,
)
from .juhuomai_throttle import wait_for_juhuomai_request
from .tencent_throttle import wait_for_tencent_request
from .local_env import configured
from .tencent_session import TencentApiState, resolve_tencent_api_state, with_tencent_context
from .yipintemian_reports import YipintemianError, fetch_report as fetch_yipintemian_report
from .cid_reports import CidError, fetch_cid_metrics

API_URL = "https://ad.qq.com/tap/v1/account_daily_report/account_list"
WALLET_INVOICE_URL = "https://ad.qq.com/sso_cgi/finance-api/v1/finance/bm-wallet-invoice"
DAILY_BALANCE_REPORT_URL = "https://ad.qq.com/tap/v1/finance/get_daily_balance_report"
JDS_REPORT_URL = "https://ad.qq.com/api/v3.0/integrated_list_multiaccount/get"
# The account-list endpoint uses REPORT_TIME for the UI's "转化回传" caliber.
TENCENT_ACCOUNT_LIST_CONVERSION_TIME_LINE = "REPORT_TIME"
# The JDS Ad Insights endpoint uses the public API's reporting-time enum.
TENCENT_AD_INSIGHTS_REPORTING_TIME_LINE = "REPORTING_TIME"
STORE_URL = "https://ad.yixikeji.cn/#/store"
PRODUCT_REPORT_URL = "https://ad.yixikeji.cn/#/shop/shopDataCenter/product_report"

DEFAULT_TAGS = ["瑞隆安", "百年尚氏", "荣发", *CID_PRODUCT_TAGS]
TAG_SEARCH_ALIASES = {
    "百年尚氏": "百年",
    WUJI_BAIFENGWAN_TAG: "乌鸡",
    # The Tencent marketing account is labelled 京万红, while the report
    # and Feishu product name is 调经膏.
    "调经膏": "京万红",
    "葡萄糖酸钙": "葡萄糖",
}
SPECIAL_TAG = "珍疏服-聚好麦2贴-"
SPECIAL_VALIDATION_TAG = "珍疏服"
SPECIAL_ADDITIONAL_TAG_PREFIX = "珍疏服-聚好麦-"
SPECIAL_SUFFIXES = ["肩周", "腰椎", "颈椎", "关节", "清水"]
SPECIAL_REPORT_SUFFIXES = ["肩周", "腰椎", "颈椎", "关节"]
RECHARGE_TAGS = {"沙棘", "荣发", "百年尚氏"}
RONGFA_RECHARGE_SHARED_WALLET_NAME = "藏德康-第七-养血荣发"
ADDITIONAL_RECHARGE_IDENTITY_UIDS = {
    # 荣发另有资金账户 uid；仍会用返回项名称包含“荣发”校验后再计入。
    "荣发": [86815682],
}
SANDTHORN_TAG = "沙棘"
CAO_QINGHUA_TAG = "曹清华"
DEFAULT_CAO_QINGHUA_JDS_ACCOUNT_IDS = [85629878, 85629879, 85629874, 85629875]
METRIC_FIELDS = [
    "cost", "conversions_count", "order_amount", "view_count",
    "valid_click_count", "wallet_balance", "order_roi", "order_pv",
    "comment", "balance", "cm_id", "business_unit_id", "agency_id",
]
GRANT_COST_TAGS = set(CID_PRODUCT_TAGS)
DAILY_BALANCE_FIELDS = [
    "account_id", "date", "agency_id", "account_name", "fund_type_name",
    "account_type_name", "deposit", "paid", "trans_in", "trans_out",
    "credit_modify", "balance", "share_out_pay", "acct_out_pay", "acct_out_pay_share",
]

class TencentAdsError(RuntimeError):
    pass

def decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0").replace(",", "").replace("%", ""))
    except (InvalidOperation, ValueError):
        return Decimal("0")

def decimal_amount(value: str) -> Decimal:
    cleaned = re.sub(r"[^0-9.-]", "", value.replace(",", ""))
    return Decimal(cleaned or "0")

def milliseconds_for_day(day: date) -> tuple[int, int]:
    zone = ZoneInfo("Asia/Shanghai")
    start = datetime.combine(day, time.min, tzinfo=zone)
    end = datetime.combine(day, time.max, tzinfo=zone)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)

def _cookie_header(context: Any, urls: list[str]) -> str:
    merged: dict[str, str] = {}
    configured_cookie = configured("TENCENT_ADS_COOKIE")
    for part in configured_cookie.split(";"):
        if "=" not in part:
            continue
        name, value = part.strip().split("=", 1)
        if name and value:
            merged[name] = value

    cookies = context.cookies(urls)
    for cookie in cookies:
        if cookie.get("name") and cookie.get("value") is not None:
            merged[cookie["name"]] = cookie["value"]

    return "; ".join(f"{name}={value}" for name, value in merged.items())

def _tencent_headers(context: Any, state: TencentApiState, referer: str = "https://ad.qq.com/cm/account") -> dict:
    return {
        "accept": "application/json, text/plain, */*",
        "content-type": "application/json; charset=UTF-8",
        "origin": "https://ad.qq.com",
        "referer": referer,
        "x-platform-type": "1",
        "x-trace-id": state.trace_id,
        "cookie": _cookie_header(
            context,
            ["https://ad.qq.com", "https://e.qq.com", "https://sso.e.qq.com"],
        ),
    }

def _tencent_params(state: TencentApiState) -> dict[str, str]:
    return {
        "g_tk": state.g_tk,
        "trace_id": state.trace_id,
        "g_trans_id": state.trans_id,
        "unicode": "1",
        "request_source": "1",
        "is_user_dimension": "1",
    }

def _fetch_json(
    context: Any,
    *,
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: int = 30_000,
) -> dict:
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False)

    is_juhuomai = "api.zwxx2022.com" in url
    is_tencent_ads = "ad.qq.com" in url
    max_attempts = 3 if (is_juhuomai or is_tencent_ads) else 1
    for attempt in range(max_attempts):
        if is_juhuomai:
            wait_for_juhuomai_request()
        elif is_tencent_ads:
            wait_for_tencent_request()
        response = context.request.fetch(
            url,
            method=method,
            headers=headers,
            params=params,
            data=data,
            timeout=timeout,
        )
        body_text = response.text()
        try:
            body = json.loads(body_text)
        except json.JSONDecodeError as exc:
            if (is_juhuomai or is_tencent_ads) and response.status in (429, 503) and attempt + 1 < max_attempts:
                time_module.sleep(15 * (attempt + 1))
                continue
            raise TencentAdsError(f"接口返回非 JSON，HTTP {response.status}。") from exc

        rate_limited = (
            _juhuomai_rate_limited(body, response.status)
            if is_juhuomai
            else _tencent_rate_limited(body, response.status)
            if is_tencent_ads
            else False
        )
        if rate_limited and attempt + 1 < max_attempts:
            time_module.sleep(15 * (attempt + 1))
            continue
        if not response.ok:
            raise TencentAdsError(f"接口返回 HTTP {response.status}。")
        return body

    raise TencentAdsError("聚好麦接口连续触发限流，请稍后再试。")

def _juhuomai_rate_limited(body: dict, status: int) -> bool:
    if status == 429:
        return True
    text = json.dumps(body, ensure_ascii=False).lower()
    return any(keyword in text for keyword in ("限流", "频率", "rate limit", "too many requests"))

def _tencent_rate_limited(body: dict, status: int) -> bool:
    if status in (429, 503):
        return True
    text = json.dumps(body, ensure_ascii=False).lower()
    return any(keyword in text for keyword in ("限流", "频率", "rate limit", "too many requests"))

def _raise_tencent_api_error(body: dict, default_message: str) -> None:
    """Turn expired Tencent login tickets into an actionable UI error."""
    code = str(body.get("code") or body.get("ret") or "")
    message = str(body.get("message") or body.get("msg") or "")
    if code == "120009" or "ticket/token is expired" in message.lower():
        raise TencentAdsError(
            "腾讯广告登录态已过期（120009），请先点击“重新登录腾讯广告”，完成登录后再查询。"
        )
    raise TencentAdsError(message or default_message)

def account_rows(
    context: Any,
    state: TencentApiState,
    tag: str,
    selected_day: date,
    *,
    filter_empty_data: int = 1,
) -> list[dict]:
    start_ms, end_ms = milliseconds_for_day(selected_day)
    search_tag = TAG_SEARCH_ALIASES.get(tag, tag)
    rows = []
    page = 1

    while True:
        payload = {
            "account_source": "GDT_PLATFROM",
            "filter_empty_data": filter_empty_data,
            "data_version": "VERSION_ALL",
            "comments": [search_tag],
            "page": page,
            "page_size": 200,
            "start_date_millons": start_ms,
            "end_date_millons": end_ms,
            "time_line": TENCENT_ACCOUNT_LIST_CONVERSION_TIME_LINE,
            "new_source": 1,
            "sort_seq": "desc",
            "sort_field": "view_count",
            "dynamic_field_list": METRIC_FIELDS,
            "columnConfigId": 0,
            "user_id": state.user_id,
        }
        body = _fetch_json(
            context,
            url=API_URL,
            method="POST",
            params=_tencent_params(state),
            headers=_tencent_headers(context, state),
            payload=payload,
        )

        if body.get("code") != 0:
            _raise_tencent_api_error(body, "腾讯广告接口调用失败")

        data = body.get("data", {})
        rows.extend(data.get("list", []))
        page_info = data.get("page_info", {})
        if page >= int(page_info.get("total_page") or 0):
            return rows
        page += 1

def _grant_day_is_available(selected_day: date, today: date | None = None) -> bool:
    """Compensation-account spend is queryable only after the report day closes."""
    actual_today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    as_of = min(today, actual_today) if today is not None else actual_today
    return selected_day < as_of

def grant_cost_for_business_units(
    context: Any,
    state: TencentApiState,
    business_unit_ids: list[int | str],
    selected_day: date,
    cache: dict[tuple[str, str], Decimal] | None = None,
    *,
    today: date | None = None,
) -> Decimal | None:
    """Sum spend from compensation virtual-gold accounts for an available day."""
    if not _grant_day_is_available(selected_day, today):
        return None
    cache = cache if cache is not None else {}
    total = Decimal("0")
    unique_ids = list(dict.fromkeys(str(value).strip() for value in business_unit_ids if str(value).strip()))
    if not unique_ids:
        raise TencentAdsError(f"{selected_day.isoformat()} 未找到腾讯业务单元 ID，无法查询赠款消耗。")

    params = _tencent_params(state)
    params["business_type"] = "6"
    for business_id in unique_ids:
        cache_key = (selected_day.isoformat(), business_id)
        if cache_key in cache:
            total += cache[cache_key]
            continue

        unit_total = Decimal("0")
        page = 1
        while True:
            payload = {
                "fund_type_id_list": [],
                "advertiser_type": 2,
                "is_filter_unuse_account": 1,
                "page": page,
                "page_size": 20,
                "start_day": selected_day.isoformat(),
                "end_day": selected_day.isoformat(),
                "require_field_list": DAILY_BALANCE_FIELDS,
                "user_id": state.user_id,
                "business_id": int(business_id),
            }
            body = _fetch_json(
                context,
                url=DAILY_BALANCE_REPORT_URL,
                method="POST",
                params=params,
                headers=_tencent_headers(
                    context,
                    state,
                    referer="https://ad.qq.com/cm/funds/daily-report",
                ),
                payload=payload,
            )
            if str(body.get("code", "")) != "0":
                try:
                    _raise_tencent_api_error(body, "腾讯资金日报接口调用失败")
                except TencentAdsError as exc:
                    raise TencentAdsError(
                        f"查询 {selected_day.isoformat()} 业务单元 {business_id} 赠款消耗失败：{exc}"
                    ) from exc

            data = body.get("data") or {}
            records = data.get("list") or []
            for record in records:
                if str(record.get("account_type_name") or "").strip() != "补偿虚拟金账户":
                    continue
                # Sum the filtered account-level spend. out_sum is an unfiltered
                # aggregate and must not be used when the endpoint returns both.
                unit_total += decimal(record.get("acct_out_pay"))

            page_info = data.get("page_info") or {}
            total_pages = int(page_info.get("total_page") or 1)
            if page >= total_pages:
                break
            page += 1

        cache[cache_key] = unit_total
        total += unit_total
    return total

def grant_cost_for_tag(
    context: Any,
    state: TencentApiState,
    tag: str,
    rows: list[dict],
    selected_day: date,
    cache: dict[tuple[str, str], Decimal] | None = None,
    *,
    today: date | None = None,
) -> Decimal | None:
    if not _grant_day_is_available(selected_day, today):
        return None
    business_unit_ids = [
        row.get("business_unit_id")
        for row in rows
        if row.get("business_unit_id") not in (None, "")
    ]
    if not business_unit_ids:
        fallback_rows = account_rows(
            context,
            state,
            tag,
            selected_day,
            filter_empty_data=0,
        )
        business_unit_ids = [
            row.get("business_unit_id")
            for row in fallback_rows
            if row.get("business_unit_id") not in (None, "")
        ]
    return grant_cost_for_business_units(
        context,
        state,
        business_unit_ids,
        selected_day,
        cache,
        today=today,
    )

def wallet_income(context: Any, state: TencentApiState, wallet_id: int, selected_day: date) -> Decimal:
    return recharge_identity_income(context, state, wallet_id, selected_day)

def recharge_identity_income(
    context: Any,
    state: TencentApiState,
    identity_uid: int,
    selected_day: date,
    name_keyword: str | None = None,
) -> Decimal:
    params = _tencent_params(state)
    params["business_type"] = "5"
    date_string = selected_day.strftime("%Y%m%d")
    page = 1
    amount = Decimal("0")

    while True:
        payload = {
            "user_id": state.user_id,
            "invoice": {
                "page": page,
                "page_size": 100,
                "from_date": date_string,
                "end_date": date_string,
                "app_id_filter": [],
                "merge_fund_type_filter": [1001],
                "finance_record_types": [1],
                "identity": {"uid": identity_uid},
                "use_merge_fund_type": True,
                "finance_operation_types": [3],
            },
        }
        headers = _tencent_headers(
            context,
            state,
            referer="https://ad.qq.com/cm/finance/shared-wallet",
        )
        body = _fetch_json(
            context,
            url=WALLET_INVOICE_URL,
            method="POST",
            params=params,
            headers=headers,
            payload=payload,
        )

        if body.get("code") != 0:
            _raise_tencent_api_error(body, "钱包流水接口调用失败")

        invoices = body.get("data", {}).get("invoice_records", {}).get("account_invoices", {})
        for item in invoices.get("account_invoice_items", []):
            if item.get("finance_inout_type") != "收入":
                continue
            if not str(item.get("trans_time") or "").startswith(selected_day.isoformat()):
                continue
            if name_keyword and not recharge_item_matches_keyword(item, name_keyword):
                continue
            amount += decimal(item.get("amount"))
        if page * 100 >= int(invoices.get("total_count") or 0):
            return amount
        page += 1

def recharge_item_matches_keyword(item: dict, keyword: str) -> bool:
    fields = (
        "advertiser_name",
        "wallet_name",
        "account_name",
        "finance_biz_type",
        "source_type",
        "agency_remark",
        "additional_info",
    )
    return any(keyword in str(item.get(field) or "") for field in fields)

def wallets_for_rows(rows: list[dict]) -> dict[int, Decimal]:
    wallets = {}
    for row in rows:
        wallet_id = row.get("wallet_id")
        if wallet_id is not None:
            wallets[int(wallet_id)] = decimal(row.get("wallet_balance"))
    return wallets

def recharge_wallets_for_tag(rows: list[dict], tag: str) -> dict[int, Decimal]:
    wallets = {}
    wallet_keyword = RONGFA_RECHARGE_SHARED_WALLET_NAME if tag == "荣发" else tag
    for row in rows:
        wallet_id = row.get("wallet_id")
        if wallet_id is None:
            continue
        text = " ".join(
            str(row.get(key) or "")
            for key in (
                "wallet_name",
                "belong_wallet_name",
                "shared_wallet_name",
                "wallet_account_name",
                "account_name",
                "corporation_name",
                "business_unit_name",
                "comment",
            )
        )
        if wallet_keyword in text:
            wallets[int(wallet_id)] = decimal(row.get("wallet_balance"))
    return wallets

def shared_wallet_key(row: dict) -> str | None:
    for key in (
        "wallet_id",
        "belong_wallet_id",
        "shared_wallet_id",
        "wallet_name",
        "belong_wallet_name",
        "shared_wallet_name",
        "wallet_account_name",
    ):
        value = row.get(key)
        if value not in (None, "", "-"):
            return str(value)
    return None

def shared_wallet_balances_for_rows(rows: list[dict]) -> dict[str, Decimal]:
    wallets = {}
    for row in rows:
        key = shared_wallet_key(row)
        if key is not None:
            wallets[key] = decimal(row.get("wallet_balance"))
    return wallets

def jds_account_ids() -> list[int]:
    configured_ids = configured("CAO_QINGHUA_JDS_ACCOUNT_IDS", settings.CAO_QINGHUA_JDS_ACCOUNT_IDS)
    if not configured_ids:
        return DEFAULT_CAO_QINGHUA_JDS_ACCOUNT_IDS
    try:
        return [int(value.strip()) for value in configured_ids.split(",") if value.strip()]
    except ValueError as exc:
        raise TencentAdsError("CAO_QINGHUA_JDS_ACCOUNT_IDS 必须是逗号分隔的账户 ID。") from exc

def jds_report(context: Any, state: TencentApiState, selected_day: date) -> dict:
    account_ids = jds_account_ids()
    if not account_ids:
        return summarize([])

    current_timestamp = str(int(datetime.now(ZoneInfo("Asia/Shanghai")).timestamp()))
    params = {"nonce": current_timestamp, "timestamp": current_timestamp}
    headers = _tencent_headers(
        context,
        state,
        referer="https://ad.qq.com/worktable/65889080/agency-admanage-adv3?tab=adgroup",
    )
    headers.update({
        "g-tk": state.g_tk,
        "enable-downgrade": "true",
        "x-requested-with": "XMLHttpRequest",
        "x-tsa-client-authentication": "true",
        "x-trans-id": state.trans_id,
    })

    date_string = selected_day.isoformat()
    payload = {
        "account_id_list": account_ids,
        "page": 1,
        "page_size": 1,
        "date_range": {"start_date": date_string, "end_date": date_string},
        "time_line": TENCENT_AD_INSIGHTS_REPORTING_TIME_LINE,
        "is_total": True,
        "fields": [
            "report.cost", "report.conversions_count", "report.order_amount",
            "report.order_pv", "report.view_count", "account_id", "adgroup.adgroup_id",
        ],
        "level": "ADGROUP",
        "group_by": ["adgroup_id"],
        "filtering": [{
            "field": "adgroup.operation_status",
            "operator": "EQUALS",
            "values": ["CALCULATE_STATUS_EXCLUDE_DEL"],
        }],
    }
    body = _fetch_json(
        context,
        url=JDS_REPORT_URL,
        method="POST",
        params=params,
        headers=headers,
        payload=payload,
    )
    if body.get("code") != 0:
        _raise_tencent_api_error(body, "曹清华腾讯 JDS 接口调用失败")

    report = ((body.get("data", {}).get("list") or [{}])[0]).get("report") or {}
    result = {
        "account_count": len(account_ids),
        "cost": decimal(report.get("cost")),
        "conversions": decimal(report.get("conversions_count")),
        "gmv": decimal(report.get("order_amount")),
        "order_pv": decimal(report.get("order_pv")),
        "view_count": decimal(report.get("view_count")),
        "valid_click_count": Decimal("0"),
    }
    result["orders"] = result["order_pv"]
    result["order_source"] = "下单次数" if result["order_pv"] != result["conversions"] else "下单次数/目标转化量一致"
    return result

def _find_or_open_yixi_page(context: Any) -> Any:
    for page in reversed(context.pages):
        try:
            if "/shop/shopDataCenter/" in (page.url or ""):
                return page
        except Exception:
            continue

    for page in reversed(context.pages):
        try:
            if "yixikeji.cn" in (page.url or ""):
                return page
        except Exception:
            continue

    page = context.new_page()
    try:
        page.goto(STORE_URL, wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(1000)
    except Exception:
        pass
    return page

def capture_yixi_api_headers(
    context: Any,
    account_key: str = "yixikeji",
) -> dict[str, str]:
    page = ensure_logged_in(
        context,
        _find_or_open_yixi_page(context),
        account_key=account_key,
    )
    captured: dict[str, str] = {}

    def on_request(request: Any) -> None:
        if captured or "api.zwxx2022.com" not in request.url:
            return
        authorization = request.headers.get("authorization", "")
        code = request.headers.get("code", "")
        if not authorization or not code:
            return
        captured.update({
            "accept": request.headers.get("accept", "application/json, text/plain, */*"),
            "authorization": authorization,
            "code": code,
            "referer": request.headers.get("referer", "https://ad.yixikeji.cn/"),
            "user-agent": request.headers.get("user-agent", ""),
            "user-version": request.headers.get("user-version", "1.2.9"),
            "origin": "https://ad.yixikeji.cn",
        })

    page.on("request", on_request)
    try:
        # 切换账号后前端可能短暂落到 #/404，重试店铺首页后再进入报表页。
        for url in (
            "https://ad.yixikeji.cn/#/shop/shopDataCenter/index",
            PRODUCT_REPORT_URL,
        ):
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=20_000)
                page.wait_for_timeout(1_000)
            except Exception:
                continue
            if "/404" not in (page.url or ""):
                break

        deadline = datetime.now(ZoneInfo("Asia/Shanghai")).timestamp() + 12
        while datetime.now(ZoneInfo("Asia/Shanghai")).timestamp() < deadline and not captured:
            page.wait_for_timeout(300)
    finally:
        try:
            page.remove_listener("request", on_request)
        except Exception:
            pass

    if not captured:
        # 页面已登录但没有触发新的 XHR 时，直接使用当前账号的短期页面会话。
        # 这仍然来自本次 ensure_logged_in，不回退旧账号配置。
        values = read_auth_storage(page)
        token = values.get("token", "")
        code = values.get("code", "")
        if token and code:
            captured = {
                "accept": "application/json, text/plain, */*",
                "authorization": token if token.lower().startswith("bearer ") else f"Bearer {token}",
                "code": code,
                "referer": page.url or "https://ad.yixikeji.cn/",
                "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/150.0.0.0 Safari/537.36",
                "user-version": "1.2.9",
                "origin": "https://ad.yixikeji.cn",
                "cookie": _cookie_header(context, ["https://ad.yixikeji.cn", "https://api.zwxx2022.com"]),
            }
        else:
            raise TencentAdsError("未捕获到聚好麦接口授权头，且当前账号会话无效。")

    return captured

def summarize(rows: list[dict]) -> dict:
    result = {
        "account_count": len(rows),
        "cost": Decimal("0"),
        "conversions": Decimal("0"),
        "gmv": Decimal("0"),
        "order_pv": Decimal("0"),
        "view_count": Decimal("0"),
        "valid_click_count": Decimal("0"),
    }
    for row in rows:
        report = row.get("daily_report") or {}
        result["cost"] += decimal(report.get("cost"))
        result["conversions"] += decimal(report.get("conversions_count"))
        result["gmv"] += decimal(report.get("order_amount"))
        result["order_pv"] += decimal(report.get("order_pv"))
        result["view_count"] += decimal(report.get("view_count"))
        result["valid_click_count"] += decimal(report.get("valid_click_count"))
    result["orders"] = result["order_pv"]
    result["order_source"] = "下单次数" if result["order_pv"] != result["conversions"] else "下单次数/目标转化量一致"
    return result

def merge_metric(target: dict, source: dict) -> None:
    for key in ("account_count", "cost", "conversions", "gmv", "order_pv", "orders", "view_count", "valid_click_count"):
        target[key] += source[key]
    target["order_source"] = "下单次数"

def combined_metrics(items: list[dict]) -> dict:
    total = {
        "account_count": 0,
        "cost": Decimal("0"),
        "conversions": Decimal("0"),
        "gmv": Decimal("0"),
        "order_pv": Decimal("0"),
        "orders": Decimal("0"),
        "view_count": Decimal("0"),
        "valid_click_count": Decimal("0"),
    }
    for item in items:
        for key in total:
            total[key] += item[key]
    total["order_source"] = "下单次数" if total["order_pv"] != total["conversions"] else "下单次数/目标转化量一致"
    return total

def validation_for_special(base: dict, variants: dict, selected_day: date, today: date) -> dict:
    variant_total = combined_metrics(list(variants.values()))
    keys = ("cost", "gmv", "order_pv")
    differences = {key: variant_total[key] - base[key] for key in keys}
    if selected_day < today:
        passed = all(difference == 0 for difference in differences.values())
        rule = "昨日及历史日期要求完全一致"
    else:
        def close_enough(key, difference):
            baseline = abs(base[key])
            tolerance = Decimal("1") if key in ("account_count", "conversions", "order_pv") else Decimal("1.00")
            tolerance = max(tolerance, baseline * Decimal("0.03"))
            return abs(difference) <= tolerance

        passed = all(close_enough(key, difference) for key, difference in differences.items())
        rule = "今日允许 3% 或 1 个单位以内的实时波动"
    return {
        "passed": passed,
        "rule": rule,
        "base": base,
        "variants": variant_total,
        "differences": differences,
        "blocking": selected_day < today,
        "level": "error" if selected_day < today and not passed else ("ok" if passed else "warn"),
    }

def metric_options_for_tag(
    tag: str,
    metric_options: dict[str, dict[str, bool]],
) -> dict[str, bool]:
    if tag.startswith(SPECIAL_TAG) or tag.startswith(SPECIAL_ADDITIONAL_TAG_PREFIX):
        return dict(metric_options.get(SPECIAL_TAG, default_metric_options_for(SPECIAL_TAG)))
    if tag == "曹清华-腾讯-JDS":
        return dict(metric_options.get(CAO_QINGHUA_TAG, default_metric_options_for(CAO_QINGHUA_TAG)))
    return dict(metric_options.get(tag, default_metric_options_for(tag)))

def _special_tags_included(tags: list[str]) -> bool:
    return any(
        tag == SPECIAL_TAG
        or tag.startswith(SPECIAL_TAG)
        or tag.startswith(SPECIAL_ADDITIONAL_TAG_PREFIX)
        for tag in tags
    )

def _is_special_input_tag(tag: str) -> bool:
    return (
        tag == SPECIAL_TAG
        or tag.startswith(SPECIAL_TAG)
        or tag.startswith(SPECIAL_ADDITIONAL_TAG_PREFIX)
    )

def _special_variant_metrics(
    context: Any,
    state: TencentApiState,
    selected_day: date,
) -> dict[str, dict]:
    variants: dict[str, dict] = {}
    for suffix in SPECIAL_SUFFIXES:
        old_tag = f"{SPECIAL_TAG}{suffix}"
        new_tag = f"{SPECIAL_ADDITIONAL_TAG_PREFIX}{suffix}"
        old_metrics = summarize(account_rows(context, state, old_tag, selected_day))
        new_metrics = summarize(account_rows(context, state, new_tag, selected_day))
        merge_metric(old_metrics, new_metrics)
        variants[suffix] = old_metrics
    return variants

def _append_special_reports(
    context: Any,
    state: TencentApiState,
    selected_day: date,
    today: date,
    metric_options: dict[str, dict[str, bool]],
    reports: list[dict],
    validations: list[dict],
) -> None:
    base_metrics = summarize(account_rows(context, state, SPECIAL_VALIDATION_TAG, selected_day))
    special_metrics = metric_options_for_tag(SPECIAL_TAG, metric_options)
    variants = _special_variant_metrics(context, state, selected_day)
    validations.append(validation_for_special(base_metrics, variants, selected_day, today))

    recipient = "腰椎" if variants["腰椎"]["cost"] >= variants["关节"]["cost"] else "关节"
    merge_metric(variants[recipient], variants["清水"])
    for suffix in SPECIAL_REPORT_SUFFIXES:
        note = "（含清水）" if suffix == recipient else ""
        reports.append({
            "name": f"{SPECIAL_TAG}{suffix}{note}",
            "metrics": special_metrics,
            **variants[suffix],
            "recharge": None,
            "wallet_balance": None,
            "wallet_note": "",
            "refund_gmv": None,
            "refund_note": "",
        })

def report_for_tags(
    context: Any,
    state: TencentApiState,
    tags: list[str],
    selected_day: date,
    today: date,
    metric_options: dict[str, dict[str, bool]],
    skip_juhuomai_tags: set[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    reports = []
    validations = []
    special_pending = _special_tags_included(tags)
    special_appended = False
    grant_cost_cache: dict[tuple[str, str], Decimal] = {}

    for tag in tags:
        if _is_special_input_tag(tag):
            if special_pending and not special_appended:
                _append_special_reports(
                    context,
                    state,
                    selected_day,
                    today,
                    metric_options,
                    reports,
                    validations,
                )
                special_appended = True
            continue

        metrics = metric_options_for_tag(tag, metric_options)
        rows = account_rows(context, state, tag, selected_day)
        item = {
            "name": tag,
            "metrics": metrics,
            **summarize(rows),
            "recharge": None,
            "wallet_balance": None,
            "wallet_note": "",
            "refund_gmv": None,
            "refund_count": None,
            "refund_note": "",
        }
        if tag in GRANT_COST_TAGS:
            if _grant_day_is_available(selected_day, today):
                item["grant_cost"] = grant_cost_for_tag(
                    context,
                    state,
                    tag,
                    rows,
                    selected_day,
                    grant_cost_cache,
                    today=today,
                )
            else:
                # Tencent's compensation-account spend is only available T+1.
                # Keep today's value unset so Feishu sync preserves its cell.
                item["grant_cost"] = None
        if tag in CID_PRODUCT_TAGS:
            try:
                cid_metrics = fetch_cid_metrics(context, selected_day, tag)
                item.update({
                    # The Feishu daily sheet has one order column. Keep the
                    # CID totals explicit so it cannot be confused with the
                    # separate paid-order count returned by the API.
                    "total_order_count": cid_metrics.total_order_count,
                    "orders": cid_metrics.total_order_count,
                    "order_pv": cid_metrics.total_order_count,
                    "paid_order_count": cid_metrics.payment_order_count,
                    "payment_orders": cid_metrics.payment_order_count,
                    "payment_gmv": cid_metrics.payment_gmv,
                    "gmv": cid_metrics.payment_gmv,
                    "refund_count": cid_metrics.refund_order_count,
                    "refund_gmv": cid_metrics.refund_amount,
                    "order_source": cid_metrics.source,
                    "cid_project": tag,
                })
            except CidError as exc:
                item["order_source"] = f"CID 接口失败：{exc}"
                item["refund_note"] = f"CID 接口失败：{exc}"
        wallets = wallets_for_rows(rows)
        shared_wallets = shared_wallet_balances_for_rows(rows)
        if metrics.get("recharge") and tag in RECHARGE_TAGS:
            if tag in ADDITIONAL_RECHARGE_IDENTITY_UIDS:
                recharge_wallets = recharge_wallets_for_tag(rows, tag)
                recharge_name_keyword = RONGFA_RECHARGE_SHARED_WALLET_NAME if tag == "荣发" else tag
                recharge = sum(
                    (recharge_identity_income(context, state, wallet_id, selected_day) for wallet_id in recharge_wallets),
                    Decimal("0"),
                )
                recharge += sum(
                    (
                        recharge_identity_income(
                            context,
                            state,
                            identity_uid,
                            selected_day,
                            name_keyword=recharge_name_keyword,
                        )
                        for identity_uid in ADDITIONAL_RECHARGE_IDENTITY_UIDS[tag]
                        if identity_uid not in recharge_wallets
                    ),
                    Decimal("0"),
                )
                item["recharge"] = recharge
            else:
                item["recharge"] = sum(
                    (wallet_income(context, state, wallet_id, selected_day) for wallet_id in wallets),
                    Decimal("0"),
                )
        if metrics.get("wallet_balance") and tag == "荣发" and selected_day == today:
            wallet_rows = account_rows(context, state, tag, selected_day, filter_empty_data=0)
            shared_wallets = shared_wallet_balances_for_rows(wallet_rows)
            item["wallet_balance"] = sum(shared_wallets.values(), Decimal("0"))
            item["wallet_note"] = f"按所属共享钱包去重 {len(shared_wallets)} 个"
        if metrics.get("refund_gmv") and tag == "荣发":
            if tag in (skip_juhuomai_tags or set()):
                item["refund_gmv"] = Decimal("0")
                item["refund_note"] = "本次跳过京准通订单补充，按 0 处理"
        if tag == WUJI_BAIFENGWAN_TAG:
            try:
                yipin_metrics = fetch_yipintemian_report(context, selected_day)
                item["orders"] = yipin_metrics.total_order_num
                item["order_pv"] = yipin_metrics.total_order_num
                item["gmv"] = yipin_metrics.total_order_cash
                item["refund_count"] = yipin_metrics.refund_order_num
                item["refund_gmv"] = yipin_metrics.refund_cash
                item["order_source"] = "一品特免支付订单数"
                item["refund_note"] = "一品特免 payTime 退款"
            except YipintemianError as exc:
                item["order_source"] = f"一品特免接口失败：{exc}"
                item["refund_note"] = f"一品特免接口失败：{exc}"
        reports.append(item)
        if tag == CAO_QINGHUA_TAG:
            reports.append({
                "name": "曹清华-腾讯-JDS",
                "metrics": metric_options_for_tag("曹清华-腾讯-JDS", metric_options),
                **jds_report(context, state, selected_day),
                "recharge": None,
                "wallet_balance": None,
                "wallet_note": "",
                "refund_gmv": None,
                "refund_note": "",
            })
    return reports, validations

def parse_tags(tags_text: str | None) -> list[str]:
    text = tags_text or "\n".join(DEFAULT_TAGS)
    return [item.strip() for item in text.replace(",", "\n").splitlines() if item.strip()]

def build_daily_report(
    tags: list[str],
    include_yesterday: bool = True,
    metric_options: dict[str, dict[str, bool]] | None = None,
    skip_juhuomai_tags: set[str] | None = None,
) -> dict[str, Any]:
    def run(context: Any) -> dict[str, Any]:
        state = resolve_tencent_api_state(context)
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        days = [today, today - timedelta(days=1)] if include_yesterday else [today]
        options = metric_options or configured_report_tag_options()
        daily_results = []
        for selected_day in days:
            reports, validations = report_for_tags(
                context,
                state,
                tags,
                selected_day,
                today,
                options,
                skip_juhuomai_tags=skip_juhuomai_tags,
            )
            daily_results.append({
                "date": selected_day.isoformat(),
                "reports": reports,
                "validations": validations,
            })
        return {
            "api_state": {
                "user_id": state.user_id,
                "source": state.source,
                "has_g_tk": bool(state.g_tk),
            },
            "tags": tags,
            "daily_results": daily_results,
        }

    return with_tencent_context(run)

def build_daily_report_by_accounts(
    account_groups: list[tuple[str, list[str]]],
    include_yesterday: bool = True,
    metric_options: dict[str, dict[str, bool]] | None = None,
    skip_juhuomai_tags: set[str] | None = None,
) -> dict[str, Any]:
    """Query each tag group with its own account, then merge by date."""

    def run(context: Any) -> dict[str, Any]:
        state = resolve_tencent_api_state(context)
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        days = [today, today - timedelta(days=1)] if include_yesterday else [today]
        options = metric_options or configured_report_tag_options()
        merged = {
            selected_day.isoformat(): {
                "date": selected_day.isoformat(),
                "reports": [],
                "validations": [],
            }
            for selected_day in days
        }
        merged_tags: list[str] = []

        for account_key, tags in account_groups:
            if not tags:
                continue
            merged_tags.extend(tags)
            for selected_day in days:
                reports, validations = report_for_tags(
                    context,
                    state,
                    tags,
                    selected_day,
                    today,
                    options,
                    skip_juhuomai_tags=skip_juhuomai_tags,
                )
                day_result = merged[selected_day.isoformat()]
                day_result["reports"].extend(reports)
                day_result["validations"].extend(validations)

        return {
            "api_state": {
                "user_id": state.user_id,
                "source": state.source,
                "has_g_tk": bool(state.g_tk),
            },
            "tags": merged_tags,
            "account_groups": [
                {"account_key": account_key, "tags": tags}
                for account_key, tags in account_groups
                if tags
            ],
            "daily_results": [merged[selected_day.isoformat()] for selected_day in days],
        }

    return with_tencent_context(run)
