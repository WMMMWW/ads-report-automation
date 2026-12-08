from __future__ import annotations

import calendar
import re
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from .feishu_sheets import (
    FEISHU_DOCS,
    FeishuDoc,
    FeishuError,
    copy_sheet,
    delete_dimension_rows,
    find_sheet_by_title,
    formula,
    get_values_payload,
    insert_dimension_rows,
    merge_cells,
    put_values,
    rename_sheet,
    set_rows_visible,
    sheet_metadata,
    unmerge_cells,
    append_style,
)
from .feishu_tencent_sync import (
    HEADER_STYLE,
    INTEGER_STYLE,
    NORMAL_ROW_STYLE,
    NUMBER_2_STYLE,
    SUMMARY_STYLE,
)


CID_DOC: FeishuDoc = FEISHU_DOCS["肠胃宁咽炎片"]
CID_PRODUCTS = ("肠胃宁", "咽炎片", "天麻胶囊", "葡萄糖酸钙")
TIAOJING_DOC: FeishuDoc = FEISHU_DOCS["调经膏"]

# The original CID workbook keeps the CID products in one sheet named like
# “11月腾讯”. 调经膏 has its own workbook and uses a plain month sheet. Keeping
# these targets separate prevents the new product from being written into the
# existing 肠胃宁/咽炎片 workbook by accident.
CID_TARGETS = (
    (CID_DOC, CID_PRODUCTS, "腾讯"),
    (TIAOJING_DOC, ("调经膏",), ""),
)
GENERIC_SHEET_TITLES = {"", "Sheet1", "Sheet 1", "工作表1", "工作表 1"}


def _text(value: Any) -> str:
    if isinstance(value, list):
        return "".join(_text(item) for item in value).strip()
    if isinstance(value, dict):
        return str(value.get("text") or value.get("value") or "").strip()
    return str(value or "").strip()


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(_text(value).replace(",", "").replace("%", "") or "0")
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _date_matches(value: Any, day: date) -> bool:
    return _text(value) in {
        f"{day.month}月{day.day}日",
        day.isoformat(),
        f"{day.year}/{day.month}/{day.day}",
        f"{day.year}/{day.month:02d}/{day.day:02d}",
    }


def _values(doc: FeishuDoc, target_sheet_id: str) -> list[list[Any]]:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:Z2000",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    return ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []


def _formula_values(doc: FeishuDoc, target_sheet_id: str) -> list[list[Any]]:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:O2000",
        value_render_option="Formula",
        datetime_render_option="FormattedString",
    )
    return ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []


def _header_map(rows: list[list[Any]], row_number: int) -> dict[str, int]:
    # Use the nearest header above the target row. Search the whole preceding
    # section because inserted summary rows can place a data row well below
    # its repeated daily table header.
    start = min(row_number - 2, len(rows) - 1)
    for index in range(start, -1, -1):
        row = rows[index]
        mapping = {_text(value): col for col, value in enumerate(row)}
        if "日期" in mapping and ("账户消耗" in mapping or "订单数" in mapping):
            return mapping
    raise FeishuError(f"未找到第 {row_number} 行对应的日报表头。")


def _find_row(rows: list[list[Any]], product: str, day: date) -> int | None:
    for index, row in enumerate(rows, start=1):
        if len(row) > 1 and _text(row[1]) == product and _date_matches(row[0] if row else "", day):
            return index
    return None


def _item(daily: dict[str, Any], product: str) -> dict[str, Any]:
    for item in daily.get("reports") or []:
        if item.get("name") == product:
            return item
    raise FeishuError(f"CID 日报结果中未找到标签：{product}。")


def _month_title(day: date, suffix: str) -> str:
    return f"{day.month}月{suffix}"


def _sheet_by_id(doc: FeishuDoc, target_sheet_id: str) -> dict[str, Any] | None:
    for sheet in sheet_metadata(doc):
        if str(sheet.get("sheet_id") or "") == target_sheet_id:
            return sheet
    return None


def _summary_values(row: int, start_row: int, end_row: int, day: date) -> list[Any]:
    return [
        f"{day.month}月数据汇总",
        None,
        None,
        formula(f"=SUM(D{start_row}:D{end_row})"),
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=SUM(F{start_row}:F{end_row})"),
        formula(f"=IFERROR(D{row}/F{row},0)"),
        formula(f"=SUM(H{start_row}:H{end_row})"),
        formula(f"=IFERROR(H{row}/F{row},0)"),
        formula(f"=IFERROR(H{row}/D{row},0)"),
        formula(f"=H{row}/(D{row}-E{row})"),
        formula(f"=SUM(L{start_row}:L{end_row})"),
        formula(f"=SUM(M{start_row}:M{end_row})"),
        formula(f"=IFERROR(L{row}/F{row},0)"),
        formula(f"=(H{row}-M{row})/(D{row}-E{row})"),
    ]


