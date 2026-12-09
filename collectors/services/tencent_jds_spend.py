from __future__ import annotations

import json
import time
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlencode

from .tencent_ads_reports import _fetch_json, _tencent_headers
from .tencent_session import resolve_tencent_api_state, with_tencent_context


ACCOUNT_LIST_URL = "https://ad.qq.com/ap/cron_task/get_account_list"
INTEGRATED_REPORT_URL = "https://ad.qq.com/api/v3.0/integrated_list_multiaccount/get"
BUSINESS_ID = 65889080
MP_TK = "5381"
ACCOUNT_PAGE_SIZE = 50
MAX_ACCOUNT_PAGES = 100
MAX_ACCOUNT_IDS = ACCOUNT_PAGE_SIZE * MAX_ACCOUNT_PAGES
OPERATION_STATUSES = (
    "CALCULATE_STATUS_EXCLUDE_DEL",
    "CALCULATE_STATUS_SUSPEND",
    "CALCULATE_STATUS_NORMAL",
    "CALCULATE_STATUS_DELETED",
)
ACCOUNT_SEARCHES = {
    "xinquxian": {
        "keyword": "广东储牌药业",
        "expected_name": "广东储牌药业有限公司",
    },
    "rongfa": {
        "keyword": "上海盟耀信息科技有限公司",
        "expected_name": "上海盟耀信息科技有限公司",
    },
}
REPORT_FIELDS = (
    "report.cost",
    "report.conversions_count",
    "report.order_pv",
    "report.order_amount",
    "account_id",
    "adgroup.adgroup_id",
    "adgroup.is_deleted",
    "adgroup.status",
    "adgroup.status_cn",
    "adgroup.dynamic_creative_status_info",
    "adgroup.created_by_industry_platform",
    "adgroup.adgroup_name",
    "adgroup.adgroup_status",
    "adgroup.configured_status",
    "adgroup.ad_count",
    "adgroup.dynamic_creative_id",
    "adgroup.placement_group_id",
    "adgroup.display_id",
    "adgroup.adgroup_operation",
    "adgroup.date_set",
    "adgroup.negative_word_cnt",
    "adgroup.flow_lock_status",
    "adgroup.bid_mode",
    "adgroup.dynamic_ad_type",
    "adgroup.search_intelligent_extension",
    "adgroup.bid_amount",
    "adgroup.billing_event",
    "adgroup.optimization_goal",
    "adgroup.optimization_goal_cn",
    "adgroup.smart_bid_type",
    "adgroup.smart_bid_type_cn",
    "adgroup.bid_scene",
    "report.view_count",
)


class TencentJdsSpendError(RuntimeError):
    pass


def _check_api_body(body: Any, label: str) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise TencentJdsSpendError(f"腾讯 JDS {label}接口返回格式无效。")
    code = body.get("code", body.get("ret"))
    if str(code) in {"0", "200"}:
        return body
    message = str(body.get("message") or body.get("msg") or "")
    if str(code) == "120009" or "ticket/token is expired" in message.lower():
        raise TencentJdsSpendError("腾讯广告登录态已过期（120009），请重新登录后重试。")
    raise TencentJdsSpendError(message or f"腾讯 JDS {label}接口失败（code={code}）。")


def _account_name(row: dict[str, Any]) -> str:
    return str(row.get("account_name") or row.get("accountName") or "").strip()


def _account_id(row: dict[str, Any]) -> int | None:
    value = row.get("account_id", row.get("accountId", row.get("uid")))
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise TencentJdsSpendError("腾讯账户列表包含无法识别的账户 ID。") from exc


