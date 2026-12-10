from __future__ import annotations

import hashlib
import base64
import json
import os
import re
import time
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from typing import Any, Iterable

from openpyxl import Workbook, load_workbook

from .juhuomai_throttle import wait_for_juhuomai_request


class JuhuomaiOrderError(RuntimeError):
    pass


DEFAULT_ROOT = Path(
    os.environ.get(
        "JUHUOMAI_ROOT",
        r"D:\自动做表代码\cord\腾讯聚好麦",
    )
)
LEGACY_CONFIG = DEFAULT_ROOT / "config.yaml"


def _legacy_scalar(name: str) -> str:
    try:
        text = LEGACY_CONFIG.read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(rf"^\s*{re.escape(name)}\s*:\s*([^#\r\n]+)", text, re.MULTILINE)
    return (match.group(1).strip().strip("'\"") if match else "")


DEFAULT_INCOMING_DIR = Path(
    os.environ.get(
        "JUHUOMAI_INCOMING_DIR",
        _legacy_scalar("incoming_dir") or str(DEFAULT_ROOT / "incoming"),
    )
)
DEFAULT_RESULT_DIR = Path(
    os.environ.get(
        "JUHUOMAI_RESULT_DIR",
        _legacy_scalar("result_dir") or str(DEFAULT_ROOT / "result"),
    )
)
RAW_EXTRACTED_DIR = Path(
    os.environ.get(
        "JUHUOMAI_RAW_EXTRACTED_DIR",
        str(DEFAULT_INCOMING_DIR / "raw_check"),
    )
)
DEFAULT_PASSWORD_FILE = Path(
    os.environ.get(
        "JUHUOMAI_PASSWORD_FILE",
        r"D:\自动做表代码\cord\腾讯定时数据\fetchers\juhuomai_password.txt",
    )
)
LEGACY_FETCHER_CONFIG = Path(
    os.environ.get(
        "JUHUOMAI_FETCHER_CONFIG",
        r"D:\自动做表代码\cord\腾讯定时数据\fetchers\juhuomai.yaml",
    )
)
EXPORT_BASE_URL = "https://api.zwxx2022.com/shop-common/exportdata"
DOWNLOAD_CENTER_URL = "https://ad.yixikeji.cn/#/system/manage/download_center"
OTP_EXPORT_PASSWORD_SITE = "juhuomai_export"
DEFAULT_EXPORT_SHOP_ID = "5707"
DEFAULT_EXPORT_POLL_INTERVAL_SECONDS = 5
DEFAULT_EXPORT_POLL_ATTEMPTS = 24

REQUIRED_COLUMNS = ("支付时间", "实付金额", "订单状态", "所属项目")
ORDER_ID_COLUMNS = ("订单编号", "订单号", "主订单编号", "订单ID", "订单id")


def _legacy_fetcher_scalar(name: str) -> str:
    try:
        text = LEGACY_FETCHER_CONFIG.read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(rf"^\s*{re.escape(name)}\s*:\s*([^#\r\n]+)", text, re.MULTILINE)
    return match.group(1).strip().strip("'\"") if match else ""


def _export_shop_id(headers: dict[str, str] | None = None) -> str:
    # 店铺态 JWT 会带当前登录账号的 shop_id；优先使用它，避免新曲线账号
    # 继续误用旧配置中的店铺 ID。
    authorization = (headers or {}).get("authorization", "")
    token = authorization.split(" ", 1)[1] if " " in authorization else authorization
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        token_shop_id = str(json.loads(base64.urlsafe_b64decode(payload).decode()).get("shop_id") or "")
    except Exception:
        token_shop_id = ""
    if token_shop_id:
        return token_shop_id
    return (
        os.environ.get("JUHUOMAI_SHOP_ID", "").strip()
        or _legacy_fetcher_scalar("shop_id")
        or DEFAULT_EXPORT_SHOP_ID
    )


def _export_poll_config() -> tuple[int, int]:
    interval = int(os.environ.get("JUHUOMAI_EXPORT_POLL_INTERVAL", DEFAULT_EXPORT_POLL_INTERVAL_SECONDS))
    attempts = int(os.environ.get("JUHUOMAI_EXPORT_POLL_ATTEMPTS", DEFAULT_EXPORT_POLL_ATTEMPTS))
    return max(1, interval), max(1, attempts)


