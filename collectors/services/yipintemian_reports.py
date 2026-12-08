from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from django.conf import settings

from .local_env import configured


API_BASE = "https://mbuy-merchant.yipintemian.com/mbuy-hb-merchant/hbMerchant"
LOGIN_URL = f"{API_BASE}/login"
REPORT_URL = f"{API_BASE}/merchantShopDataReport/getReportList"
ORIGIN = "https://static-mbuy-merchant-v1.yipintemian.com"
OPERATOR_CODE = "whhryyyx"
TOKEN_PATH = Path(settings.BASE_DIR) / "yipintemian_token.json"


class YipintemianError(RuntimeError):
    pass


@dataclass(frozen=True)
class YipintemianMetrics:
    day: date
    total_order_cash: Decimal
    total_order_num: Decimal
    refund_cash: Decimal
    refund_order_num: Decimal


def decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0").replace(",", ""))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _headers(token: str = "") -> dict[str, str]:
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json;charset=UTF-8",
        "Origin": ORIGIN,
        "Referer": f"{ORIGIN}/",
        "X-Requested-With": "XMLHttpRequest",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36",
    }
    if token:
        headers["token"] = token
    return headers


def _fetch_json(
    context: Any,
    *,
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: int = 30_000,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False)
    response = context.request.fetch(
        url,
        method=method,
        headers=headers,
        params=params,
        data=data,
        timeout=timeout,
    )
    text = response.text()
    try:
        body = json.loads(text)
    except json.JSONDecodeError as exc:
        raise YipintemianError(f"一品特免接口返回非 JSON，HTTP {response.status}。") from exc
    if not response.ok:
        raise YipintemianError(f"一品特免接口返回 HTTP {response.status}。")
    return body


def _read_cached_token() -> str:
    if not TOKEN_PATH.exists():
        return ""
    try:
        data = json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(data.get("token") or "")


def _write_cached_token(token: str) -> None:
    TOKEN_PATH.write_text(json.dumps({"token": token}, ensure_ascii=False, indent=2), encoding="utf-8")


def login_token(context: Any) -> str:
    account = configured("YIPINTEMIAN_ACCOUNT")
    password = configured("YIPINTEMIAN_PASSWORD")
    if not account or not password:
        raise YipintemianError(
            "一品特免登录凭据未配置，请在项目本机 .env 中设置 YIPINTEMIAN_ACCOUNT 和 YIPINTEMIAN_PASSWORD。"
        )
    payload = {
        "account": account,
        "md5Password": hashlib.md5(password.encode("utf-8")).hexdigest(),
    }
    body = _fetch_json(
        context,
        url=LOGIN_URL,
        method="POST",
        headers=_headers(),
        payload=payload,
    )
    if body.get("code") not in (0, "0"):
        raise YipintemianError(body.get("msg") or body.get("message") or "一品特免登录失败")
    token = str((body.get("data") or {}).get("token") or "")
    if not token:
        raise YipintemianError("一品特免登录成功但未返回 token")
    _write_cached_token(token)
    return token


def _fetch_report_with_token(context: Any, selected_day: date, token: str) -> dict[str, Any]:
    date_text = selected_day.isoformat()
    return _fetch_json(
        context,
        url=REPORT_URL,
        method="GET",
        headers=_headers(token),
        params={
            "startDate": date_text,
            "endDate": date_text,
            "refundTimeType": "payTime",
            "operatorCode": OPERATOR_CODE,
        },
    )


def fetch_report(context: Any, selected_day: date) -> YipintemianMetrics:
    token = _read_cached_token() or login_token(context)
    body = _fetch_report_with_token(context, selected_day, token)
    if body.get("code") not in (0, "0"):
        token = login_token(context)
        body = _fetch_report_with_token(context, selected_day, token)
    if body.get("code") not in (0, "0"):
        raise YipintemianError(body.get("msg") or body.get("message") or "一品特免报表接口调用失败")

    data = body.get("data") or {}
    sum_data = data.get("sumData") or {}
    return YipintemianMetrics(
        day=selected_day,
        total_order_cash=decimal(sum_data.get("totalOrderCash")),
        total_order_num=decimal(sum_data.get("totalOrderNum")),
        refund_cash=decimal(sum_data.get("refundCash")),
        refund_order_num=decimal(sum_data.get("refundOrderNum")),
    )