def _fetch_account_ids(context: Any, state: Any, search: dict[str, str]) -> list[int]:
    keyword = search["keyword"]
    expected_name = search["expected_name"]
    headers = _tencent_headers(
        context,
        state,
        referer="https://ad.qq.com/worktable/65889080/agency-admanage-adv3?tab=adgroup",
    )
    headers.update({"g-tk": state.g_tk, "mp-tk": MP_TK, "x-requested-with": "XMLHttpRequest"})

    rows: list[dict[str, Any]] = []
    for page_number in range(1, MAX_ACCOUNT_PAGES + 1):
        body = _check_api_body(
            _fetch_json(
                context,
                url=ACCOUNT_LIST_URL,
                params={
                    "g_tk": state.g_tk,
                    "mp_tk": MP_TK,
                    "trace_id": state.trace_id,
                    "g_trans_id": state.trans_id,
                    "unicode": "1",
                    "page": page_number,
                    "page_size": ACCOUNT_PAGE_SIZE,
                    "cron_user_type": "CRON_USER_TYPE_SUBADVERTISER_FROM_AGENCY",
                    "select_account_type": "SELECT_ACCOUNT_TYPE_ADQ",
                    "keyword": keyword,
                    "valid_only": 1,
                    "is_cm": 1,
                    "business_id": BUSINESS_ID,
                },
                headers=headers,
            ),
            "账户列表",
        )
        data = body.get("data")
        batch = data.get("list") if isinstance(data, dict) else None
        if not isinstance(batch, list):
            raise TencentJdsSpendError(
                f"腾讯账户搜索“{keyword}”未返回账户列表，拒绝继续查询。"
            )
        rows.extend(item for item in batch if isinstance(item, dict))
        if len(rows) > MAX_ACCOUNT_IDS:
            raise TencentJdsSpendError(f"腾讯账户搜索“{keyword}”超过安全分页上限。")

        conf = data.get("conf") if isinstance(data, dict) else None
        total_pages = None
        if isinstance(conf, dict):
            for key in ("total_page", "total_pages", "page_count", "pageCount"):
                try:
                    if conf.get(key) not in (None, ""):
                        total_pages = int(conf[key])
                        break
                except (TypeError, ValueError):
                    continue
        if total_pages is not None:
            if page_number >= total_pages:
                break
            if not batch:
                raise TencentJdsSpendError(
                    f"腾讯账户搜索“{keyword}”第 {page_number} 页为空，但接口仍报告后续页。"
                )
        elif not batch or len(batch) < ACCOUNT_PAGE_SIZE:
            break
    else:
        raise TencentJdsSpendError(f"腾讯账户搜索“{keyword}”翻页超过安全上限。")

    names = sorted({_account_name(row) for row in rows})
    if names != [expected_name]:
        displayed_names = "、".join(name or "（空名称）" for name in names) or "（无匹配账户）"
        raise TencentJdsSpendError(
            f"账户名校验警告：关键词“{keyword}”预期仅匹配“{expected_name}”，"
            f"实际匹配：{displayed_names}。已停止该账户花费查询，未写入数据。"
        )

    ids: list[int] = []
    seen: set[int] = set()
    for row in rows:
        account_id = _account_id(row)
        if account_id is None:
            raise TencentJdsSpendError(
                f"账户名“{expected_name}”的搜索结果有缺失账户 ID，已停止查询。"
            )
        if account_id not in seen:
            ids.append(account_id)
            seen.add(account_id)
    if not ids:
        raise TencentJdsSpendError(f"未找到“{expected_name}”的账户 ID，拒绝将消耗当作 0。")
    return ids


def _report_referer() -> str:
    query = {
        "operation_status": list(OPERATION_STATUSES),
        "system_status": [],
    }
    return "https://ad.qq.com/worktable/65889080/agency-admanage-adv3?" + urlencode(
        {"tab": "adgroup", "query": json.dumps(query, ensure_ascii=False, separators=(",", ":"))}
    )


def _request_integrated_cost(context: Any, state: Any, ids: list[int], day: date) -> Decimal:
    headers = _tencent_headers(context, state, referer=_report_referer())
    headers.update({
        "g-tk": state.g_tk,
        "mp-tk": MP_TK,
        "enable-downgrade": "true",
        "x-requested-with": "XMLHttpRequest",
        "x-tsa-client-authentication": "true",
    })
    timestamp = str(int(time.time()))
    body = _check_api_body(
        _fetch_json(
            context,
            url=INTEGRATED_REPORT_URL,
            method="POST",
            params={"nonce": timestamp, "timestamp": timestamp},
            headers=headers,
            payload={
                "account_id_list": ids,
                "page": 1,
                "page_size": 1,
                "date_range": {"start_date": day.isoformat(), "end_date": day.isoformat()},
                "time_line": "REQUEST_TIME",
                "is_total": True,
                "fields": list(REPORT_FIELDS),
                "level": "ADGROUP",
                "group_by": ["adgroup_id"],
                "filtering": [{
                    "field": "adgroup.operation_status",
                    "operator": "IN",
                    "values": list(OPERATION_STATUSES),
                }],
            },
        ),
        "多账户汇总",
    )
    data = body.get("data")
    rows = data.get("list") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        warning = data.get("warning_message") if isinstance(data, dict) else None
        detail = f"接口提示：{warning}" if warning else "接口未返回汇总行"
        raise TencentJdsSpendError(f"腾讯 JDS {day.isoformat()} 消耗不可确认，{detail}；未将其当作 0。")
    first = rows[0]
    metrics = first.get("report") or first.get("summary") or first
    value = metrics.get("cost") if isinstance(metrics, dict) else None
    if value in (None, ""):
        raise TencentJdsSpendError(f"腾讯 JDS {day.isoformat()} 汇总结果缺少 report.cost。")
    try:
        return Decimal(str(value).replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise TencentJdsSpendError(f"腾讯 JDS {day.isoformat()} 消耗不是有效金额。") from exc


def fetch_integrated_jds_spend(day: date, *, account: str) -> Decimal:
    """Fetch JDS spend after dynamically resolving and validating advertiser accounts."""
    search = ACCOUNT_SEARCHES.get(account)
    if search is None:
        raise TencentJdsSpendError(f"未知腾讯 JDS 账户：{account}")

    def run(context: Any) -> Decimal:
        state = resolve_tencent_api_state(context)
        ids = _fetch_account_ids(context, state, search)
        return _request_integrated_cost(context, state, ids, day)

    return with_tencent_context(run)