def _legacy_export_headers() -> dict[str, str]:
    jwt = _legacy_fetcher_scalar("jwt")
    if not jwt:
        return {}
    try:
        payload = jwt.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        expires_at = int(json.loads(base64.urlsafe_b64decode(payload).decode()).get("exp") or 0)
        if expires_at and expires_at <= int(time.time()) + 60:
            return {}
    except Exception:
        pass
    code = _legacy_fetcher_scalar("api_code") or "1697803188"
    return {
        "accept": "application/json, text/plain, */*",
        "authorization": jwt if jwt.lower().startswith("bearer ") else f"Bearer {jwt}",
        "code": code,
        "content-type": "application/json; charset=UTF-8",
        "origin": "https://ad.yixikeji.cn",
        "referer": "https://ad.yixikeji.cn/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/150.0.0.0 Safari/537.36",
        "user-version": "1.2.9",
    }


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return str(value).strip()


def _amount(value: Any) -> Decimal:
    text = _text(value).replace(",", "").replace("¥", "")
    if not text:
        return Decimal("0")
    try:
        return Decimal(text)
    except InvalidOperation:
        return Decimal("0")


def _passwords() -> list[str]:
    paths = [DEFAULT_PASSWORD_FILE]
    configured = os.environ.get("JUHUOMAI_PASSWORD_FILES", "")
    if configured:
        paths = [Path(item.strip()) for item in configured.split(os.pathsep) if item.strip()]
    paths.append(DEFAULT_ROOT / "password.txt")

    values: list[str] = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if path.suffix.lower() == ".yaml":
            for line in text.splitlines():
                match = re.match(r"^\s*-\s*['\"]?([^'\"]+)['\"]?\s*$", line)
                if match:
                    values.append(match.group(1).strip())
        else:
            values.extend(line.strip() for line in text.splitlines())

    # The old config is intentionally parsed without logging its contents.
    try:
        text = LEGACY_CONFIG.read_text(encoding="utf-8")
    except OSError:
        text = ""
    match = re.search(r"^passwords:\s*\n((?:\s*-\s*.*\n?)*)", text, re.MULTILINE)
    if match:
        for line in match.group(1).splitlines():
            if "-" in line:
                values.append(line.split("-", 1)[1].strip().strip("'\""))

    return list(dict.fromkeys(value for value in values if value))


def _xlsx_bytes(archive: Path, passwords: Iterable[str]) -> tuple[str, bytes]:
    members: list[str]
    try:
        with zipfile.ZipFile(archive) as source:
            members = [name for name in source.namelist() if name.lower().endswith((".xlsx", ".xls"))]
            if not members:
                raise JuhuomaiOrderError(f"压缩包没有 Excel 文件：{archive.name}")
            member = members[0]
            for password in [*passwords, ""]:
                try:
                    raw = source.read(member, pwd=password.encode() if password else None)
                    load_workbook(BytesIO(raw), read_only=True, data_only=True).close()
                    return member, raw
                except Exception:
                    continue
    except zipfile.BadZipFile:
        pass

    # 聚好麦历史上也生成过 AES ZIP；pyzipper 是可选依赖，普通 zip 仍走标准库。
    try:
        import pyzipper
    except ImportError as exc:
        raise JuhuomaiOrderError(
            f"无法读取加密压缩包 {archive.name}：需要 pyzipper。"
        ) from exc
    try:
        with pyzipper.AESZipFile(archive) as source:
            members = [name for name in source.namelist() if name.lower().endswith((".xlsx", ".xls"))]
            if not members:
                raise JuhuomaiOrderError(f"压缩包没有 Excel 文件：{archive.name}")
            member = members[0]
            for password in [*passwords, ""]:
                try:
                    source.setpassword(password.encode() if password else None)
                    raw = source.read(member)
                    load_workbook(BytesIO(raw), read_only=True, data_only=True).close()
                    return member, raw
                except Exception:
                    continue
    except Exception as exc:
        raise JuhuomaiOrderError(f"解压失败：{archive.name}（解压码无效或压缩包损坏）") from exc
    raise JuhuomaiOrderError(f"解压失败：{archive.name}（解压码无效或压缩包损坏）")