def _cid_daily_row(
    row: int,
    day: date,
    product: str,
    item: dict[str, Any],
) -> list[Any]:
    """Build a complete CID daily row, including the calculated columns."""
    cost = _decimal(item.get("cost"))
    orders = int(item.get("total_order_count", item.get("orders")) or 0)
    gmv = _decimal(item.get("payment_gmv") or item.get("gmv"))
    refund_count = int(item.get("refund_count") or 0)
    refund_gmv = _decimal(item.get("refund_gmv"))
    grant_cost = item.get("grant_cost")
    return [
        f"{day.month}月{day.day}日",
        product,
        "腾讯-拼多多",
        float(cost),
        float(_decimal(grant_cost)) if grant_cost is not None else None,
        orders,
        formula(f"=IFERROR(D{row}/F{row},0)"),
        float(gmv),
        formula(f"=IFERROR(H{row}/F{row},0)"),
        formula(f"=IFERROR(H{row}/D{row},0)"),
        formula(f"=H{row}/(D{row}-E{row})"),
        refund_count,
        float(refund_gmv),
        formula(f"=IFERROR(L{row}/F{row},0)"),
        formula(f"=(H{row}-M{row})/(D{row}-E{row})"),
    ]


def _section_ranges(rows: list[list[Any]]) -> list[tuple[int, int, int, str]]:
    """Return (data_start, data_end, summary_row, product) for CID blocks."""
    sections: list[tuple[int, int, int, str]] = []
    for index, row in enumerate(rows):
        if index + 2 >= len(rows):
            continue
        header = rows[index + 1]
        first_data = rows[index + 2]
        if _text(header[0] if header else "") != "日期":
            continue
        summary_index = next(
            (i for i in range(index + 2, len(rows)) if "数据汇总" in _text(rows[i][0] if rows[i] else "")),
            None,
        )
        if summary_index is None:
            continue
        # A partially repaired cross-month block can have stale labels at its
        # top. Use the dominant product label in the block so a new-month
        # tail is inserted into the correct section.
        products = [
            _text(rows[i][1] if len(rows[i]) > 1 else "")
            for i in range(index + 2, summary_index)
            if _text(rows[i][1] if len(rows[i]) > 1 else "")
        ]
        product = Counter(products).most_common(1)[0][0] if products else ""
        if not product:
            continue
        sections.append((index + 3, summary_index, summary_index + 1, product))
    return sections


CID_PERCENT_STYLE = {
    "formatter": "0.00%",
    "hAlign": 1,
    "vAlign": 1,
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}


def _style_cid_daily_row(doc: FeishuDoc, sheet_id: str, row: int) -> None:
    append_style(doc, f"{sheet_id}!A{row}:O{row}", NORMAL_ROW_STYLE)
    append_style(doc, f"{sheet_id}!D{row}:E{row}", NUMBER_2_STYLE)
    append_style(doc, f"{sheet_id}!F{row}:F{row}", INTEGER_STYLE)
    append_style(doc, f"{sheet_id}!G{row}:K{row}", NUMBER_2_STYLE)
    append_style(doc, f"{sheet_id}!L{row}:L{row}", INTEGER_STYLE)
    append_style(doc, f"{sheet_id}!M{row}:M{row}", NUMBER_2_STYLE)
    append_style(doc, f"{sheet_id}!N{row}:N{row}", CID_PERCENT_STYLE)
    append_style(doc, f"{sheet_id}!O{row}:O{row}", NUMBER_2_STYLE)


def _style_cid_summary_row(doc: FeishuDoc, sheet_id: str, row: int) -> None:
    merge_cells(doc, f"{sheet_id}!A{row}:C{row}")
    _format_cid_summary_cells(doc, sheet_id, row)


