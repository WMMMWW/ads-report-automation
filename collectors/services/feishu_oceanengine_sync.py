from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from .feishu_sheets import (
    FEISHU_DOCS,
    FeishuDoc,
    FeishuError,
    append_style,
    copy_sheet,
    delete_dimension_rows,
    find_sheet_by_title,
    formula,
    get_values_payload,
    insert_dimension_rows,
    merge_cells,
    put_values,
    set_rows_visible,
    sheet_id,
    unmerge_cells,
)


OCEAN_DOC_KEY = "巨量"
QIQI_DOC_KEY = "巨量起起"
OCEAN_SHEET_SUFFIX = "千川"
OCEAN_PRODUCTS = (
    ("熊宝堂", "熊宝堂"),
    ("北国熊宝", "北国熊宝"),
    ("龙牙", "龙牙2粒"),
)
QIQI_PRODUCTS = (
    ("藿香正气", "藿香正气"),
    ("肠胃宁", "肠胃宁"),
)
QIQI_HEADER_ROW = [
    "日期", "产品", "媒体", "账户消耗", "现金消耗", "订单数", "前端转化成本",
    "前端GMV", "前端客单价", "前端ROI", "现金ROI",
]
HEADER_ROW = [
    "日期", "产品", "媒体", "渠道", "账户消耗", "现金消耗", "订单数", "前端转化成本",
    "前端GMV", "前端客单价", "前端ROI", "现金ROI", "当日退货数", "当日退货GMV",
    "当日退货率", "当日现金ROI",
]
HEADER_STYLE = {
    "font": {"bold": True, "clean": False},
    "hAlign": 1,
    "vAlign": 1,
    "backColor": "#83D8F1",
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}
ORANGE_HEADER_STYLE = {
    "font": {"bold": True, "clean": False},
    "hAlign": 1,
    "vAlign": 1,
    "backColor": "#F4B183",
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}
NORMAL_ROW_STYLE = {
    "font": {"bold": False, "clean": False},
    "hAlign": 1,
    "vAlign": 1,
    "backColor": "#FFFFFF",
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}
SUMMARY_STYLE = {
    "font": {"bold": True, "clean": False},
    "hAlign": 1,
    "vAlign": 1,
    "backColor": "#D9EEF7",
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}
NUMBER_STYLE = {"formatter": "#,##0.00", "hAlign": 1, "vAlign": 1, "borderType": "FULL_BORDER", "borderColor": "#D9D9D9", "clean": False}
INTEGER_STYLE = {"formatter": "#,##0", "hAlign": 1, "vAlign": 1, "borderType": "FULL_BORDER", "borderColor": "#D9D9D9", "clean": False}
PERCENT_STYLE = {"formatter": "0.00%", "hAlign": 1, "vAlign": 1, "borderType": "FULL_BORDER", "borderColor": "#D9D9D9", "clean": False}
DATE_CELL_STYLE = {"hAlign": 1, "vAlign": 1, "backColor": "#FFFFFF", "borderType": "FULL_BORDER", "borderColor": "#D9D9D9", "clean": False}
QIQI_WARN_STYLE = {
    "hAlign": 1,
    "vAlign": 1,
    "backColor": "#FCE4D6",
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}


@dataclass(frozen=True)
class OceanMetrics:
    name: str
    cost: Decimal
    grant_cost: Decimal
    orders: Decimal
    gmv: Decimal
    account: str = "default"
    cost_check_ok: bool = True


def sync_oceanengine_report_to_feishu(report: dict[str, Any], *, run_date: date) -> dict[str, Any]:
    daily_results = report.get("daily_results") or []
    results = []
    for daily in reversed(daily_results):
        day = date.fromisoformat(str(daily["date"]))
        metrics = _metrics_by_name(daily.get("reports") or [])
        default_metrics = {name: item for name, item in metrics.items() if item.account == "default"}
        qiqi_metrics = {name: item for name, item in metrics.items() if item.account == "qiqi"}
        if default_metrics:
            results.append(_sync_ocean_day(day, default_metrics))
        if qiqi_metrics:
            results.append(_sync_qiqi_day(day, qiqi_metrics))
    return {"ok": True, "mode": "oceanengine_daily_rows", "run_date": run_date.isoformat(), "results": results}


