from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date, datetime, time as day_time
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo


CID_ROUTE = "https://cid.smallfighter.com/#cid/order/pddall"
CID_ORIGIN = "https://cid.smallfighter.com"
CID_SWITCH_URL = f"{CID_ORIGIN}/v1/login/switchList"
CID_ORDER_URL = f"{CID_ORIGIN}/v1/cid/order/pdd-all-shop/summary"
CID_PROJECT_NAMES = {
    # The project page shows the numeric prefix; the switch list may omit it.
    # Both variants refer to the same Tianma project, unlike the old inferred
    # label "普药-起起-腾讯pdd(天麻胶囊）".
    "天麻胶囊": (
        "151405.天麻胶囊-腾讯pdd-起起-普药",
        "天麻胶囊-腾讯pdd-起起-普药",
    ),
    "葡萄糖酸钙": (
        "152240.葡萄糖钙片-腾讯pdd-起起-普药",
        "葡萄糖钙片-腾讯pdd-起起-普药",
    ),
    # CID has used both the product title and the 京万红-prefixed title in
    # the project switch list. Try the explicit names without hard-coding an
    # operator id, so the mapping survives project re-creation.
    "调经膏": ("京万红调经膏", "调经膏", "普药-起起-腾讯pdd(调经膏）"),
}


class CidError(RuntimeError):
    pass


@dataclass(frozen=True)
class CidMetrics:
    project_name: str
    day: date
    total_order_count: int
    payment_order_count: int
    payment_gmv: Decimal
    refund_order_count: int
    refund_amount: Decimal
    source: str = "CID 拼多多全店订单（付款时间）"


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0").replace(",", "").replace("¥", ""))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _int(value: Any) -> int:
    try:
        return int(_decimal(value))
    except (ValueError, TypeError):
        return 0


def _day_range(day: date) -> tuple[int, int]:
    zone = ZoneInfo("Asia/Shanghai")
    start = datetime.combine(day, day_time.min, tzinfo=zone)
    end = datetime.combine(day, day_time.max, tzinfo=zone)
    return int(start.timestamp()), int(end.timestamp())


def _page_for_cid(context: Any) -> Any:
    for page in reversed(getattr(context, "pages", []) or []):
        try:
            if (urlparse(page.url).hostname or "").lower() == "cid.smallfighter.com":
                return page
        except Exception:
            continue
    page = context.new_page()
    page.goto(CID_ROUTE, wait_until="domcontentloaded", timeout=30_000)
    return page


def _auth(context: Any) -> dict[str, str]:
    page = _page_for_cid(context)
    try:
        values = page.evaluate(
            """
            () => ({
              token: localStorage.getItem('td.token') || localStorage.getItem('token') || '',
              opUid: localStorage.getItem('td-op-uid') || localStorage.getItem('opUid') || '',
            })
            """
        ) or {}
    except Exception as exc:
        raise CidError("无法读取 CID 登录态，请先在拼多多全店订单页面登录。") from exc

    token = str(values.get("token") or "").strip()
    if not token:
        for cookie in context.cookies([CID_ORIGIN]):
            if cookie.get("name") in {"td.token", "token", "access_token"} and cookie.get("value"):
                token = str(cookie["value"])
                break
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        raise CidError("CID 登录态未确认，请先保持拼多多全店订单页面已登录。")

    op_uid = str(values.get("opUid") or "").strip()
    for cookie in context.cookies([CID_ORIGIN]):
        if cookie.get("name") in {"td-op-uid", "op_uid"} and cookie.get("value"):
            op_uid = str(cookie["value"])
            break
    headers = {
        "accept": "application/json, text/plain, */*",
        "authorization": f"Bearer {token}",
        "cache-control": "no-cache",
        "content-type": "application/json; charset=UTF-8",
        "origin": CID_ORIGIN,
        "referer": CID_ROUTE,
        "td-product": "cid",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/155.0.0.0 Safari/537.36",
    }
    if op_uid:
        headers["td-op-uid"] = op_uid
    return headers