def _format_cid_summary_cells(doc: FeishuDoc, sheet_id: str, row: int) -> None:
    append_style(doc, f"{sheet_id}!A{row}:O{row}", SUMMARY_STYLE)
    append_style(doc, f"{sheet_id}!D{row}:E{row}", NUMBER_2_STYLE)
    append_style(doc, f"{sheet_id}!F{row}:F{row}", INTEGER_STYLE)
    append_style(doc, f"{sheet_id}!G{row}:K{row}", NUMBER_2_STYLE)
    append_style(doc, f"{sheet_id}!L{row}:L{row}", INTEGER_STYLE)
    append_style(doc, f"{sheet_id}!M{row}:M{row}", NUMBER_2_STYLE)
    append_style(doc, f"{sheet_id}!N{row}:N{row}", CID_PERCENT_STYLE)
    append_style(doc, f"{sheet_id}!O{row}:O{row}", NUMBER_2_STYLE)


def _reset_copied_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    target_day: date,
) -> None:
    """Turn a copied CID sheet into a clean new-month template.

    The copied sheet keeps its styles and formulas. Only the date/product
    labels and input columns are reset, so the next month cannot inherit the
    previous month's order or spend values.
    """
    rows = _formula_values(doc, target_sheet_id)
    # A month-start tail belongs to the source month's view, not to the new
    # month's template. Remove such rows from a copied sheet before rebuilding
    # its daily blocks, otherwise a second rollover can duplicate day 1.
    for _data_start, _data_end, summary_row, product in reversed(_section_ranges(rows)):
        tail_row = rows[summary_row] if summary_row < len(rows) else []
        following = rows[summary_row + 1] if summary_row + 1 < len(rows) else []
        tail_date = _text(tail_row[0] if tail_row else "")
        has_date = re.fullmatch(r"\d{1,2}月\d{1,2}日", tail_date) is not None
        tail_product = _text(tail_row[1] if len(tail_row) > 1 else "")
        following_text = _text(following[0] if following else "")
        if has_date and tail_product == product and "数据汇总" in following_text:
            delete_dimension_rows(doc, target_sheet_id, summary_row, summary_row + 2)
            rows = _formula_values(doc, target_sheet_id)

    section_count = len(_section_ranges(rows))
    day_count = calendar.monthrange(target_day.year, target_day.month)[1]
    for section_index in range(section_count):
        # Re-read after every dimension change because later sections move.
        rows = _formula_values(doc, target_sheet_id)
        sections = _section_ranges(rows)
        if section_index >= len(sections):
            continue
        data_start, data_end, summary_row, product = sections[section_index]
        existing_day_count = data_end - data_start + 1
        if existing_day_count < day_count:
            insert_dimension_rows(
                doc,
                target_sheet_id,
                summary_row - 1,
                summary_row - 1 + (day_count - existing_day_count),
                inherit_style="BEFORE",
            )
        elif existing_day_count > day_count:
            delete_dimension_rows(
                doc,
                target_sheet_id,
                data_start + day_count - 1,
                data_end,
            )
        rows = _formula_values(doc, target_sheet_id)
        data_start, _data_end, summary_row, product = _section_ranges(rows)[section_index]
        zero_item = {
            "cost": 0,
            "total_order_count": 0,
            "payment_gmv": 0,
            "refund_count": 0,
            "refund_gmv": 0,
        }
        put_values(
            doc,
            f"{target_sheet_id}!A{data_start}:O{data_start + day_count - 1}",
            [
                _cid_daily_row(
                    data_start + day_number - 1,
                    target_day.replace(day=day_number),
                    product,
                    zero_item,
                )
                for day_number in range(1, day_count + 1)
            ],
        )
        put_values(
            doc,
            f"{target_sheet_id}!A{summary_row}:O{summary_row}",
            [_summary_values(summary_row, data_start, data_start + day_count - 1, target_day)],
        )
        if day_count > target_day.day:
            set_rows_visible(doc, target_sheet_id, data_start + target_day.day - 1, data_start + day_count - 1, False)
        set_rows_visible(doc, target_sheet_id, data_start - 1, data_start + target_day.day - 1, True)


def _ensure_sheet(
    doc: FeishuDoc,
    configured_sheet_id: str,
    target_day: date,
    suffix: str,
) -> str:
    title = _month_title(target_day, suffix)
    existing = find_sheet_by_title(doc, title)
    if existing:
        return str(existing.get("sheet_id") or "")

    configured = _sheet_by_id(doc, configured_sheet_id)
    if configured and str(configured.get("title") or "").strip() in GENERIC_SHEET_TITLES:
        rename_sheet(doc, configured_sheet_id, title)
        return configured_sheet_id

    previous_day = target_day.replace(day=1) - timedelta(days=1)
    previous = find_sheet_by_title(doc, _month_title(previous_day, suffix))
    if previous:
        copied_id = copy_sheet(doc, str(previous.get("sheet_id") or ""), title)
        _reset_copied_month_sheet(doc, copied_id, target_day)
        return copied_id

    if configured_sheet_id:
        return configured_sheet_id
    raise FeishuError(f"未找到 CID 工作表：{title}")