def _sync_ocean_day(day: date, metrics: dict[str, OceanMetrics]) -> dict[str, Any]:
    doc = FEISHU_DOCS[OCEAN_DOC_KEY]
    target_sheet_id = ensure_ocean_month_sheet(doc, day)
    row = find_day_header_row(doc, target_sheet_id, day)
    action = "updated"
    needs_style = False
    if row is None:
        row = next_append_row(doc, target_sheet_id)
        if row > 1:
            insert_dimension_rows(doc, target_sheet_id, row - 1, row + 4, inherit_style="BEFORE")
        action = "appended"
        needs_style = True
    values = ocean_day_rows(day, row, metrics)
    put_values(doc, f"{target_sheet_id}!A{row}:P{row + 4}", values)
    if needs_style:
        style_ocean_block(doc, target_sheet_id, row)
    return {"doc": OCEAN_DOC_KEY, "sheet_id": target_sheet_id, "date": day.isoformat(), "row": row, "action": action}


def _sync_qiqi_day(day: date, metrics: dict[str, OceanMetrics]) -> dict[str, Any]:
    doc = FEISHU_DOCS[QIQI_DOC_KEY]
    target_sheet_id = ensure_qiqi_month_sheet(doc, day)
    updated = []
    for report_name, product_name in QIQI_PRODUCTS:
        item = metrics.get(report_name)
        if item is None:
            continue
        row = find_qiqi_product_day_row(doc, target_sheet_id, day, product_name)
        if row is None:
            raise FeishuError(f"巨量起起表未找到 {product_name} {day.month}月{day.day}日 数据行。")
        set_rows_visible(doc, target_sheet_id, row - 1, row, True)
        put_values(doc, f"{target_sheet_id}!A{row}:K{row}", [qiqi_daily_row(day, row, item, product_name)])
        append_style(doc, f"{target_sheet_id}!A{row}:K{row}", QIQI_WARN_STYLE if not item.cost_check_ok else NORMAL_ROW_STYLE)
        updated.append({"product": product_name, "row": row, "cost_check_ok": item.cost_check_ok})
    return {
        "doc": QIQI_DOC_KEY,
        "sheet_id": target_sheet_id,
        "date": day.isoformat(),
        "action": "updated",
        "rows": updated,
    }


def ensure_qiqi_month_sheet(doc: FeishuDoc, day: date) -> str:
    title = qiqi_month_title(day)
    existing = find_sheet_by_title(doc, title)
    if existing:
        existing_id = sheet_id(existing)
        if qiqi_sheet_needs_rebuild(doc, existing_id, day):
            prepare_qiqi_month_sheet(doc, existing_id, day)
        return existing_id
    previous_day = day.replace(day=1) - timedelta(days=1)
    previous = find_sheet_by_title(doc, qiqi_month_title(previous_day))
    if not previous:
        raise FeishuError(f"未找到上月巨量起起工作表：{qiqi_month_title(previous_day)}")
    copied_id = copy_sheet(doc, sheet_id(previous), title)
    prepare_qiqi_month_sheet(doc, copied_id, day)
    return copied_id


def qiqi_month_title(day: date) -> str:
    return f"{day.month}月"


def days_in_month(day: date) -> int:
    return calendar.monthrange(day.year, day.month)[1]


def month_summary_title(day: date) -> str:
    return f"{day.month}月数据汇总"


