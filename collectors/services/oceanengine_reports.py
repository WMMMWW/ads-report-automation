from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from django.conf import settings

from .local_env import configured_path


OCEANENGINE_CURL_FILE = configured_path(
    "OCEANENGINE_CURL_FILE",
    settings.BASE_DIR / "login_state_oceanengine_curl.txt",
)
OCEANENGINE_QIQI_CURL_FILE = configured_path(
    "OCEANENGINE_QIQI_CURL_FILE",
    settings.BASE_DIR / "login_state_oceanengine_qiqi_curl.txt",
)
OCEANENGINE_ROI2_URL = "https://business.oceanengine.com/api/ebp/promotion/ecp/get_roi2_account_list"
OCEANENGINE_ROI2_PATH = "/api/ebp/promotion/ecp/get_roi2_account_list"
OCEANENGINE_FLOW_URL = "https://business.oceanengine.com/api/ebp/finance/flow/get_flow_list"
OCEANENGINE_DEFAULT_EBP_ID = "1858710510280987"
OCEANENGINE_QIQI_EBP_ID = "1858633565823049"
OCEANENGINE_DEFAULT_LABELS = [
    {"account": "default", "name": "熊宝堂", "keyword": "zy熊宝堂"},
    {"account": "default", "name": "北国熊宝", "keyword": "北国"},
    {"account": "default", "name": "龙牙", "keyword": "zy龙牙"},
]
OCEANENGINE_DISABLED_ACCOUNTS = {"qiqi"}
OCEANENGINE_NORTH_KEYWORD = "北国"
OCEANENGINE_FIELDS = [
    "stat_cost_for_roi2",
    "total_pay_order_count_for_roi2",
    "total_pay_order_gmv_include_coupon_for_roi2",
    "total_prepay_and_pay_order_roi2",
    "stat_total_balance",
    "total_prepay_and_pay_settle_roi2_1h",
    "total_order_settle_amount_for_roi2_1h",
    "total_order_settle_count_for_roi2_1h",
]
OCEANENGINE_FLOW_METRICS = [
    "cost",
    "non_grant_cost",
    "grant_cost",
    "shared_wallet_cost",
    "company_wallet_cost",
    "deduction_cost",
    "realtime_coupon_cost",
    "income",
    "non_grant_income",
    "grant_income",
    "transfer_in",
    "transfer_out",
    "balance",
    "non_grant_balance",
    "grant_balance",
]
OCEANENGINE_FLOW_DIMENSIONS = [
    "p_date",
    "advertiser_name",
    "advertiser_id",
    "advertiser_agent_name",
    "advertiser_agent_id",
    "belong_group",
    "company_name",
]


class OceanEngineError(RuntimeError):
    pass


@dataclass(frozen=True)
class OceanEngineSession:
    url: str
    headers: dict[str, str]
    body: dict[str, Any]


@dataclass(frozen=True)
class OceanEngineAccount:
    key: str
    display_name: str
    ebp_id: str
    curl_file: Path


OCEANENGINE_ACCOUNTS = {
    "default": OceanEngineAccount(
        key="default",
        display_name="广州自营",
        ebp_id=OCEANENGINE_DEFAULT_EBP_ID,
        curl_file=OCEANENGINE_CURL_FILE,
    ),
    "qiqi": OceanEngineAccount(
        key="qiqi",
        display_name="起起",
        ebp_id=OCEANENGINE_QIQI_EBP_ID,
        curl_file=OCEANENGINE_QIQI_CURL_FILE,
    ),
}


def _decode_windows_curl(text: str) -> str:
    return text.replace("^", "")


def _extract_quoted_arg(text: str, prefix: str) -> str:
    match = re.search(re.escape(prefix) + r'\s+"((?:\\.|[^"\\])*)"', text, re.S)
    if not match:
        raise OceanEngineError(f"巨量引擎登录态缺少 {prefix}。")
    return match.group(1)


def _extract_json_body(text: str) -> dict[str, Any]:
    raw = _extract_quoted_arg(text, "--data-raw")
    decoded = json.loads(f'"{raw}"')
    body = json.loads(decoded)
    if not isinstance(body, dict):
        raise OceanEngineError("巨量引擎请求体格式异常。")
    return body