def _ensure_tiaojing_sheet(
    doc: FeishuDoc,
    configured_sheet_id: str,
    target_day: date,
) -> str:
    """Create the current month tab from the previous month when needed."""
    current = find_sheet_by_title(doc, _month_title(target_day, ""))
    if current and current.get("sheet_id"):
        return str(current["sheet_id"])

    previous_day = target_day.replace(day=1) - timedelta(days=1)
    previous = find_sheet_by_title(doc, _month_title(previous_day, ""))
    if previous and previous.get("sheet_id"):
        new_sheet_id = copy_sheet(doc, str(previous["sheet_id"]), _month_title(target_day, ""))
        _reset_tiaojing_month_sheet(doc, new_sheet_id, target_day)
        return new_sheet_id

    return _ensure_sheet(doc, configured_sheet_id, target_day, "")


def _reset_tiaojing_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    target_day: date,
) -> None:
    """Rebuild a copied 调经膏 month tab, dropping old-month and tail rows."""
    rows = _formula_values(doc, target_sheet_id)
    header_row = next(
        (
            row_number
            for row_number, row in enumerate(rows, start=1)
            if "日期" in {_text(value) for value in row}
            and "产品" in {_text(value) for value in row}
        ),
        None,
    )
    if header_row is None:
        raise FeishuError(f"复制调经膏工作表后未找到表头：{target_sheet_id}")

    data_start = header_row + 1
    summary_row = next(
        (
            row_number
            for row_number, row in enumerate(rows, start=1)
            if row_number >= data_start and "数据汇总" in _text(row[0] if row else "")
        ),
        None,
    )
    if summary_row is None:
        raise FeishuError(f"复制调经膏工作表后未找到月汇总行：{target_sheet_id}")

    day_count = calendar.monthrange(target_day.year, target_day.month)[1]
    existing_day_count = summary_row - data_start
    if existing_day_count < day_count:
        insert_dimension_rows(
            doc,
            target_sheet_id,
            summary_row - 1,
            summary_row - 1 + (day_count - existing_day_count),
            inherit_style="BEFORE",
        )
    elif existing_day_count > day_count:
        delete_dimension_rows(
            doc,
            target_sheet_id,
            data_start - 1 + day_count,
            summary_row - 1,
        )

    summary_row = data_start + day_count
    rows = _formula_values(doc, target_sheet_id)
    last_used_row = max(
        (row_number for row_number, row in enumerate(rows, start=1) if any(_text(value) for value in row)),
        default=summary_row,
    )
    if last_used_row > summary_row:
        delete_dimension_rows(doc, target_sheet_id, summary_row, last_used_row)

    zero_item = {
        "cost": 0,
        "total_order_count": 0,
        "payment_gmv": 0,
        "refund_count": 0,
        "refund_gmv": 0,
    }
    put_values(
        doc,
        f"{target_sheet_id}!A{data_start}:O{data_start + day_count - 1}",
        [
            _tiaojing_daily_row(
                data_start + day_number - 1,
                target_day.replace(day=day_number),
                zero_item,
            )
            for day_number in range(1, day_count + 1)
        ],
    )
    put_values(
        doc,
        f"{target_sheet_id}!A{summary_row}:O{summary_row}",
        [_summary_values(summary_row, data_start, data_start + day_count - 1, target_day)],
    )
    _format_cid_summary_cells(doc, target_sheet_id, summary_row)
    if target_day.day < day_count:
        set_rows_visible(doc, target_sheet_id, data_start + target_day.day - 1, data_start + day_count - 1, False)
    set_rows_visible(doc, target_sheet_id, data_start - 1, data_start + target_day.day - 1, True)


def _ensure_row(
    doc: FeishuDoc,
    sheet_id: str,
    rows: list[list[Any]],
    product: str,
    day: date,
) -> tuple[list[list[Any]], int, bool]:
    row_number = _find_row(rows, product, day)
    if row_number:
        return rows, row_number, False
    section = next(
        (section for section in _section_ranges(rows) if section[3] == product),
        None,
    )
    if section is None:
        raise FeishuError(f"飞书表中未找到 {product} 的汇总行，无法补充 {day.isoformat()}。")
    summary_row = section[2]
    # Feishu dimension indexes are zero-based and end-exclusive. Inserting at
    # the summary row keeps the summary at the bottom and inherits the data
    # row style from the preceding day.
    insert_dimension_rows(doc, sheet_id, summary_row - 1, summary_row, inherit_style="BEFORE")
    return _values(doc, sheet_id), summary_row, True