def prepare_qiqi_month_sheet(doc: FeishuDoc, target_sheet_id: str, day: date) -> None:
    rows: list[list[Any]] = []
    current_row = 1
    for product_index, (_report_name, product_name) in enumerate(QIQI_PRODUCTS):
        if product_index:
            rows.append([None] * 11)
            current_row += 1
        rows.append(QIQI_HEADER_ROW)
        current_row += 1
        start_row = current_row
        for offset in range(days_in_month(day)):
            row_number = current_row
            row_day = day.replace(day=1) + timedelta(days=offset)
            zero = OceanMetrics(name=product_name, cost=Decimal("0"), grant_cost=Decimal("0"), orders=Decimal("0"), gmv=Decimal("0"), account="qiqi")
            rows.append(qiqi_daily_row(row_day, row_number, zero, product_name))
            current_row += 1
        summary_row = current_row
        rows.append(qiqi_summary_row(summary_row, month_summary_title(day), start_row, summary_row - 1))
        current_row += 1

    safe_unmerge_cells(doc, f"{target_sheet_id}!A1:K{len(rows)}")
    put_values(doc, f"{target_sheet_id}!A1:K{len(rows)}", rows)
    first_summary_row = 1 + days_in_month(day) + 1
    second_header_row = first_summary_row + 2
    second_summary_row = second_header_row + days_in_month(day) + 1
    for row in (first_summary_row, second_summary_row):
        merge_cells(doc, f"{target_sheet_id}!A{row}:C{row}")
        append_style(doc, f"{target_sheet_id}!A{row}:K{row}", SUMMARY_STYLE)
    append_style(doc, f"{target_sheet_id}!A1:K1", HEADER_STYLE)
    append_style(doc, f"{target_sheet_id}!A{second_header_row}:K{second_header_row}", HEADER_STYLE)
    append_style(doc, f"{target_sheet_id}!A2:K{first_summary_row - 1}", NORMAL_ROW_STYLE)
    append_style(doc, f"{target_sheet_id}!A{second_header_row + 1}:K{second_summary_row - 1}", NORMAL_ROW_STYLE)
    append_style(doc, f"{target_sheet_id}!A2:A{first_summary_row - 1}", DATE_CELL_STYLE)
    append_style(doc, f"{target_sheet_id}!A{second_header_row + 1}:A{second_summary_row - 1}", DATE_CELL_STYLE)
    append_style(doc, f"{target_sheet_id}!D2:E{first_summary_row}", NUMBER_STYLE)
    append_style(doc, f"{target_sheet_id}!D{second_header_row + 1}:E{second_summary_row}", NUMBER_STYLE)
    append_style(doc, f"{target_sheet_id}!F2:F{first_summary_row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!F{second_header_row + 1}:F{second_summary_row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!G2:K{first_summary_row}", NUMBER_STYLE)
    append_style(doc, f"{target_sheet_id}!G{second_header_row + 1}:K{second_summary_row}", NUMBER_STYLE)
    if day.day < days_in_month(day):
        set_rows_visible(doc, target_sheet_id, day.day + 2, first_summary_row - 1, False)
        set_rows_visible(doc, target_sheet_id, second_header_row + day.day + 1, second_summary_row - 1, False)
    set_rows_visible(doc, target_sheet_id, day.day + 1, day.day + 1, True)
    set_rows_visible(doc, target_sheet_id, second_header_row + day.day, second_header_row + day.day, True)
    set_rows_visible(doc, target_sheet_id, first_summary_row, first_summary_row, True)
    set_rows_visible(doc, target_sheet_id, second_summary_row, second_summary_row, True)


def safe_unmerge_cells(doc: FeishuDoc, range_ref: str) -> None:
    try:
        unmerge_cells(doc, range_ref)
    except FeishuError as exc:
        text = str(exc)
        if "merge" not in text.lower() and "合并" not in text and "拆分" not in text:
            raise


def qiqi_summary_row(row: int, title: str, start_row: int, end_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=SUM(D{start_row}:D{end_row})"),
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=SUM(F{start_row}:F{end_row})"),
        formula(f"=IFERROR(D{row}/F{row},0)"),
        formula(f"=SUM(H{start_row}:H{end_row})"),
        formula(f"=IFERROR(H{row}/F{row},0)"),
        formula(f"=IFERROR(H{row}/D{row},0)"),
        formula(f"=IFERROR(H{row}/E{row},0)"),
    ]


def qiqi_sheet_has_numeric_dates(doc: FeishuDoc, target_sheet_id: str, day: date) -> bool:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:A80",
        value_render_option="ToString",
        datetime_render_option="FormattedString",
    )
    values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    first_day_serial = str(excel_serial(day.replace(day=1)))
    last_day_serial = str(excel_serial(day.replace(day=days_in_month(day))))
    for row in values:
        value = str(row[0]).strip() if row and row[0] is not None else ""
        if value in {first_day_serial, last_day_serial}:
            return True
    return False


def qiqi_sheet_needs_rebuild(doc: FeishuDoc, target_sheet_id: str, day: date) -> bool:
    if find_qiqi_product_day_row(doc, target_sheet_id, day, QIQI_PRODUCTS[0][1]) is None:
        return True
    if qiqi_sheet_has_numeric_dates(doc, target_sheet_id, day):
        return True
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:K70",
        value_render_option="ToString",
        datetime_render_option="FormattedString",
    )
    values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    if values and len(values[0]) > 3 and str(values[0][3]).strip() == "渠道":
        return True
    first_last_day_row = days_in_month(day) + 1
    row = values[first_last_day_row - 1] if first_last_day_row <= len(values) else []
    product = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
    return product != QIQI_PRODUCTS[0][1]


def find_qiqi_product_day_row(doc: FeishuDoc, target_sheet_id: str, day: date, product_name: str) -> int | None:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:K240",
        value_render_option="ToString",
        datetime_render_option="FormattedString",
    )
    values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    day_text = f"{day.month}月{day.day}日"
    for index, row in enumerate(values, start=1):
        first = str(row[0]).strip() if len(row) > 0 and row[0] is not None else ""
        product = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
        if product == product_name and day_cell_matches(first, day, day_text):
            return index
    return None