def _extract_headers(text: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    allowed = {
        "accept",
        "accept-language",
        "cache-control",
        "content-type",
        "origin",
        "pragma",
        "referer",
        "user-agent",
        "x-csrftoken",
    }
    for name, value in re.findall(r'-H\s+"([^":;]+):\s*(.*?)"', text, re.S):
        if name.lower() in allowed:
            headers[name] = value
    headers["cookie"] = _extract_quoted_arg(text, "-b")
    return headers


def _url_with_ebp(url: str, ebp_id: str) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["ebpid"] = ebp_id
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def save_oceanengine_qiqi_curl(curl_text: str) -> dict[str, Any]:
    raw = (curl_text or "").strip()
    if not raw:
        raise OceanEngineError("请先粘贴肠胃宁/起起账号的巨量 curl。")

    decoded = _decode_windows_curl(raw)
    try:
        url = _extract_quoted_arg(decoded, "curl")
    except OceanEngineError:
        url = _extract_quoted_arg(decoded, "curl --url")
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    if parts.hostname != "business.oceanengine.com" or OCEANENGINE_ROI2_PATH not in parts.path:
        raise OceanEngineError("这个 curl 不是巨量 ROI2 账户列表接口，请重新复制。")
    if query.get("ebpid") != OCEANENGINE_QIQI_EBP_ID:
        raise OceanEngineError("这个 curl 不是起起/肠胃宁账号，请确认 ebpid 后再保存。")

    body = _extract_json_body(decoded)
    headers = _extract_headers(decoded)
    if not headers.get("cookie"):
        raise OceanEngineError("curl 缺少 cookie，无法作为登录态保存。")
    if not isinstance(body.get("fields"), list) or "stat_cost_for_roi2" not in body["fields"]:
        raise OceanEngineError("curl 请求体缺少 ROI2 消耗字段，请重新复制完整请求。")

    OCEANENGINE_QIQI_CURL_FILE.write_text(raw, encoding="utf-8")
    return {
        "ok": True,
        "path": str(OCEANENGINE_QIQI_CURL_FILE),
        "ebpid": OCEANENGINE_QIQI_EBP_ID,
        "field_count": len(body.get("fields") or []),
    }


def load_oceanengine_session(account: OceanEngineAccount | None = None) -> OceanEngineSession:
    selected_account = account or OCEANENGINE_ACCOUNTS["default"]
    curl_file = selected_account.curl_file
    if not curl_file.exists():
        if selected_account.key != "default" and OCEANENGINE_CURL_FILE.exists():
            curl_file = OCEANENGINE_CURL_FILE
        else:
            raise OceanEngineError(f"巨量引擎登录态文件不存在：{curl_file}")

    text = _decode_windows_curl(curl_file.read_text(encoding="utf-8"))
    try:
        url = _extract_quoted_arg(text, "curl")
    except OceanEngineError:
        url = _extract_quoted_arg(text, "curl --url")
    url = _url_with_ebp(url or OCEANENGINE_ROI2_URL, selected_account.ebp_id)
    body = _extract_json_body(text)
    headers = _extract_headers(text)
    return OceanEngineSession(url=url, headers=headers, body=body)


def _local_day_bounds(selected_day: date) -> tuple[str, str]:
    tz = ZoneInfo("Asia/Shanghai")
    start = datetime.combine(selected_day, time.min, tz)
    end = start + timedelta(days=1)
    return str(int(start.timestamp())), str(int(end.timestamp()))


def _decimal(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value).replace(",", ""))