def _write_item(
    doc: FeishuDoc,
    sheet_id: str,
    rows: list[list[Any]],
    product: str,
    day: date,
    item: dict[str, Any],
    run_date: date,
) -> tuple[list[list[Any]], dict[str, Any]]:
    rows, row_number, inserted = _ensure_row(doc, sheet_id, rows, product, day)
    # A newly inserted row has to be a complete daily row. Writing only the
    # raw metrics leaves blank labels and breaks the summary range on later
    # syncs.
    if inserted:
        put_values(
            doc,
            f"{sheet_id}!A{row_number}:O{row_number}",
            [_cid_daily_row(row_number, day, product, item)],
        )
    else:
        put_values(
            doc,
            f"{sheet_id}!A{row_number}:C{row_number}",
            [[f"{day.month}月{day.day}日", product, "腾讯-拼多多"]],
        )
    headers = _header_map(rows, row_number)
    total_orders = item.get("total_order_count", item.get("orders"))
    updates: dict[str, Any] = {
        "账户消耗": float(_decimal(item.get("cost"))),
        "订单数": int(total_orders or 0),
        "前端GMV": float(_decimal(item.get("payment_gmv") or item.get("gmv"))),
        "当日退货数": int(item.get("refund_count") or 0),
        "当日退货GMV": float(_decimal(item.get("refund_gmv"))),
    }
    if item.get("grant_cost") is not None:
        updates["赠款消耗"] = float(_decimal(item.get("grant_cost")))
    changed: list[str] = []
    for header, value in updates.items():
        column = headers.get(header)
        if column is None:
            continue
        number = column + 1
        column_letter = ""
        while number:
            number, remainder = divmod(number - 1, 26)
            column_letter = chr(65 + remainder) + column_letter
        put_values(doc, f"{sheet_id}!{column_letter}{row_number}:{column_letter}{row_number}", [[value]])
        changed.append(header)
    if day == run_date:
        set_rows_visible(doc, sheet_id, row_number - 1, row_number, True)
    return _values(doc, sheet_id), {"date": day.isoformat(), "product": product, "row": row_number, "fields": changed}


def _refresh_summaries(doc: FeishuDoc, sheet_id: str, day: date) -> None:
    rows = _formula_values(doc, sheet_id)
    for data_start, data_end, summary_row, _product in _section_ranges(rows):
        put_values(
            doc,
            f"{sheet_id}!A{summary_row}:O{summary_row}",
            [_summary_values(summary_row, data_start, data_end, day)],
        )


def _write_tail_summary(
    doc: FeishuDoc,
    sheet_id: str,
    row: int,
    values: list[Any],
) -> None:
    # Tail summaries have A:C merged. Update the title and formula columns
    # separately so repeated syncs never try to write into merged cells.
    put_values(doc, f"{sheet_id}!A{row}:A{row}", [[values[0]]])
    put_values(doc, f"{sheet_id}!D{row}:O{row}", [values[3:15]])


def _append_cid_previous_month_tails(
    doc: FeishuDoc,
    suffix: str,
    target_day: date,
    items: dict[str, dict[str, Any]],
) -> None:
    """Append the first day of a new month below each previous-month summary."""
    previous_day = target_day.replace(day=1) - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, _month_title(previous_day, suffix))
    if not previous_sheet:
        return
    sheet_id = str(previous_sheet.get("sheet_id") or "")
    if not sheet_id:
        return

    for product, item in items.items():
        rows = _values(doc, sheet_id)
        section = next((section for section in _section_ranges(rows) if section[3] == product), None)
        if section is None:
            continue
        existing_daily = _find_row(rows, product, target_day)
        if existing_daily:
            daily_row = existing_daily
            next_summary = daily_row + 1
            summary_values = rows[next_summary - 1] if next_summary - 1 < len(rows) else []
            if "数据汇总" not in _text(summary_values[0] if summary_values else ""):
                insert_dimension_rows(doc, sheet_id, daily_row, daily_row + 1, inherit_style="AFTER")
                next_summary = daily_row + 1
                _style_cid_summary_row(doc, sheet_id, next_summary)
        else:
            previous_summary = section[2]
            insert_dimension_rows(
                doc,
                sheet_id,
                previous_summary,
                previous_summary + 2,
                inherit_style="AFTER",
            )
            daily_row = previous_summary + 1
            next_summary = previous_summary + 2
            _style_cid_summary_row(doc, sheet_id, next_summary)
            _style_cid_daily_row(doc, sheet_id, daily_row)

        put_values(
            doc,
            f"{sheet_id}!A{daily_row}:O{daily_row}",
            [_cid_daily_row(daily_row, target_day, product, item)],
        )
        _write_tail_summary(
            doc,
            sheet_id,
            next_summary,
            _summary_values(next_summary, daily_row, daily_row, target_day),
        )
        set_rows_visible(doc, sheet_id, daily_row - 1, next_summary, True)