def qiqi_daily_row(day: date, row: int, item: OceanMetrics, product_name: str) -> list[Any]:
    return [
        qiqi_text_date(day),
        product_name,
        "巨量-千川",
        sheet_number(item.cost),
        qiqi_cash_cost_formula(row, item.grant_cost),
        sheet_integer(item.orders),
        formula(f"=IFERROR(D{row}/F{row},0)"),
        sheet_number(item.gmv),
        formula(f"=IFERROR(H{row}/F{row},0)"),
        formula(f"=IFERROR(H{row}/D{row},0)"),
        formula(f"=IFERROR(H{row}/E{row},0)"),
    ]


def qiqi_text_date(day: date) -> dict[str, str]:
    return formula(f'=TEXT(DATE({day.year},{day.month},{day.day}),"m月d日")')


def qiqi_cash_cost_formula(row: int, grant_cost: Decimal) -> dict[str, str]:
    if grant_cost == 0:
        return formula(f"=(D{row})/1.01")
    return formula(f"=(D{row}-{formula_operand(grant_cost)})/1.01")


def ensure_ocean_month_sheet(doc: FeishuDoc, day: date) -> str:
    title = ocean_month_title(day)
    existing = find_sheet_by_title(doc, title)
    if existing:
        return sheet_id(existing)

    previous_day = day.replace(day=1) - timedelta(days=1)
    previous = find_sheet_by_title(doc, ocean_month_title(previous_day))
    if not previous:
        raise FeishuError(f"未找到上月巨量千川工作表：{ocean_month_title(previous_day)}")
    copied_id = copy_sheet(doc, sheet_id(previous), title)
    grid = (find_sheet_by_title(doc, title) or {}).get("gridProperties") or {}
    row_count = int(grid.get("row_count") or grid.get("rowCount") or 200)
    if row_count > 5:
        delete_dimension_rows(doc, copied_id, 6, row_count + 1)
    return copied_id


def ocean_month_title(day: date) -> str:
    return f"{day.year}-{day.month}月-{OCEAN_SHEET_SUFFIX}"


def find_day_header_row(doc: FeishuDoc, target_sheet_id: str, day: date) -> int | None:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:A220",
        value_render_option="ToString",
        datetime_render_option="FormattedString",
    )
    values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    day_text = f"{day.month}月{day.day}日"
    for index, row in enumerate(values, start=1):
        first = str(row[0]).strip() if row and row[0] is not None else ""
        if day_cell_matches(first, day, day_text):
            return max(1, index - 1)
    return None


def day_cell_matches(value: str, day: date, day_text: str) -> bool:
    if not value:
        return False
    if value == day_text:
        return True
    normalized = value.replace("-", "/")
    if normalized in {
        f"{day.year}/{day.month}/{day.day}",
        f"{day.year}/{day.month:02d}/{day.day:02d}",
        f"{day.year}/{day.month}/{day.day:02d}",
        f"{day.year}/{day.month:02d}/{day.day}",
    }:
        return True
    try:
        return int(float(value)) == excel_serial(day)
    except ValueError:
        return False


def next_append_row(doc: FeishuDoc, target_sheet_id: str) -> int:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:P220",
        value_render_option="ToString",
        datetime_render_option="FormattedString",
    )
    values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    last_non_empty = 0
    for index, row in enumerate(values, start=1):
        if any(value not in (None, "") for value in row):
            last_non_empty = index
    return max(1, last_non_empty + 1)


