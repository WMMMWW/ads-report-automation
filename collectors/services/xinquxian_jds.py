from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from .browser import cdp_url, start_chrome
from .feishu_sheets import (
    FEISHU_DOCS,
    FeishuError,
    find_sheet_by_title,
    get_values_payload,
    put_values,
    sheet_id,
)
from .feishu_xinquxian_sync import ensure_xinquxian_day_row
from .tencent_agency_finance import fetch_agency_daily_cost
from .tencent_jds_spend import fetch_integrated_jds_spend


XINQUXIAN_JDS_SECTION_TITLE = "新曲线-腾讯JDS"
XINQUXIAN_JDS_DOC = FEISHU_DOCS["新曲线"]
DEFAULT_CSV_DIR = Path.home() / "Downloads"
CSV_GLOB = "归因订单明细*.csv"


def _text(value: Any) -> str:
    return str(value or "").strip()


def _money(value: Any) -> Decimal:
    text = _text(value).replace(",", "")
    if not text:
        return Decimal("0")
    try:
        return Decimal(text)
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _date_from_value(value: Any) -> date | None:
    text = _text(value)
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text[:19], fmt).date()
        except ValueError:
            continue
    return None


def find_latest_attribution_csv(directory: Path | None = None) -> Path:
    folder = Path(directory or DEFAULT_CSV_DIR)
    files = sorted(
        (path for path in folder.glob(CSV_GLOB) if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not files:
        raise FileNotFoundError(f"未找到归因订单明细 CSV：{folder / CSV_GLOB}")
    return files[0]


_FIELD_ALIASES = {
    "订单状态": ("订单状态", "状态"),
    "付款金额（元）": ("付款金额（元）", "付款金额(元)", "付款金额", "实付金额", "支付金额"),
    "下单时间": ("下单时间", "订单时间", "下单日期"),
    "广告平台": ("广告平台", "平台", "媒体", "渠道"),
}


def _canonicalize_record(row: dict[str, Any]) -> dict[str, str]:
    normalized = {str(key or "").strip(): _text(value) for key, value in row.items()}
    result: dict[str, str] = {}
    for canonical, aliases in _FIELD_ALIASES.items():
        result[canonical] = next(
            (normalized[name] for name in aliases if normalized.get(name, "") != ""),
            "",
        )
    return result


def _read_order_file(path: Path) -> list[dict[str, str]]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            records = [_canonicalize_record(row) for row in reader]
    elif suffix in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        workbook = load_workbook(path, read_only=True, data_only=True)
        records = []
        try:
            for worksheet in workbook.worksheets:
                rows = worksheet.iter_rows(values_only=True)
                header_map: dict[str, int] | None = None
                for row in rows:
                    headers = [str(value or "").strip() for value in row]
                    matched = {
                        canonical: next(
                            (headers.index(alias) for alias in aliases if alias in headers),
                            -1,
                        )
                        for canonical, aliases in _FIELD_ALIASES.items()
                    }
                    if matched["付款金额（元）"] >= 0 and matched["下单时间"] >= 0:
                        header_map = matched
                        break
                if header_map is None:
                    continue
                for row in rows:
                    if not row or not any(value not in (None, "") for value in row):
                        continue
                    records.append({
                        canonical: _text(row[index]) if index >= 0 and index < len(row) else ""
                        for canonical, index in header_map.items()
                    })
                if records:
                    break
        finally:
            workbook.close()
    else:
        raise ValueError(f"不支持的订单文件格式：{path.suffix}")

    if not records:
        raise ValueError("订单文件未找到包含付款金额和下单时间的表头/数据。")
    required = {"付款金额（元）", "下单时间"}
    missing = required - set(records[0])
    if missing:
        raise ValueError(f"订单文件缺少字段：{', '.join(sorted(missing))}")
    return records


def _stats(
    records: list[dict[str, str]],
    target_day: date,
    *,
    require_tencent_platform: bool = True,
) -> dict[str, Any]:
    tencent_rows = [
        row
        for row in records
        if (not require_tencent_platform or _text(row.get("广告平台")) in {"", "腾讯"})
        and _date_from_value(row.get("下单时间")) == target_day
    ]
    amount_rows = [row for row in tencent_rows if _text(row.get("付款金额（元）"))]
    # JDS 的表格口径把有付款金额的行同时记为总订单和支付订单。
    # 退款行仍保留在取消订单统计中，不在这里从支付订单中剔除。
    paid_rows = amount_rows
    refund_rows = [row for row in amount_rows if _text(row.get("订单状态")) == "退款"]
    return {
        "date": target_day.isoformat(),
        "source_rows": len(tencent_rows),
        "total_orders": len(amount_rows),
        "paid_orders": len(paid_rows),
        "paid_gmv": sum((_money(row.get("付款金额（元）")) for row in amount_rows), Decimal("0")),
        "refund_orders": len(refund_rows),
        "refund_gmv": sum((_money(row.get("付款金额（元）")) for row in refund_rows), Decimal("0")),
    }


def parse_attribution_file(
    path: str | Path,
    days: list[date],
    *,
    require_tencent_platform: bool = True,
) -> dict[str, Any]:
    source_path = Path(path).expanduser().resolve()
    records = _read_order_file(source_path)
    stats = [
        _stats(records, day, require_tencent_platform=require_tencent_platform)
        for day in days
    ]
    return {"path": str(source_path), "source_rows": len(records), "stats": stats}


def parse_attribution_csv(path: str | Path, days: list[date]) -> dict[str, Any]:
    return parse_attribution_file(path, days)


def fetch_jds_spend(
    target_day: date,
    *,
    product: str = "新曲线",
    media_channel: str = "京准通-JDS-腾讯",
    media_channel_exclude: str = "",
) -> Decimal:
    """Read JDS spend from the authenticated local pivot page session."""
    from playwright.sync_api import sync_playwright

    start_chrome()
    params = {
        "start_date": target_day.isoformat(),
        "end_date": target_day.isoformat(),
        "product": product,
        "dimensions": ["product", "media_channel"],
        "metrics": ["cost"],
        "preset": "ad_summary",
        "report_mode": "matrix",
        "page": "1",
        "page_size": "50",
    }
    if media_channel:
        params["media_channel"] = media_channel
    if media_channel_exclude:
        params["media_channel_exclude"] = media_channel_exclude
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(cdp_url())
        if not browser.contexts:
            raise FeishuError("Chrome 中没有可用的 Pivot 登录会话。")
        response = browser.contexts[0].request.get(
            "http://192.168.110.60:8010/api/pivot/",
            params=params,
            timeout=30_000,
        )
        if not response.ok:
            raise FeishuError(f"Pivot 接口 HTTP {response.status}。")
        content_type = (response.headers.get("content-type") or "").lower()
        body = response.text()
        if "text/html" in content_type or body.lstrip().startswith(("<!doctype", "<html")):
            raise FeishuError(
                "Pivot 登录态已失效，接口返回了登录页；请先在数据看板登录后再查询新曲线数据。"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise FeishuError("Pivot 接口返回的不是有效 JSON，请稍后重试。") from exc
    totals = payload.get("totals") or {}
    return _money(totals.get("cost"))


def _cell_text(value: Any) -> str:
    if isinstance(value, list):
        return "".join(_cell_text(item) for item in value).strip()
    if isinstance(value, dict):
        return _text(value.get("text") or value.get("value"))
    return _text(value)


def _month_sheet_title(day: date) -> str:
    return f"{day.year % 100:02d}年{day.month}月"


def _date_matches(value: Any, day: date) -> bool:
    return _cell_text(value) in {
        f"{day.month}月{day.day}日",
        day.isoformat(),
        f"{day.year}/{day.month}/{day.day}",
        f"{day.year}/{day.month:02d}/{day.day:02d}",
    }


def _sheet_values(target_sheet_id: str) -> list[list[Any]]:
    payload = get_values_payload(
        XINQUXIAN_JDS_DOC,
        f"{target_sheet_id}!A1:P2000",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    return ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []


def _section_start(rows: list[list[Any]]) -> int:
    for index, row in enumerate(rows, start=1):
        if _cell_text(row[0] if row else "") == XINQUXIAN_JDS_SECTION_TITLE:
            return index
    raise FeishuError(f"工作表中未找到分段：{XINQUXIAN_JDS_SECTION_TITLE}")


def _find_date_row(rows: list[list[Any]], start: int, day: date) -> int:
    for row_number in range(start + 1, len(rows) + 1):
        row = rows[row_number - 1]
        if _cell_text(row[0] if row else "") == "新曲线-腾讯非视频号":
            break
        if row and _date_matches(row[0], day):
            return row_number
    raise FeishuError(f"JDS 分段中未找到日期：{day.isoformat()}")


def compare_xinquxian_jds(
    csv_path: str | Path,
    *,
    yesterday: date,
    today: date,
    write: bool = False,
    require_tencent_platform: bool = True,
) -> dict[str, Any]:
    parsed = parse_attribution_file(
        csv_path,
        [yesterday, today],
        require_tencent_platform=require_tencent_platform,
    )
    spend = {
        yesterday.isoformat(): fetch_agency_daily_cost(yesterday, account="xinquxian"),
        today.isoformat(): fetch_integrated_jds_spend(today, account="xinquxian"),
    }
    spend_sources = {
        yesterday.isoformat(): "腾讯代理商财务（管佳康）",
        today.isoformat(): "腾讯 JDS 多账户（广东储牌药业）",
    }
    comparisons: list[dict[str, Any]] = []
    stats_by_date = {item["date"]: item for item in parsed["stats"]}

    for day in (yesterday, today):
        csv_stats = stats_by_date[day.isoformat()]
        located = ensure_xinquxian_day_row(
            day,
            XINQUXIAN_JDS_SECTION_TITLE,
            overrides={
                "cost": float(spend[day.isoformat()]),
                "total_orders": csv_stats["total_orders"],
                "paid_orders": csv_stats["paid_orders"],
                "paid_gmv": float(csv_stats["paid_gmv"]),
                "refund_orders": csv_stats["refund_orders"],
                "refund_gmv": float(csv_stats["refund_gmv"]),
            },
            write=write,
        )
        if located is None:
            comparisons.append({
                "date": day.isoformat(),
                "sheet_title": _month_sheet_title(day),
                "row": "",
                "csv_orders": csv_stats["total_orders"],
                "feishu_orders": "",
                "orders_difference": "",
                "csv_paid_orders": csv_stats["paid_orders"],
                "feishu_paid_orders": "",
                "paid_orders_difference": "",
                "csv_gmv": f"{csv_stats['paid_gmv']:.2f}",
                "feishu_gmv": "",
                "gmv_difference": "",
                "csv_refund_orders": csv_stats["refund_orders"],
                "feishu_refund_orders": "",
                "csv_refund_gmv": f"{csv_stats['refund_gmv']:.2f}",
                "feishu_refund_gmv": "",
                "pivot_spend": f"{spend[day.isoformat()]:.2f}",
                "spend_source": spend_sources[day.isoformat()],
                "feishu_spend": "",
                "spend_difference": "",
                "status": "跳过（未找到可写入的工作表）",
                "written": False,
            })
            continue
        target_sheet_id = located["sheet_id"]
        row_number = located["row"]
        rows = located["rows"]
        row = rows[row_number - 1]
        feishu_orders = _money(row[5] if len(row) > 5 else 0)
        feishu_paid_orders = _money(row[6] if len(row) > 6 else 0)
        feishu_gmv = _money(row[10] if len(row) > 10 else 0)
        feishu_refund_orders = _money(row[14] if len(row) > 14 else 0)
        feishu_refund_gmv = _money(row[15] if len(row) > 15 else 0)
        feishu_spend = _money(row[3] if len(row) > 3 else 0)
        if write:
            put_values(
                XINQUXIAN_JDS_DOC,
                f"{target_sheet_id}!D{row_number}:D{row_number}",
                [[float(spend[day.isoformat()])]],
            )
            # The supplied attribution export can contain both yesterday and today.
            # Keep all CSV-derived fields in sync for both rows, not just yesterday.
            put_values(
                XINQUXIAN_JDS_DOC,
                f"{target_sheet_id}!F{row_number}:G{row_number}",
                [[csv_stats["total_orders"], csv_stats["paid_orders"]]],
            )
            put_values(
                XINQUXIAN_JDS_DOC,
                f"{target_sheet_id}!K{row_number}:K{row_number}",
                [[float(csv_stats["paid_gmv"])]],
            )
            put_values(
                XINQUXIAN_JDS_DOC,
                f"{target_sheet_id}!O{row_number}:P{row_number}",
                [[csv_stats["refund_orders"], float(csv_stats["refund_gmv"])]],
            )
        if write:
            status = "已写入花费、总订单、支付订单、支付GMV及取消数据"
        elif day == today:
            status = "今日待写入"
        else:
            status = (
                "一致"
                if csv_stats["total_orders"] == feishu_orders
                and csv_stats["paid_orders"] == feishu_paid_orders
                and csv_stats["paid_gmv"] == feishu_gmv
                and csv_stats["refund_orders"] == feishu_refund_orders
                and csv_stats["refund_gmv"] == feishu_refund_gmv
                else "不一致"
            )
        comparisons.append(
            {
                "date": day.isoformat(),
                "sheet_title": located["sheet_title"],
                "row": row_number,
                "csv_orders": csv_stats["total_orders"],
                "feishu_orders": f"{feishu_orders:.0f}",
                "orders_difference": f"{Decimal(csv_stats['total_orders']) - feishu_orders:.0f}",
                "csv_paid_orders": csv_stats["paid_orders"],
                "feishu_paid_orders": f"{feishu_paid_orders:.0f}",
                "paid_orders_difference": f"{Decimal(csv_stats['paid_orders']) - feishu_paid_orders:.0f}",
                "csv_gmv": f"{csv_stats['paid_gmv']:.2f}",
                "feishu_gmv": f"{feishu_gmv:.2f}",
                "gmv_difference": f"{csv_stats['paid_gmv'] - feishu_gmv:.2f}",
                "csv_refund_orders": csv_stats["refund_orders"],
                "feishu_refund_orders": f"{feishu_refund_orders:.0f}",
                "csv_refund_gmv": f"{csv_stats['refund_gmv']:.2f}",
                "feishu_refund_gmv": f"{feishu_refund_gmv:.2f}",
                "pivot_spend": f"{spend[day.isoformat()]:.2f}",
                "spend_source": spend_sources[day.isoformat()],
                "feishu_spend": f"{feishu_spend:.2f}",
                "spend_difference": f"{spend[day.isoformat()] - feishu_spend:.2f}",
                "status": status,
                "written": write,
            }
        )
    return {
        "mode": "write" if write else "read_only",
        "csv_path": parsed["path"],
        "source_rows": parsed["source_rows"],
        "section_title": XINQUXIAN_JDS_SECTION_TITLE,
        "comparisons": comparisons,
    }