def _append_tiaojing_previous_month_tail(
    doc: FeishuDoc,
    target_day: date,
    item: dict[str, Any],
) -> None:
    previous_day = target_day.replace(day=1) - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, _month_title(previous_day, ""))
    if not previous_sheet:
        return
    sheet_id = str(previous_sheet.get("sheet_id") or "")
    if not sheet_id:
        return

    rows = _values(doc, sheet_id)
    remove_rows = []
    for row_number, row in enumerate(rows, start=1):
        first = _text(row[0] if row else "")
        parsed_day = _tiaojing_day_from_cell(first, target_day.year)
        is_later_month_day = (
            parsed_day is not None
            and parsed_day.month == target_day.month
            and parsed_day.day > target_day.day
            and _text(row[1] if len(row) > 1 else "") == "调经膏"
        )
        is_duplicate_month_summary = first == f"{target_day.month}月数据汇总"
        if is_later_month_day or is_duplicate_month_summary:
            remove_rows.append(row_number)

    if remove_rows:
        ranges: list[tuple[int, int]] = []
        start = end = remove_rows[0]
        for row_number in remove_rows[1:]:
            if row_number == end + 1:
                end = row_number
            else:
                ranges.append((start, end))
                start = end = row_number
        ranges.append((start, end))
        for start_row, end_row in reversed(ranges):
            delete_dimension_rows(doc, sheet_id, start_row - 1, end_row)
        rows = _values(doc, sheet_id)

    daily_row = _find_row(rows, "调经膏", target_day)
    if daily_row:
        next_summary = daily_row + 1
        summary_row_values = rows[next_summary - 1] if next_summary - 1 < len(rows) else []
        if "数据汇总" not in _text(summary_row_values[0] if summary_row_values else ""):
            insert_dimension_rows(doc, sheet_id, daily_row, daily_row + 1, inherit_style="AFTER")
            next_summary = daily_row + 1
            _style_cid_summary_row(doc, sheet_id, next_summary)
        rows, _ = _write_tiaojing_item(doc, sheet_id, rows, target_day, item, target_day)
    else:
        summaries = _tiaojing_summary_rows(rows, target_day.year)
        if not summaries:
            return
        previous_summary = summaries[-1][2]
        insert_dimension_rows(doc, sheet_id, previous_summary, previous_summary + 2, inherit_style="AFTER")
        daily_row = previous_summary + 1
        next_summary = previous_summary + 2
        put_values(doc, f"{sheet_id}!A{daily_row}:O{daily_row}", [_tiaojing_daily_row(daily_row, target_day, item)])
        _style_cid_daily_row(doc, sheet_id, daily_row)
        _style_cid_summary_row(doc, sheet_id, next_summary)

    # Refresh the one-day summary after an idempotent update as well.
    _write_tail_summary(
        doc,
        sheet_id,
        daily_row + 1,
        _summary_values(daily_row + 1, daily_row, daily_row, target_day),
    )
    set_rows_visible(doc, sheet_id, daily_row - 1, daily_row + 1, True)


def _tiaojing_day_from_cell(value: Any, year: int) -> date | None:
    text = _text(value)
    match = re.search(r"(\d{1,2})月(\d{1,2})日", text)
    if not match:
        return None
    try:
        return date(year, int(match.group(1)), int(match.group(2)))
    except ValueError:
        return None