def _save_raw_excel(archive: Path, member: str, raw: bytes, target_day: date) -> str:
    """保存解压后的原始 Excel，并返回相对 raw_check 目录的路径。"""
    target_dir = RAW_EXTRACTED_DIR / target_day.isoformat()
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{archive.stem}__{Path(member).name}"
    target = target_dir / filename
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    temporary.write_bytes(raw)
    temporary.replace(target)
    return target.relative_to(RAW_EXTRACTED_DIR).as_posix()


def raw_extracted_file_path(relative_path: str) -> Path:
    """Resolve a raw extracted file without allowing path traversal."""
    root = RAW_EXTRACTED_DIR.resolve()
    target = (root / relative_path).resolve()
    if target != root and root not in target.parents:
        raise ValueError("原始解压文件路径无效。")
    if not target.is_file():
        raise FileNotFoundError(relative_path)
    return target


def _worksheet_rows(raw: bytes, archive_name: str) -> tuple[list[str], list[dict[str, Any]]]:
    workbook = load_workbook(BytesIO(raw), read_only=True, data_only=True)
    try:
        for worksheet in workbook.worksheets:
            # WPS 导出的聚好麦文件有时把 worksheet dimension 错写成 A1，
            # 即使 XML 中实际存在完整的订单行。read_only 模式会信任这个
            # dimension，导致只读到表头；强制按实际 XML 重新计算范围。
            try:
                if worksheet.calculate_dimension() in {"A1", "A1:A1"}:
                    worksheet.reset_dimensions()
            except Exception:
                pass
            rows = worksheet.iter_rows(values_only=True)
            try:
                header = [_text(value) for value in next(rows)]
            except StopIteration:
                continue
            data_rows = list(rows)
            if not set(REQUIRED_COLUMNS).issubset(header):
                # 聚好麦无订单时会只导出“订单编号”表头，按空结果处理。
                if not data_rows and any(column in header for column in ORDER_ID_COLUMNS):
                    return header, []
                continue
            records = [dict(zip(header, row)) for row in data_rows]
            return header, records
    finally:
        workbook.close()
    raise JuhuomaiOrderError(f"Excel 中未找到订单明细列：{archive_name}")