def ocean_day_rows(day: date, start_row: int, metrics: dict[str, OceanMetrics]) -> list[list[Any]]:
    first_data_row = start_row + 1
    last_data_row = start_row + 3
    summary_row = start_row + 4
    rows: list[list[Any]] = [HEADER_ROW]
    for offset, (report_name, product_name) in enumerate(OCEAN_PRODUCTS):
        row = first_data_row + offset
        item = metrics.get(report_name) or OceanMetrics(report_name, Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0"))
        rows.append([
            formula(f'=TEXT(DATE({day.year},{day.month},{day.day}),"m月d日")') if offset == 0 else None,
            product_name,
            "巨量",
            "千川-全域",
            sheet_number(item.cost),
            cash_cost_formula(row, item.grant_cost),
            sheet_integer(item.orders),
            formula(f"=IFERROR(E{row}/G{row},0)"),
            sheet_number(item.gmv),
            formula(f"=IFERROR(I{row}/G{row},0)"),
            formula(f"=IFERROR(I{row}/E{row},0)"),
            formula(f"=IFERROR(I{row}/F{row},0)"),
            0,
            0,
            formula(f"=IFERROR(M{row}/G{row},0)"),
            formula(f"=IFERROR((I{row}-N{row})/F{row},0)"),
        ])
    rows.append([
        "广州自营数据汇总",
        None,
        None,
        None,
        formula(f"=SUM(E{first_data_row}:E{last_data_row})"),
        formula(f"=SUM(F{first_data_row}:F{last_data_row})"),
        formula(f"=SUM(G{first_data_row}:G{last_data_row})"),
        formula(f"=E{summary_row}/G{summary_row}"),
        formula(f"=SUM(I{first_data_row}:I{last_data_row})"),
        formula(f"=I{summary_row}/G{summary_row}"),
        formula(f"=I{summary_row}/E{summary_row}"),
        formula(f"=I{summary_row}/F{summary_row}"),
        formula(f"=SUM(M{first_data_row}:M{last_data_row})"),
        formula(f"=SUM(N{first_data_row}:N{last_data_row})"),
        formula(f"=M{summary_row}/G{summary_row}"),
        formula(f"=IFERROR((I{summary_row}-N{summary_row})/F{summary_row},0)"),
    ])
    return rows


def excel_serial(day: date) -> int:
    return (day - date(1899, 12, 30)).days


def cash_cost_formula(row: int, grant_cost: Decimal) -> dict[str, str]:
    if grant_cost == 0:
        return formula(f"=(E{row})/1.01")
    return formula(f"=(E{row}-{formula_operand(grant_cost)})/1.01")


def formula_operand(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def sheet_number(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01")))


def sheet_integer(value: Decimal) -> int:
    return int(value)


def _metrics_by_name(items: list[dict[str, Any]]) -> dict[str, OceanMetrics]:
    metrics = {}
    for item in items:
        name = str(item.get("name") or "")
        metrics[name] = OceanMetrics(
            name=name,
            cost=_decimal(item.get("cost")),
            grant_cost=_decimal(item.get("grant_cost")),
            orders=_decimal(item.get("orders")),
            gmv=_decimal(item.get("gmv")),
            account=str(item.get("account") or "default"),
            cost_check_ok=bool(item.get("cost_check_ok", True)),
        )
    return metrics


def _decimal(value: Any) -> Decimal:
    if value in (None, ""):
        return Decimal("0")
    return Decimal(str(value).replace(",", ""))


def style_ocean_block(doc: FeishuDoc, target_sheet_id: str, start_row: int) -> None:
    header_row = start_row
    first_data_row = start_row + 1
    last_data_row = start_row + 3
    summary_row = start_row + 4
    safe_merge_cells(doc, f"{target_sheet_id}!A{first_data_row}:A{last_data_row}")
    safe_merge_cells(doc, f"{target_sheet_id}!A{summary_row}:D{summary_row}")
    append_style(doc, f"{target_sheet_id}!A{header_row}:P{header_row}", HEADER_STYLE)
    append_style(doc, f"{target_sheet_id}!L{header_row}:L{header_row}", ORANGE_HEADER_STYLE)
    append_style(doc, f"{target_sheet_id}!P{header_row}:P{header_row}", ORANGE_HEADER_STYLE)
    append_style(doc, f"{target_sheet_id}!A{first_data_row}:P{last_data_row}", NORMAL_ROW_STYLE)
    append_style(doc, f"{target_sheet_id}!A{first_data_row}:A{last_data_row}", DATE_CELL_STYLE)
    append_style(doc, f"{target_sheet_id}!A{summary_row}:P{summary_row}", SUMMARY_STYLE)
    append_style(doc, f"{target_sheet_id}!E{first_data_row}:F{summary_row}", NUMBER_STYLE)
    append_style(doc, f"{target_sheet_id}!G{first_data_row}:G{summary_row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!H{first_data_row}:L{summary_row}", NUMBER_STYLE)
    append_style(doc, f"{target_sheet_id}!M{first_data_row}:M{summary_row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!N{first_data_row}:N{summary_row}", NUMBER_STYLE)
    append_style(doc, f"{target_sheet_id}!O{first_data_row}:O{summary_row}", PERCENT_STYLE)
    append_style(doc, f"{target_sheet_id}!P{first_data_row}:P{summary_row}", NUMBER_STYLE)


def safe_merge_cells(doc: FeishuDoc, range_ref: str) -> None:
    try:
        merge_cells(doc, range_ref)
    except FeishuError as exc:
        text = str(exc)
        if "merge" not in text.lower() and "合并" not in text:
            raise