def _tiaojing_daily_row(
    row: int,
    day: date,
    item: dict[str, Any],
) -> list[Any]:
    cost = _decimal(item.get("cost"))
    orders = int(item.get("total_order_count", item.get("orders")) or 0)
    gmv = _decimal(item.get("payment_gmv") or item.get("gmv"))
    refund_count = int(item.get("refund_count") or 0)
    refund_gmv = _decimal(item.get("refund_gmv"))
    grant_cost = item.get("grant_cost")
    return [
        f"{day.month}月{day.day}日",
        "调经膏",
        "腾讯-拼多多",
        float(cost),
        float(_decimal(grant_cost)) if grant_cost is not None else None,
        orders,
        formula(f"=IFERROR(D{row}/F{row},0)"),
        float(gmv),
        formula(f"=IFERROR(H{row}/F{row},0)"),
        formula(f"=IFERROR(H{row}/D{row},0)"),
        formula(f"=H{row}/(D{row}-E{row})"),
        refund_count,
        float(refund_gmv),
        formula(f"=IFERROR(L{row}/F{row},0)"),
        formula(f"=(H{row}-M{row})/(D{row}-E{row})"),
    ]


def _tiaojing_summary_rows(rows: list[list[Any]], year: int) -> list[tuple[int, int, int, date]]:
    """Find each调经膏 summary and the dated rows immediately above it."""
    summaries: list[tuple[int, int, int, date]] = []
    section_start = 3
    for row_number, row in enumerate(rows, start=1):
        if "数据汇总" not in _text(row[0] if row else ""):
            continue
        dated = []
        for candidate in range(section_start, row_number):
            if candidate - 1 >= len(rows):
                continue
            parsed = _tiaojing_day_from_cell(rows[candidate - 1][0] if rows[candidate - 1] else "", year)
            if parsed:
                dated.append((candidate, parsed))
        if dated:
            summaries.append((min(item[0] for item in dated), max(item[0] for item in dated), row_number, max(item[1] for item in dated)))
        section_start = row_number + 1
    return summaries


def _refresh_tiaojing_summaries(doc: FeishuDoc, sheet_id: str, year: int) -> None:
    rows = _formula_values(doc, sheet_id)
    for start_row, end_row, summary_row, summary_day in _tiaojing_summary_rows(rows, year):
        put_values(
            doc,
            f"{sheet_id}!A{summary_row}:O{summary_row}",
            [_summary_values(summary_row, start_row, end_row, summary_day)],
        )
        _format_cid_summary_cells(doc, sheet_id, summary_row)


def _write_tiaojing_item(
    doc: FeishuDoc,
    sheet_id: str,
    rows: list[list[Any]],
    day: date,
    item: dict[str, Any],
    run_date: date,
) -> tuple[list[list[Any]], dict[str, Any]]:
    existing = _find_row(rows, "调经膏", day)
    if existing:
        row_number = existing
        values = _values(doc, sheet_id)
        # Preserve the user's existing formulas for an existing row, while
        # explicitly restoring the identifying cells and raw input metrics.
        put_values(doc, f"{sheet_id}!A{row_number}:C{row_number}", [[f"{day.month}月{day.day}日", "调经膏", "腾讯-拼多多"]])
        headers = _header_map(values, row_number)
        updates = {
            "账户消耗": float(_decimal(item.get("cost"))),
            "订单数": int(item.get("total_order_count", item.get("orders")) or 0),
            "前端GMV": float(_decimal(item.get("payment_gmv") or item.get("gmv"))),
            "当日退货数": int(item.get("refund_count") or 0),
            "当日退货GMV": float(_decimal(item.get("refund_gmv"))),
        }
        if item.get("grant_cost") is not None:
            updates["赠款消耗"] = float(_decimal(item.get("grant_cost")))
        for header, value in updates.items():
            column = headers.get(header)
            if column is None:
                continue
            number = column + 1
            letter = ""
            while number:
                number, remainder = divmod(number - 1, 26)
                letter = chr(65 + remainder) + letter
            put_values(doc, f"{sheet_id}!{letter}{row_number}:{letter}{row_number}", [[value]])
        if day == run_date:
            set_rows_visible(doc, sheet_id, row_number, row_number, True)
        return _values(doc, sheet_id), {"date": day.isoformat(), "product": "调经膏", "row": row_number}

    summary_rows = [item[2] for item in _tiaojing_summary_rows(rows, day.year)]
    if not summary_rows:
        raise FeishuError(f"飞书表中未找到调经膏的汇总行，无法补充 {day.isoformat()}。")

    current_month_rows = [
        index
        for index, row in enumerate(rows, start=1)
        if _tiaojing_day_from_cell(row[0] if row else "", day.year) and _tiaojing_day_from_cell(row[0] if row else "", day.year).month == day.month
    ]
    if day.day == 1 and not current_month_rows:
        # Month rollover: keep the previous summary first, then append the
        # first day and a new current-month summary beneath it.
        previous_summary = summary_rows[-1]
        insert_dimension_rows(doc, sheet_id, previous_summary, previous_summary + 2, inherit_style="AFTER")
        rows = _values(doc, sheet_id)
        row_number = previous_summary + 1
        current_summary = previous_summary + 2
        unmerge_cells(doc, f"{sheet_id}!A{current_summary}:D{current_summary}")
        put_values(doc, f"{sheet_id}!A{row_number}:O{row_number}", [_tiaojing_daily_row(row_number, day, item)])
        put_values(doc, f"{sheet_id}!A{current_summary}:O{current_summary}", [_summary_values(current_summary, row_number, row_number, day)])
        if day == run_date:
            set_rows_visible(doc, sheet_id, row_number, row_number, True)
            set_rows_visible(doc, sheet_id, current_summary, current_summary, True)
        return _values(doc, sheet_id), {"date": day.isoformat(), "product": "调经膏", "row": row_number, "rollover": True}

    # Later days are inserted immediately before the current-month summary.
    current_summary = summary_rows[-1]
    insert_dimension_rows(doc, sheet_id, current_summary - 1, current_summary, inherit_style="BEFORE")
    row_number = current_summary
    rows = _values(doc, sheet_id)
    put_values(doc, f"{sheet_id}!A{row_number}:O{row_number}", [_tiaojing_daily_row(row_number, day, item)])
    put_values(doc, f"{sheet_id}!A{row_number + 1}:O{row_number + 1}", [_summary_values(row_number + 1, row_number, row_number, day)])
    return _values(doc, sheet_id), {"date": day.isoformat(), "product": "调经膏", "row": row_number}