def _fetch_json(session: OceanEngineSession, body: dict[str, Any]) -> dict[str, Any]:
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(
        session.url,
        data=payload,
        headers=session.headers,
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
    except Exception as exc:
        raise OceanEngineError(f"巨量引擎接口访问失败：{exc}") from exc

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OceanEngineError(f"巨量引擎接口返回不是 JSON：{raw[:200]}") from exc

    if parsed.get("code") != 0:
        raise OceanEngineError(parsed.get("msg") or f"巨量引擎接口返回 code={parsed.get('code')}")

    return parsed


def _flow_session(session: OceanEngineSession, account: OceanEngineAccount) -> OceanEngineSession:
    headers = dict(session.headers)
    headers["referer"] = (
        "https://business.oceanengine.com/ebp/finance/flow/daily-summary/account"
        f"?ebpid={account.ebp_id}"
    )
    return OceanEngineSession(
        url=_url_with_ebp(OCEANENGINE_FLOW_URL, account.ebp_id),
        headers=headers,
        body={},
    )


def _metric_value(metrics: dict[str, Any], name: str) -> Decimal:
    value = metrics.get(name)
    if isinstance(value, dict):
        return _decimal(value.get("ValueStr") or value.get("Value"))
    return _decimal(value)


def _account_name_text(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("ValueStr", "Value", "value", "name", "Name"):
            if value.get(key) not in (None, ""):
                return str(value[key]).strip()
        return ""
    return str(value or "").strip()


def _extract_account_names(payload: dict[str, Any]) -> list[str]:
    """Extract advertiser/account names from ROI2 dimensions across response shapes."""
    names: list[str] = []
    account_name_keys = {
        "accountname",
        "account_name",
        "advertisername",
        "advertiser_name",
    }

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                normalized_key = str(key).replace("-", "_").lower()
                if normalized_key in account_name_keys:
                    name = _account_name_text(value)
                    if name and name not in names:
                        names.append(name)
                elif normalized_key in {"list", "rows", "dimensions", "dimension", "data"}:
                    visit(value)
        elif isinstance(node, list):
            for item in node:
                visit(item)

    visit(payload)
    return names


def _validate_north_accounts(
    *,
    keyword: str,
    account_names: list[str],
    account_count: int,
) -> None:
    if keyword != OCEANENGINE_NORTH_KEYWORD or account_count <= 0:
        return
    if not account_names:
        raise OceanEngineError("北国筛选未返回账户名称，无法确认命中账户是否为 zy 开头，已停止。")
    if account_count > len(account_names):
        raise OceanEngineError(
            f"北国筛选命中 {account_count} 个账户，但只读取到 {len(account_names)} 个账户名称，已停止。"
        )
    invalid_names = [name for name in account_names if not name.casefold().startswith("zy")]
    if invalid_names:
        names = "、".join(invalid_names)
        raise OceanEngineError(f"北国筛选命中非 zy 开头账户：{names}，已停止，未同步数据。")


def fetch_oceanengine_flow_metrics(
    session: OceanEngineSession,
    *,
    account: OceanEngineAccount,
    keyword: str,
    selected_day: date,
) -> dict[str, Any]:
    day = selected_day.isoformat()
    base_body = {
        "appKeys": [80],
        "dataSetKey": "ebp_finances_flow_qc",
        "metrics": OCEANENGINE_FLOW_METRICS,
        "dimensions": OCEANENGINE_FLOW_DIMENSIONS,
        "filters": {
            "ConditionRelationshipType": 1,
            "Conditions": [
                {
                    "Field": "SearchText",
                    "Operator": 1,
                    "Values": [keyword],
                },
                {
                    "Field": "BelongGroup",
                    "Operator": 1,
                    "Values": [
                        json.dumps(
                            [{"GroupID": account.ebp_id, "QueryType": 2}],
                            ensure_ascii=False,
                        )
                    ],
                }
            ],
        },
        "startTime": day,
        "endTime": day,
        "limit": 200,
        "orderType": 2,
        "orderField": "p_date",
    }

    cost = Decimal("0")
    grant_cost = Decimal("0")
    shared_wallet_cost = Decimal("0")
    company_wallet_cost = Decimal("0")
    page = 1
    flow = _flow_session(session, account)
    while True:
        body = dict(base_body)
        body["page"] = page
        payload = _fetch_json(flow, body)
        data = payload.get("data") or {}
        list_data = data.get("list") or {}
        total_metrics = (
            list_data.get("totalMetrics")
            or list_data.get("Totals")
            or (data.get("tableList") or {}).get("totalMetrics")
            or data.get("totalMetrics")
            or {}
        )
        if total_metrics:
            pagination = list_data.get("pagination") or data.get("pagination") or {}
            finance_cost = _metric_value(total_metrics, "cost")
            grant_cost_value = _metric_value(total_metrics, "grant_cost")
            shared_wallet_cost_value = _metric_value(total_metrics, "shared_wallet_cost")
            company_wallet_cost_value = _metric_value(total_metrics, "company_wallet_cost")
            wallet_cost_value = shared_wallet_cost_value + company_wallet_cost_value
            return {
                "finance_cost": finance_cost,
                "grant_cost": grant_cost_value,
                "shared_wallet_cost": wallet_cost_value,
                "company_wallet_cost": company_wallet_cost_value,
                "flow_check_cost": finance_cost + wallet_cost_value,
                "has_flow_data": (
                    bool(int(pagination.get("total") or 0))
                    or finance_cost != 0
                    or grant_cost_value != 0
                    or wallet_cost_value != 0
                ),
            }

        rows = list_data.get("Rows") or []
        for row in rows:
            dimensions = row.get("Dimensions") or {}
            advertiser_name = dimensions.get("advertiser_name")
            if isinstance(advertiser_name, dict):
                advertiser_name = advertiser_name.get("ValueStr") or advertiser_name.get("Value")
            if keyword not in str(advertiser_name or ""):
                continue
            metrics = row.get("Metrics") or {}
            cost += _metric_value(metrics, "cost")
            grant_cost += _metric_value(metrics, "grant_cost")
            shared_wallet_cost += _metric_value(metrics, "shared_wallet_cost")
            company_wallet_cost += _metric_value(metrics, "company_wallet_cost")

        pagination = list_data.get("pagination") or {}
        total = int(pagination.get("total") or 0)
        limit = int(pagination.get("limit") or base_body["limit"])
        if not pagination.get("hasMore") and page * limit >= total:
            break
        page += 1

    return {
        "finance_cost": cost,
        "grant_cost": grant_cost,
        "shared_wallet_cost": shared_wallet_cost + company_wallet_cost,
        "company_wallet_cost": company_wallet_cost,
        "flow_check_cost": cost + shared_wallet_cost + company_wallet_cost,
        "has_flow_data": cost != 0 or grant_cost != 0 or shared_wallet_cost != 0 or company_wallet_cost != 0,
    }


def fetch_oceanengine_label(
    session: OceanEngineSession,
    *,
    account: OceanEngineAccount,
    label_name: str,
    keyword: str,
    selected_day: date,
) -> dict[str, Any]:
    start, end = _local_day_bounds(selected_day)
    body = dict(session.body)
    body.update({
        "startTime": start,
        "endTime": end,
        "offset": 1,
        "limit": 100,
        "fields": OCEANENGINE_FIELDS,
    })
    body.setdefault("filter", {})
    body["filter"] = dict(body["filter"])
    body["filter"]["search"] = {
        "keyword": keyword,
        "searchType": 6,
        "queryType": "phrase",
    }

    payload = _fetch_json(session, body)
    data = payload.get("data") or {}
    metrics = data.get("totalMetrics") or {}
    pagination = data.get("pagination") or {}
    account_names = _extract_account_names(data)
    account_count = int(pagination.get("total") or len(account_names))
    _validate_north_accounts(
        keyword=keyword,
        account_names=account_names,
        account_count=account_count,
    )
    stat_cost_for_roi2 = _decimal(metrics.get("stat_cost_for_roi2"))
    flow_metrics = fetch_oceanengine_flow_metrics(
        session,
        account=account,
        keyword=keyword,
        selected_day=selected_day,
    )
    finance_cost = flow_metrics["finance_cost"]
    flow_check_cost = flow_metrics["flow_check_cost"]
    has_flow_data = bool(flow_metrics["has_flow_data"])
    selected_cost = stat_cost_for_roi2
    cost_check_ok = (not has_flow_data) or abs(flow_check_cost - stat_cost_for_roi2) <= Decimal("0.01")
    if has_flow_data and not cost_check_ok:
        cost_source = "stat_cost_for_roi2（flow+共享钱包不一致）"
    elif not has_flow_data:
        cost_source = "stat_cost_for_roi2（flow 无数据）"
    else:
        cost_source = "stat_cost_for_roi2（flow+共享钱包已核对）"
    return {
        "name": label_name,
        "account": account.key,
        "account_display": account.display_name,
        "keyword": keyword,
        "account_count": account_count,
        "account_names": account_names,
        "account_name_check_ok": (
            keyword != OCEANENGINE_NORTH_KEYWORD
            or account_count == 0
            or bool(account_names)
            and all(name.casefold().startswith("zy") for name in account_names)
        ),
        "cost": selected_cost,
        "stat_cost_for_roi2": stat_cost_for_roi2,
        "roi_cost": stat_cost_for_roi2,
        "finance_cost": finance_cost,
        "grant_cost": flow_metrics["grant_cost"],
        "shared_wallet_cost": flow_metrics["shared_wallet_cost"],
        "flow_check_cost": flow_check_cost,
        "cost_check_ok": cost_check_ok,
        "cost_check_warning": "" if cost_check_ok else (
            f"ROI2 {stat_cost_for_roi2} / flow+共享钱包 {flow_check_cost}"
        ),
        "cost_source": cost_source,
        "orders": _decimal(metrics.get("total_pay_order_count_for_roi2")),
        "gmv": _decimal(metrics.get("total_pay_order_gmv_include_coupon_for_roi2")),
    }


def parse_oceanengine_labels(raw: str | None) -> list[dict[str, str]]:
    if not raw:
        return list(OCEANENGINE_DEFAULT_LABELS)

    labels = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        if "=" in line:
            name, keyword = line.split("=", 1)
        else:
            name = keyword = line
        account_key = "default"
        clean_name = name.strip()
        if ":" in clean_name:
            prefix, clean_name = clean_name.split(":", 1)
            prefix = prefix.strip()
            if prefix in OCEANENGINE_ACCOUNTS:
                account_key = prefix
            else:
                for key, account in OCEANENGINE_ACCOUNTS.items():
                    if prefix == account.display_name:
                        account_key = key
                        break
        labels.append({"account": account_key, "name": clean_name.strip(), "keyword": keyword.strip()})
    return labels or list(OCEANENGINE_DEFAULT_LABELS)


def oceanengine_labels_text(labels: list[dict[str, str]] | None = None) -> str:
    selected = labels or OCEANENGINE_DEFAULT_LABELS
    lines = []
    for item in selected:
        account_key = item.get("account") or "default"
        prefix = ""
        if account_key != "default":
            prefix = f"{OCEANENGINE_ACCOUNTS[account_key].display_name}:"
        lines.append(f"{prefix}{item['name']}={item['keyword']}")
    return "\n".join(lines)


def build_oceanengine_daily_report(
    labels: list[dict[str, str]] | None = None,
    *,
    include_yesterday: bool = True,
) -> dict[str, Any]:
    selected_labels = [
        label for label in (labels or list(OCEANENGINE_DEFAULT_LABELS))
        if (label.get("account") or "default") not in OCEANENGINE_DISABLED_ACCOUNTS
    ]
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    days = [today]
    if include_yesterday:
        days.append(today - timedelta(days=1))

    sessions = {
        key: load_oceanengine_session(account)
        for key, account in OCEANENGINE_ACCOUNTS.items()
        if any((label.get("account") or "default") == key for label in selected_labels)
    }
    daily_results = []
    jobs = [(selected_day, label) for selected_day in days for label in selected_labels]
    max_workers = min(6, len(jobs)) or 1
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        fetched = list(
            executor.map(
                lambda item: fetch_oceanengine_label(
                    sessions[item[1].get("account") or "default"],
                    account=OCEANENGINE_ACCOUNTS[item[1].get("account") or "default"],
                    label_name=item[1]["name"],
                    keyword=item[1]["keyword"],
                    selected_day=item[0],
                ),
                jobs,
            )
        )

    index = 0
    for selected_day in days:
        reports = fetched[index:index + len(selected_labels)]
        index += len(selected_labels)
        daily_results.append({
            "date": selected_day.isoformat(),
            "reports": reports,
        })

    return {
        "daily_results": daily_results,
        "labels": selected_labels,
        "login_state_file": str(OCEANENGINE_CURL_FILE),
        "accounts": {
            key: {
                "display_name": account.display_name,
                "ebp_id": account.ebp_id,
                "login_state_file": str(account.curl_file),
            }
            for key, account in OCEANENGINE_ACCOUNTS.items()
        },
    }