def _request(context: Any, url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    response = context.request.fetch(
        url,
        method="POST",
        headers=headers,
        data=json.dumps(payload, ensure_ascii=False),
        timeout=30_000,
    )
    try:
        body = json.loads(response.text())
    except json.JSONDecodeError as exc:
        raise CidError(f"CID 接口返回非 JSON，HTTP {response.status}。") from exc
    if not response.ok:
        raise CidError(f"CID 接口 HTTP {response.status}：{body.get('message') or body.get('msg') or body}")
    if body.get("code") not in (None, 0, "0"):
        raise CidError(str(body.get("message") or body.get("msg") or "CID 接口调用失败"))
    return body


def _switch_list(context: Any, headers: dict[str, str]) -> dict[str, Any]:
    return _request(
        context,
        CID_SWITCH_URL,
        {
            "type": "message",
            "mid": 6,
            "req": 1,
            "uri": "v1/login/switchList",
            "hash": "#cid/order/pddall",
            "source": "td.web",
            "data": None,
        },
        headers,
    )


def _dicts(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _dicts(child)


def _text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("name") or value.get("title") or value.get("label") or "")
    return str(value or "")


def _normalize_project_name(value: Any) -> str:
    return (
        str(value or "")
        .replace("（", "(")
        .replace("）", ")")
        .replace(" ", "")
        .strip()
    )


def _project_id(item: dict[str, Any]) -> Any:
    for key in ("UserId", "user_id", "uid", "op_uid", "id", "_id", "project_id", "projectId"):
        if item.get(key) not in (None, ""):
            return item[key]
    return None


def _find_project(body: dict[str, Any], project_name: str | tuple[str, ...]) -> Any:
    requested_names = (project_name,) if isinstance(project_name, str) else project_name
    normalized_project_names = tuple(_normalize_project_name(name) for name in requested_names)
    candidates: list[tuple[str, Any]] = []
    for item in _dicts(body):
        name = " ".join(
            str(item.get(key) or "")
            for key in ("name", "Name", "projectName", "project_name", "title", "UserName", "username")
        )
        normalized_name = _normalize_project_name(name)
        if any(name_part in name or normalized_part in normalized_name for name_part, normalized_part in zip(requested_names, normalized_project_names)):
            project_id = _project_id(item)
            if project_id is not None:
                return project_id
        project_id = _project_id(item)
        if project_id is not None and name:
            candidates.append((name, project_id))
    # CID currently returns the 肠胃宁 project with an empty product suffix
    # ("普药-起起-腾讯跳拼多（）"). When the list has exactly one non-咽炎片
    # project, use it as the stable fallback instead of hard-coding its id.
    if project_name == "肠胃宁":
        fallback = [item for item in candidates if "咽炎片" not in item[0]]
        if len(fallback) == 1:
            return fallback[0][1]
    return None


def _value(body: dict[str, Any], names: tuple[str, ...]) -> Any:
    wanted = {name.lower() for name in names}
    for item in _dicts(body):
        for key, value in item.items():
            if str(key).lower() in wanted:
                return value
    return 0


def fetch_cid_metrics(context: Any, selected_day: date, project_name: str) -> CidMetrics:
    headers = _auth(context)
    project_list = _switch_list(context, headers)
    lookup_name = CID_PROJECT_NAMES.get(project_name, project_name)
    project_id = _find_project(project_list, lookup_name)
    if project_id is None:
        raise CidError(f"CID 项目列表中未找到：{lookup_name}")

    begin, end = _day_range(selected_day)
    # The CID summary endpoint uses td-op-uid to select the project context.
    # UserIds alone does not switch the active project and can return the
    # currently selected project's totals for every product.
    request_headers = dict(headers)
    request_headers["td-op-uid"] = str(project_id)
    time.sleep(0.2)
    body = _request(
        context,
        CID_ORDER_URL,
        {
            "mid": 16,
            "source": "td.web.vue",
            "hash": "#/cid/order/pddall",
            "url": "/v1/cid/order/pdd-all-shop/summary",
            "data": {
                "PayTimeRange": {"begindate": begin, "enddate": end},
                "UserIds": [project_id],
                "order": "OrderPayTime|-1",
                "level": 152,
                "Type": 152,
                "_type": "CID_PDD_TA_ORDER_STAT",
                "page": 1,
                "limit": 20,
                "findFolder": False,
                "includeSubFolder": False,
                "filterType": "goods",
                "metrics": [],
                "customSelectedColumnKeys": [],
            },
        },
        request_headers,
    )
    return CidMetrics(
        project_name=project_name,
        day=selected_day,
        total_order_count=_int(_value(body, ("total", "totalOrderNum", "totalOrderCount", "TotalOrderNum", "TotalOrderCount"))),
        payment_order_count=_int(_value(body, ("payOrder", "payOrderNum", "paymentOrderNum", "paidOrderNum", "PayOrderNum"))),
        payment_gmv=_decimal(_value(body, ("payPrice", "totalOrderCash", "paymentAmount", "payAmount", "PayAmount", "TotalPayAmount"))),
        refund_order_count=_int(_value(body, ("closeOrder", "refundOrderNum", "refundOrderCount", "RefundOrderNum", "RefundOrderCount"))),
        refund_amount=_decimal(_value(body, ("closeOrderPrice", "refundCash", "refundAmount", "RefundCash", "RefundAmount"))),
    )