def sync_cid_report_to_feishu(report: dict[str, Any], *, run_date: date) -> dict[str, Any]:
    written: list[dict[str, Any]] = []
    target_results: list[dict[str, Any]] = []
    for doc, products, suffix in CID_TARGETS:
        sheets_by_date: dict[date, str] = {}
        touched_sheets: dict[str, date] = {}
        target_written: list[dict[str, Any]] = []
        for daily in report.get("daily_results") or []:
            day = date.fromisoformat(str(daily["date"]))
            if day > run_date:
                continue
            sheet_id = sheets_by_date.get(day)
            if sheet_id is None:
                if products == ("调经膏",):
                    sheet_id = _ensure_tiaojing_sheet(doc, doc.sheet_id, day)
                else:
                    sheet_id = _ensure_sheet(doc, doc.sheet_id, day, suffix)
                sheets_by_date[day] = sheet_id
            rows = _values(doc, sheet_id)
            touched_sheets[sheet_id] = max(day, touched_sheets.get(sheet_id, day))
            for product in products:
                item = _item(daily, product)
                if product == "调经膏":
                    rows, result = _write_tiaojing_item(
                        doc,
                        sheet_id,
                        rows,
                        day,
                        item,
                        run_date,
                    )
                    target_written.append(result)
                    written.append({"doc": doc.name, "sheet_id": sheet_id, **result})
                    continue
                rows, result = _write_item(doc, sheet_id, rows, product, day, item, run_date)
                target_written.append(result)
                written.append({"doc": doc.name, "sheet_id": sheet_id, **result})
        for sheet_id, latest_day in touched_sheets.items():
            if products == ("调经膏",):
                _refresh_tiaojing_summaries(doc, sheet_id, latest_day.year)
            else:
                _refresh_summaries(doc, sheet_id, latest_day)

        rollover_day = run_date.replace(day=1)
        rollover_daily = next(
            (
                daily
                for daily in report.get("daily_results") or []
                if date.fromisoformat(str(daily["date"])) == rollover_day
            ),
            None,
        )
        if rollover_daily:
            rollover_items = {product: _item(rollover_daily, product) for product in products}
            if products == CID_PRODUCTS:
                _append_cid_previous_month_tails(doc, suffix, rollover_day, rollover_items)
            elif products == ("调经膏",):
                _append_tiaojing_previous_month_tail(doc, rollover_day, rollover_items["调经膏"])

        current_sheet_id = sheets_by_date.get(run_date)
        if current_sheet_id is None:
            current_sheet_id = _ensure_sheet(doc, doc.sheet_id, run_date, suffix)
        target_results.append({"doc": doc.name, "sheet_id": current_sheet_id, "written": target_written})
    return {"ok": True, "written": written, "targets": target_results}