def _order_key(record: dict[str, Any], archive_name: str, row_number: int) -> str:
    for column in ORDER_ID_COLUMNS:
        value = _text(record.get(column))
        if value:
            return f"id:{value}"
    stable = {
        key: _text(record.get(key))
        for key in ("支付时间", "实付金额", "订单状态", "所属项目", "投放人")
    }
    stable["source"] = archive_name
    stable["row"] = str(row_number)
    return "row:" + hashlib.sha256(json.dumps(stable, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def _stats(records: list[dict[str, Any]]) -> dict[str, Any]:
    # Keep the same order as the spreadsheet filters: project first, then
    # payment time, then closed status without clearing earlier filters.
    project_records = [record for record in records if _text(record.get("所属项目"))]
    total_amount_records = [record for record in project_records if _text(record.get("实付金额"))]
    paid_scope = [record for record in project_records if _text(record.get("支付时间"))]
    paid_amount_records = [record for record in paid_scope if _text(record.get("实付金额"))]
    refund_scope = [record for record in paid_scope if _text(record.get("订单状态")) == "已关闭"]
    refund_amount_records = [record for record in refund_scope if _text(record.get("实付金额"))]
    return {
        "total_orders": len(total_amount_records),
        "paid_orders": len(paid_amount_records),
        "paid_gmv": sum((_amount(record.get("实付金额")) for record in paid_amount_records), Decimal("0")),
        "refund_orders": len(refund_amount_records),
        "refund_gmv": sum((_amount(record.get("实付金额")) for record in refund_amount_records), Decimal("0")),
    }


def _json_stats(stats: dict[str, Any]) -> dict[str, Any]:
    return {
        key: (f"{value:.2f}" if isinstance(value, Decimal) else value)
        for key, value in stats.items()
    }


def _write_summary(target_day: date, total: dict[str, Any], nonvideo: dict[str, Any]) -> Path:
    DEFAULT_RESULT_DIR.mkdir(parents=True, exist_ok=True)
    output = DEFAULT_RESULT_DIR / f"juhuomai_{target_day.isoformat()}.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "聚好麦汇总"
    sheet.append([
        "date", "conversions_count", "order_amount", "total_orders",
        "refund_orders", "refund_amount", "nou_order_count", "nou_amount",
        "nou_total_orders", "nou_refund_orders", "nou_refund_amount",
    ])
    sheet.append([
        target_day.isoformat(), total["paid_orders"], float(total["paid_gmv"]), total["total_orders"],
        total["refund_orders"], float(total["refund_gmv"]), nonvideo["paid_orders"],
        float(nonvideo["paid_gmv"]), nonvideo["total_orders"], nonvideo["refund_orders"],
        float(nonvideo["refund_gmv"]),
    ])
    workbook.save(output)
    return output


def _save_bridge_password(password: str) -> Path:
    """把 APK 返回的最新解压码保存到旧脚本兼容的位置，不写入日志。"""
    value = _text(password)
    if not value:
        raise JuhuomaiOrderError("OTP 服务未返回聚好麦解压码。")
    target = Path(os.environ.get("JUHUOMAI_PASSWORD_FILE", str(DEFAULT_PASSWORD_FILE)))
    target.parent.mkdir(parents=True, exist_ok=True)
    values: list[str] = []
    if target.exists():
        try:
            values = [line.strip() for line in target.read_text(encoding="utf-8").splitlines() if line.strip()]
        except OSError:
            values = []
    values = [value, *[item for item in values if item != value]]
    temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    temp.write_text("\n".join(values) + "\n", encoding="utf-8")
    temp.replace(target)
    return target


def _response_json(response: Any, operation: str) -> dict[str, Any]:
    try:
        body = response.json()
    except Exception as exc:
        raise JuhuomaiOrderError(f"聚好麦{operation}接口返回不是 JSON（HTTP {response.status}）。") from exc
    if not response.ok:
        raise JuhuomaiOrderError(f"聚好麦{operation}接口 HTTP {response.status}。")
    if not isinstance(body, dict):
        raise JuhuomaiOrderError(f"聚好麦{operation}接口返回格式异常。")
    if body.get("code") not in (None, 0, "0"):
        raise JuhuomaiOrderError(
            f"聚好麦{operation}失败：{body.get('msg') or body.get('message') or body.get('code')}"
        )
    return body


def _export_params(target_day: date, shop_id: str) -> dict[str, Any]:
    start = f"{target_day.isoformat()} 00:00:00"
    end = f"{target_day.isoformat()} 23:59:59"
    return {
        "page": 1,
        "page_size": 10,
        "status": 0,
        "after_status": 0,
        "un_split_status": 0,
        "order_nums": "",
        "sku": "",
        "urge_send": 0,
        "phone": "",
        # 空值表示不按单个广告账户过滤；页面导出时也是空字符串。
        # 传 0 会让聚好麦生成只有表头的空订单文件。
        "ad_account_id": "",
        "admin_ids": "",
        "created_at": f"{start}_{end}",
        "deliver_time": "",
        "success_at": "",
        "pay_at": "",
        "active_type": 0,
        "activity_type": 0,
        "add_wechat": 0,
        "shop_id": int(shop_id) if str(shop_id).isdigit() else shop_id,
        "shop_ids": str(shop_id),
    }


def _list_export_items(context: Any, headers: dict[str, str], shop_id: str) -> list[dict[str, Any]]:
    wait_for_juhuomai_request()
    response = context.request.fetch(
        f"{EXPORT_BASE_URL}/list",
        method="GET",
        headers=headers,
        params={"page": 1, "page_size": 50, "shop_id": shop_id},
        timeout=30_000,
    )
    body = _response_json(response, "导出记录查询")
    data = body.get("data") or {}
    items = data.get("list") or data.get("rows") or []
    return [item for item in items if isinstance(item, dict)]


def _item_file_name(item: dict[str, Any]) -> str:
    return _text(item.get("file_name") or item.get("filename") or item.get("name"))


def _item_file_path(item: dict[str, Any]) -> str:
    return _text(item.get("file_path") or item.get("filePath") or item.get("download_url"))


def _item_export_params(item: dict[str, Any]) -> dict[str, Any]:
    raw = item.get("params")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _new_export_item(
    items: list[dict[str, Any]],
    *,
    target_day: date,
    before_keys: set[tuple[str, str]],
) -> dict[str, Any] | None:
    expected = f"orderList_{target_day:%Y%m%d}_"
    target_text = target_day.isoformat()
    for item in items:
        name = _item_file_name(item)
        path = _item_file_path(item)
        params = _item_export_params(item)
        created_at = _text(params.get("created_at"))
        matches_target = target_text in created_at or expected in name
        if not path or not matches_target:
            continue
        key = (name, path)
        if key not in before_keys:
            return item
    return None


def _dismiss_station_message_modal(page: Any) -> None:
    """Close the notification detail dialog that can cover download actions."""
    selector = ".station-message-detail-modal:visible"
    deadline = time.monotonic() + 30
    confirm_clicked = False
    while time.monotonic() < deadline:
        modal = page.locator(selector).first
        if not modal.count():
            return

        close_button = modal.locator(".ant-modal-close")
        if close_button.count() and close_button.first.is_visible():
            close_button.first.click(timeout=3_000)
        else:
            # This notice only enables its acknowledgement after the merchant
            # scrolls the full message body to the end.
            content = modal.locator(".detail-content.common_scroll_y")
            if content.count():
                content.first.evaluate(
                    "el => { el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll', {bubbles: true})); }"
                )

            confirm_button = modal.get_by_role(
                "button",
                name=re.compile(r"我已知悉|关闭|close|取消|确定", re.I),
            )
            if confirm_button.count() and confirm_button.first.is_visible():
                if confirm_button.first.is_enabled() and not confirm_clicked:
                    confirm_clicked = True
                    try:
                        # The Vue button may rerender immediately into a loading
                        # state; dispatching its DOM click avoids Playwright's
                        # stability wait racing that rerender.
                        confirm_button.first.evaluate("el => el.click()")
                    except Exception:
                        if not page.locator(selector).count():
                            return
                else:
                    # It is disabled until the full message body is read; after
                    # acknowledgement, wait for the server-side close to finish.
                    page.wait_for_timeout(300)
            else:
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)

    if page.locator(selector).count():
        raise JuhuomaiOrderError(
            "聚好麦下载中心的站内信详情弹窗未关闭，遮挡了下载按钮。"
        )


def _allow_address_notice_clickthrough(page: Any) -> None:
    """Keep the non-actionable address notice from intercepting download clicks."""
    try:
        page.evaluate(
            """
            () => document.querySelectorAll(".address-change-notice").forEach(notice => {
              notice.style.pointerEvents = "none";
              notice.querySelectorAll("*").forEach(child => {
                child.style.pointerEvents = "none";
              });
            })
            """
        )
    except Exception:
        pass


def _download_new_export(
    context: Any,
    headers: dict[str, str],
    item: dict[str, Any],
    incoming: Path,
    target_day: date,
) -> Path:
    filename = _item_file_name(item) or f"orderList_{target_day:%Y%m%d}_{int(time.time())}.zip"
    filename = Path(filename).name
    if not filename.lower().endswith(".zip"):
        filename += ".zip"
    incoming.mkdir(parents=True, exist_ok=True)
    target = incoming / filename
    temp = target.with_name(f".{target.stem}.{os.getpid()}.tmp")

    # 只有点击下载中心的按钮，聚好麦才会把记录状态更新为“已下载”。
    # 直接请求 file_path 只能拿到文件内容，状态仍会停留在“导出成功”。
    if hasattr(context, "pages"):
        # 不复用用户提前打开的下载中心页面。这个页面是单页应用，复用时
        # 即使 URL 没变，内部列表也可能停留在上一份导出结果。
        page = context.new_page()
        try:
            page.goto(DOWNLOAD_CENTER_URL, wait_until="domcontentloaded", timeout=30_000)
            page.wait_for_timeout(1_500)
            _dismiss_station_message_modal(page)
            _allow_address_notice_clickthrough(page)

            # 导出任务是异步创建的；每次轮询都刷新页面，确保第二份及后续
            # 文件不会被旧页面状态遮住。
            deadline = time.monotonic() + 75
            row = None
            button = None
            while time.monotonic() < deadline:
                _dismiss_station_message_modal(page)
                _allow_address_notice_clickthrough(page)
                row_candidate = page.locator("tr").filter(has_text=filename)
                button_candidate = row_candidate.locator('button[data-auth-scene="downloadFile"]')
                if button_candidate.count() == 1 and button_candidate.first.is_visible():
                    row = row_candidate
                    button = button_candidate.first
                    break
                page.wait_for_timeout(2_000)
                page.reload(wait_until="domcontentloaded", timeout=30_000)
                page.wait_for_timeout(1_500)

            if row is None or button is None:
                raise JuhuomaiOrderError(f"下载中心未找到可点击的导出记录：{filename}")

            # 下载中心是单页应用。记录出现后再刷新一次并重新定位，避免
            # 按钮仍属于刷新前的 DOM 状态；点击或下载事件失败时也重试，
            # 否则第二个导出容易被误判为失败。
            last_error: Exception | None = None
            for attempt in range(3):
                try:
                    if attempt:
                        page.reload(wait_until="domcontentloaded", timeout=30_000)
                        page.wait_for_timeout(2_000)
                    _dismiss_station_message_modal(page)
                    _allow_address_notice_clickthrough(page)
                    row = page.locator("tr").filter(has_text=filename)
                    button = row.locator('button[data-auth-scene="downloadFile"]')
                    if button.count() != 1 or not button.first.is_visible():
                        raise JuhuomaiOrderError(f"刷新后未找到可点击的导出记录：{filename}")
                    button = button.first
                    button.scroll_into_view_if_needed()
                    with page.expect_download(timeout=60_000) as download_info:
                        button.click(timeout=15_000)
                    download_info.value.save_as(str(temp))
                    page.wait_for_timeout(800)
                    page.reload(wait_until="domcontentloaded", timeout=30_000)
                    page.wait_for_timeout(1_000)
                    refreshed_row = page.locator("tr").filter(has_text=filename)
                    if refreshed_row.count() != 1 or "已下载" not in refreshed_row.inner_text():
                        raise JuhuomaiOrderError(
                            f"聚好麦下载按钮已点击，但状态未变为已下载：{filename}"
                        )
                    break
                except Exception as exc:
                    last_error = exc
                    temp.unlink(missing_ok=True)
                    if attempt == 2:
                        raise JuhuomaiOrderError(
                            f"点击聚好麦下载按钮失败：{filename}；{exc}"
                        ) from exc
                    time.sleep(2)
            if last_error is not None and not temp.exists():
                raise JuhuomaiOrderError(f"点击聚好麦下载按钮失败：{filename}；{last_error}")
        finally:
            try:
                page.close()
            except Exception:
                pass
    else:
        # 仅供不具备页面能力的单元测试上下文使用；真实流程始终走上面的页面点击。
        url = _item_file_path(item)
        wait_for_juhuomai_request()
        response = context.request.fetch(url, method="GET", timeout=60_000)
        if not response.ok:
            raise JuhuomaiOrderError(f"聚好麦导出文件下载失败（HTTP {response.status}）。")
        temp.write_bytes(response.body())

    if not temp.exists() or temp.stat().st_size <= 0:
        temp.unlink(missing_ok=True)
        raise JuhuomaiOrderError("聚好麦导出文件为空，已拒绝覆盖。")
    temp.replace(target)
    return target


def _export_and_download_with_context(context: Any, target_day: date, incoming: Path) -> Path:
    # 这个导出只使用新曲线账号的聚好麦登录态，避免覆盖其他账号会话。
    from .tencent_ads_reports import capture_yixi_api_headers
    from .douyin_mall_files import register_otp_wait, wait_consume_otp

    # 新曲线必须使用独立的聚好麦登录态。不能回退到旧配置里的 JWT，
    # 否则切换账号后可能仍然导出其他账号的数据。
    try:
        headers = capture_yixi_api_headers(context, account_key="xinquxian")
    except Exception as exc:
        raise JuhuomaiOrderError(
            "新曲线聚好麦账号自动重新登录失败："
            f"{exc}"
        ) from exc
    shop_id = _export_shop_id(headers)
    api_headers = {
        **headers,
        "content-type": "application/json; charset=UTF-8",
        "origin": "https://ad.yixikeji.cn",
    }
    before = _list_export_items(context, api_headers, shop_id)
    before_keys = {(_item_file_name(item), _item_file_path(item)) for item in before}

    password_task = register_otp_wait(valid_seconds=600, site=OTP_EXPORT_PASSWORD_SITE)
    params = _export_params(target_day, shop_id)
    wait_for_juhuomai_request()
    response = context.request.fetch(
        f"{EXPORT_BASE_URL}/create",
        method="POST",
        headers=api_headers,
        data=json.dumps({
            "params": json.dumps(params, ensure_ascii=False),
            "type": "order",
            "shop_id": int(shop_id) if str(shop_id).isdigit() else shop_id,
        }, ensure_ascii=False),
        timeout=30_000,
    )
    _response_json(response, "订单导出创建")

    interval, attempts = _export_poll_config()
    item = None
    for _ in range(attempts):
        item = _new_export_item(
            _list_export_items(context, api_headers, shop_id),
            target_day=target_day,
            before_keys=before_keys,
        )
        if item:
            break
        time.sleep(interval)
    if not item:
        raise JuhuomaiOrderError(
            f"已提交 {target_day.isoformat()} 的聚好麦订单导出，但在 {attempts * interval} 秒内未找到新的下载记录。"
        )

    downloaded = _download_new_export(context, api_headers, item, incoming, target_day)
    password = wait_consume_otp(
        password_task.request_id,
        timeout_seconds=300,
        retry_interval_seconds=60,
        site=OTP_EXPORT_PASSWORD_SITE,
    )
    _save_bridge_password(password)
    return downloaded


def export_and_parse_xinquxian_orders(target_day: date) -> dict[str, Any]:
    """先自动导出昨天订单，再接收 APK 解压码并解析新压缩包。"""
    from playwright.sync_api import sync_playwright

    from .browser import cdp_url, start_chrome

    start_chrome()
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        if not browser.contexts:
            raise JuhuomaiOrderError("Chrome 中没有可用的聚好麦登录会话。")
        context = browser.contexts[0]
        archive = _export_and_download_with_context(context, target_day, DEFAULT_INCOMING_DIR)
    result = parse_xinquxian_orders(
        target_day,
        incoming_dir=DEFAULT_INCOMING_DIR,
        archive_path=archive,
    )
    result["exported_archive"] = str(archive)
    result["export_mode"] = "api_create_list_download"
    return result


def parse_xinquxian_orders(
    target_day: date,
    *,
    incoming_dir: Path | None = None,
    archive_path: Path | None = None,
) -> dict[str, Any]:
    incoming = Path(incoming_dir or DEFAULT_INCOMING_DIR)
    if archive_path is not None:
        archives = [Path(archive_path)]
    else:
        prefix = f"orderList_{target_day:%Y%m%d}_"
        archives = sorted(path for path in incoming.glob(f"{prefix}*.zip") if path.is_file())
    if not archives:
        raise JuhuomaiOrderError(f"未找到 {target_day.isoformat()} 的聚好麦订单压缩包：{incoming}")

    passwords = _passwords()
    unique: dict[str, dict[str, Any]] = {}
    source_rows = 0
    archive_results: list[dict[str, Any]] = []
    archive_errors: list[str] = []
    raw_extracted_files: list[str] = []
    for archive in archives:
        try:
            member, raw = _xlsx_bytes(archive, passwords)
            _, records = _worksheet_rows(raw, archive.name)
        except JuhuomaiOrderError as exc:
            archive_errors.append(str(exc))
            continue
        source_rows += len(records)
        for row_number, record in enumerate(records, start=2):
            if not any(_text(value) for value in record.values()):
                continue
            unique.setdefault(_order_key(record, archive.name, row_number), record)
        raw_file = _save_raw_excel(archive, member, raw, target_day)
        raw_extracted_files.append(raw_file)
        archive_results.append({
            "name": archive.name,
            "member": member,
            "rows": len(records),
            "raw_extracted_file": raw_file,
        })

    if not archive_results:
        detail = "；".join(archive_errors[:3]) or "没有可解析的订单明细文件"
        raise JuhuomaiOrderError(f"{target_day.isoformat()} 的聚好麦订单压缩包均不可用：{detail}")

    records = list(unique.values())
    nonvideo_records = [
        record for record in records if _text(record.get("所属项目")).startswith("非视频号")
    ]
    total = _stats(records)
    nonvideo = _stats(nonvideo_records)
    output = _write_summary(target_day, total, nonvideo)
    return {
        "date": target_day.isoformat(),
        "archives": archive_results,
        "archive_errors": archive_errors,
        "source_rows": source_rows,
        "unique_rows": len(records),
        "total": _json_stats(total),
        "nonvideo": _json_stats(nonvideo),
        "output_path": str(output),
        "raw_extracted_files": raw_extracted_files,
    }
