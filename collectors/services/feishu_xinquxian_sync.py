from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from django.utils import timezone

from .feishu_sheets import (
    FEISHU_DOCS,
    FeishuDoc,
    FeishuError,
    append_style,
    find_sheet_by_title,
    get_values_payload,
    insert_dimension_rows,
    merge_cells,
    put_values,
    set_rows_visible,
    sheet_id,
)
from .feishu_tencent_sync import (
    INTEGER_STYLE,
    NORMAL_ROW_STYLE,
    NUMBER_2_STYLE,
    SUMMARY_STYLE,
    formula_value_from_template,
)


XINQUXIAN_DOC: FeishuDoc = FEISHU_DOCS["新曲线"]
XINQUXIAN_SPECS = (
    {"search_tag": "新曲线", "section_title": "新曲线-腾讯汇总"},
    {"search_tag": "-通", "section_title": "新曲线-腾讯非视频号"},
)
XINQUXIAN_SECTION_TITLES = tuple(
    spec["section_title"] for spec in XINQUXIAN_SPECS
) + ("新曲线-腾讯JDS", "新曲线-腾讯视频号")


def _cell_text(value: Any) -> str:
    if isinstance(value, list):
        return "".join(_cell_text(item) for item in value).strip()
    if isinstance(value, dict):
        return str(value.get("text") or value.get("value") or "").strip()
    return str(value or "").strip()


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(_cell_text(value).replace(",", "").replace("%", "") or "0")
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _month_sheet_title(day: date) -> str:
    return f"{day.year % 100:02d}年{day.month}月"


def _date_matches(value: Any, day: date) -> bool:
    text = _cell_text(value)
    return text in {
        f"{day.month}月{day.day}日",
        day.isoformat(),
        f"{day.year}/{day.month}/{day.day}",
        f"{day.year}/{day.month:02d}/{day.day:02d}",
    }


def _sheet_values(doc: FeishuDoc, target_sheet_id: str) -> list[list[Any]]:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:P2000",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    return ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []


def _section_start_rows(rows: list[list[Any]]) -> dict[str, int]:
    starts: dict[str, int] = {}
    wanted = set(XINQUXIAN_SECTION_TITLES)
    for index, row in enumerate(rows, start=1):
        title = _cell_text(row[0] if row else "")
        if title in wanted:
            starts[title] = index
    return starts


def _find_date_row(rows: list[list[Any]], section_start: int, section_end: int, day: date) -> int:
    for row_number in range(section_start + 1, section_end + 1):
        row = rows[row_number - 1] if row_number - 1 < len(rows) else []
        if row and _date_matches(row[0], day):
            return row_number
    raise FeishuError(f"新曲线分段 {section_start} 行后未找到日期 {day.isoformat()}。")


def _section_end(starts: dict[str, int], title: str, row_count: int) -> int:
    current = starts[title]
    following = [row for row in starts.values() if row > current]
    return (min(following) - 1) if following else row_count


def _summary_row(rows: list[list[Any]], section_start: int, row_count: int) -> int:
    """Return the first section summary row using the displayed cell text."""
    for row_number in range(section_start + 1, row_count + 1):
        row = rows[row_number - 1] if row_number - 1 < len(rows) else []
        if "数据汇总" in " ".join(_cell_text(value) for value in row):
            return row_number
    raise FeishuError(f"新曲线分段 {section_start} 行后未找到数据汇总行。")


def _date_row_before_summary(
    rows: list[list[Any]], section_start: int, summary_row: int, day: date
) -> int | None:
    for row_number in range(section_start + 1, summary_row):
        row = rows[row_number - 1] if row_number - 1 < len(rows) else []
        if row and _date_matches(row[0], day):
            return row_number
    return None


def _date_row_after_summary(
    rows: list[list[Any]], summary_row: int, day: date, section_title: str
) -> int | None:
    """Find a month-start row already appended below the prior summary."""
    expected_product = {
        "新曲线-腾讯JDS": "腾讯-JDS",
        "新曲线-腾讯视频号": "视频号",
        "新曲线-腾讯非视频号": "非视频号",
        "新曲线-腾讯汇总": "腾讯",
    }.get(section_title, "")
    for row_number in range(summary_row + 1, min(len(rows), summary_row + 40) + 1):
        row = rows[row_number - 1] if row_number - 1 < len(rows) else []
        if (
            row
            and _date_matches(row[0], day)
            and (not expected_product or _cell_text(row[1] if len(row) > 1 else "") == expected_product)
        ):
            return row_number
    return None


def _last_date_row_before_summary(
    rows: list[list[Any]], section_start: int, summary_row: int
) -> int:
    for row_number in range(summary_row - 1, section_start, -1):
        row = rows[row_number - 1] if row_number - 1 < len(rows) else []
        if row and _cell_text(row[0]):
            return row_number
    raise FeishuError(f"新曲线分段 {section_start} 行后未找到上一日数据行。")


def _next_month_row_values(
    doc: FeishuDoc,
    target_sheet_id: str,
    source_row: int,
    target_row: int,
    day: date,
    overrides: dict[str, Any] | None = None,
) -> list[Any]:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A{source_row}:P{source_row}",
        value_render_option="Formula",
        datetime_render_option="FormattedString",
    )
    source_values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    template = list(source_values[0]) if source_values else []
    if len(template) < 16:
        template.extend([None] * (16 - len(template)))
    values = [formula_value_from_template(value, target_row - source_row) for value in template[:16]]
    values[0] = f"{day.month}月{day.day}日"
    values[1] = values[1] or "腾讯"
    values[2] = values[2] or "聚好麦"
    defaults = {"cost": 0, "total_orders": 0, "paid_orders": 0, "paid_gmv": 0, "refund_orders": 0, "refund_gmv": 0}
    defaults.update(overrides or {})
    values[3] = defaults["cost"]
    values[5] = defaults["total_orders"]
    values[6] = defaults["paid_orders"]
    values[10] = defaults["paid_gmv"]
    values[14] = defaults["refund_orders"]
    values[15] = defaults["refund_gmv"]
    return values


def _style_xinquxian_daily_row(doc: FeishuDoc, target_sheet_id: str, row: int) -> None:
    append_style(doc, f"{target_sheet_id}!A{row}:P{row}", NORMAL_ROW_STYLE)
    append_style(doc, f"{target_sheet_id}!D{row}:E{row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!F{row}:H{row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!I{row}:N{row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!O{row}:O{row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!P{row}:P{row}", NUMBER_2_STYLE)


def _next_month_summary_title(section_title: str, day: date) -> str:
    prefix = f"{day.month}月"
    if section_title == "新曲线-腾讯JDS":
        return f"{prefix}腾讯JDS数据汇总"
    if section_title == "新曲线-腾讯非视频号":
        return f"{prefix}腾讯非视频号数据汇总"
    if section_title == "新曲线-腾讯视频号":
        return f"{prefix}腾讯视频号数据汇总"
    return f"{prefix}腾讯数据汇总"


def _next_month_summary_values(row: int, daily_row: int, section_title: str, day: date) -> list[Any]:
    return [
        _next_month_summary_title(section_title, day),
        None,
        None,
        formula_value_from_template(f"=SUM(D{daily_row}:D{daily_row})", 0),
        formula_value_from_template(f"=SUM(E{daily_row}:E{daily_row})", 0),
        formula_value_from_template(f"=SUM(F{daily_row}:F{daily_row})", 0),
        formula_value_from_template(f"=SUM(G{daily_row}:G{daily_row})", 0),
        formula_value_from_template(f"=SUM(H{daily_row}:H{daily_row})", 0),
        formula_value_from_template(f"=IFERROR(E{row}/H{row},0)", 0),
        formula_value_from_template(f"=IFERROR(G{row}/F{row},0)", 0),
        formula_value_from_template(f"=SUM(K{daily_row}:K{daily_row})", 0),
        formula_value_from_template(f"=SUM(L{daily_row}:L{daily_row})", 0),
        formula_value_from_template(f"=IFERROR(L{row}/E{row},0)", 0),
        formula_value_from_template(f"=IFERROR(K{row}/E{row},0)", 0),
        formula_value_from_template(f"=SUM(O{daily_row}:O{daily_row})", 0),
        formula_value_from_template(f"=SUM(P{daily_row}:P{daily_row})", 0),
    ]


def _ensure_next_month_summary(
    doc: FeishuDoc,
    target_sheet_id: str,
    daily_row: int,
    section_title: str,
    day: date,
) -> int:
    """Keep the month-start daily row followed by its one-day summary."""
    rows = _sheet_values(doc, target_sheet_id)
    next_row = daily_row + 1
    next_values = rows[next_row - 1] if next_row - 1 < len(rows) else []
    next_text = " ".join(_cell_text(value) for value in next_values)
    if "数据汇总" not in next_text:
        insert_dimension_rows(
            doc,
            target_sheet_id,
            daily_row,
            daily_row + 1,
            inherit_style="AFTER",
        )
    put_values(
        doc,
        f"{target_sheet_id}!A{next_row}:P{next_row}",
        [_next_month_summary_values(next_row, daily_row, section_title, day)],
    )
    merge_cells(doc, f"{target_sheet_id}!A{next_row}:C{next_row}")
    append_style(doc, f"{target_sheet_id}!A{next_row}:P{next_row}", SUMMARY_STYLE)
    append_style(doc, f"{target_sheet_id}!D{next_row}:E{next_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!F{next_row}:H{next_row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!I{next_row}:N{next_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!O{next_row}:O{next_row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!P{next_row}:P{next_row}", NUMBER_2_STYLE)
    set_rows_visible(doc, target_sheet_id, next_row - 1, next_row, True)
    return next_row


def ensure_xinquxian_day_row(
    day: date,
    section_title: str,
    *,
    overrides: dict[str, Any] | None = None,
    write: bool = False,
) -> dict[str, Any] | None:
    """Locate a day row, or append a month-start row below the prior summary.

    New Curve deliberately keeps the prior month's sheet at month start.  The
    first day of the new month is therefore inserted after that section's
    summary instead of creating a new sheet.
    """
    month_title = _month_sheet_title(day)
    sheet = find_sheet_by_title(XINQUXIAN_DOC, month_title)
    target_day = day
    appended = False
    if not sheet:
        previous_title = _month_sheet_title(day.replace(day=1) - timedelta(days=1))
        sheet = find_sheet_by_title(XINQUXIAN_DOC, previous_title)
        target_day = day.replace(day=1) - timedelta(days=1)
        if not sheet:
            return None
        month_title = previous_title

    target_sheet_id = sheet_id(sheet)
    rows = _sheet_values(XINQUXIAN_DOC, target_sheet_id)
    starts = _section_start_rows(rows)
    if section_title not in starts:
        raise FeishuError(f"工作表 {month_title} 中未找到分段：{section_title}")
    section_start = starts[section_title]
    summary_row = _summary_row(rows, section_start, len(rows))
    existing_row = _date_row_before_summary(rows, section_start, summary_row, day)
    if existing_row is None:
        existing_row = _date_row_after_summary(rows, summary_row, day, section_title)
    if existing_row:
        if write and day <= timezone.localdate():
            set_rows_visible(
                XINQUXIAN_DOC,
                target_sheet_id,
                existing_row - 1,
                existing_row,
                True,
            )
        if write and day.month != target_day.month:
            _ensure_next_month_summary(XINQUXIAN_DOC, target_sheet_id, existing_row, section_title, day)
        return {
            "sheet_title": month_title,
            "sheet_id": target_sheet_id,
            "row": existing_row,
            "rows": rows,
            "starts": starts,
            "appended": False,
        }
    if day.month == target_day.month and day.year == target_day.year:
        # The requested current-month sheet exists but has no matching row.
        # Do not guess a location in an unrelated section.
        if not write:
            return None
        raise FeishuError(f"工作表 {month_title} 中未找到日期 {day.isoformat()}。")
    if not write:
        return None

    source_row = _last_date_row_before_summary(rows, section_start, summary_row)
    # start/end are zero-based and end-exclusive; this inserts one row right
    # after the one-based summary row.
    insert_dimension_rows(
        XINQUXIAN_DOC,
        target_sheet_id,
        summary_row,
        summary_row + 1,
        inherit_style="BEFORE",
    )
    new_row = summary_row + 1
    values = _next_month_row_values(
        XINQUXIAN_DOC,
        target_sheet_id,
        source_row,
        new_row,
        day,
        overrides,
    )
    put_values(XINQUXIAN_DOC, f"{target_sheet_id}!A{new_row}:P{new_row}", [values])
    _style_xinquxian_daily_row(XINQUXIAN_DOC, target_sheet_id, new_row)
    _ensure_next_month_summary(XINQUXIAN_DOC, target_sheet_id, new_row, section_title, day)
    set_rows_visible(XINQUXIAN_DOC, target_sheet_id, new_row - 1, new_row, True)
    appended = True
    refreshed = _sheet_values(XINQUXIAN_DOC, target_sheet_id)
    return {
        "sheet_title": month_title,
        "sheet_id": target_sheet_id,
        "row": new_row,
        "rows": refreshed,
        "starts": _section_start_rows(refreshed),
        "appended": appended,
    }


def set_xinquxian_section_visibility(
    doc: FeishuDoc,
    target_sheet_id: str,
    rows: list[list[Any]],
    section_start: int,
    section_end: int,
    today: date,
) -> None:
    """Show dates through today, hide only future dates, and keep the summary visible.

    Feishu keeps row visibility as sheet metadata, so copying values does not
    automatically reveal a newly written current-day row.  This helper scans
    the section instead of assuming fixed offsets, which also works when a
    prior month was copied into a new sheet.
    """
    date_rows: list[tuple[int, date]] = []
    summary_row: int | None = None
    for row_number in range(section_start + 1, section_end + 1):
        row = rows[row_number - 1] if row_number - 1 < len(rows) else []
        text = " ".join(_cell_text(value) for value in row)
        if "数据汇总" in text:
            summary_row = row_number
            break
        # Match only dates in the current month; this avoids treating formula
        # values or Excel serial numbers as future dates.
        for day_number in range(1, 32):
            try:
                candidate_day = date(today.year, today.month, day_number)
            except ValueError:
                break
            if _date_matches(row[0] if row else "", candidate_day):
                date_rows.append((row_number, candidate_day))
                break

    if not date_rows:
        return
    first_date_row = date_rows[0][0]
    last_visible_row = max(row_number for row_number, day in date_rows if day <= today) \
        if any(day <= today for _, day in date_rows) else first_date_row
    set_rows_visible(doc, target_sheet_id, first_date_row, last_visible_row, True)
    if summary_row is not None:
        set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
        future_start = last_visible_row + 1
        set_rows_visible(doc, target_sheet_id, future_start, summary_row - 1, False)


def _api_item(daily: dict[str, Any], search_tag: str) -> dict[str, Any]:
    for item in daily.get("reports") or []:
        if item.get("name") == search_tag:
            return item
    raise FeishuError(f"接口结果中未找到标签：{search_tag}（{daily.get('date', '')}）。")


def _write_juhuomai_order_fields(
    target_sheet_id: str,
    row_number: int,
    stats: dict[str, Any],
) -> None:
    """Write all non-formula New Curve order columns in one explicit path."""
    put_values(
        XINQUXIAN_DOC,
        f"{target_sheet_id}!F{row_number}:G{row_number}",
        [[stats["total_orders"], stats["paid_orders"]]],
    )
    put_values(
        XINQUXIAN_DOC,
        f"{target_sheet_id}!K{row_number}:K{row_number}",
        [[float(_decimal(stats["paid_gmv"]))]],
    )
    put_values(
        XINQUXIAN_DOC,
        f"{target_sheet_id}!O{row_number}:P{row_number}",
        [[stats["refund_orders"], float(_decimal(stats["refund_gmv"]))]],
    )


def compare_xinquxian_costs(report: dict[str, Any], *, write_cost: bool = False) -> dict[str, Any]:
    """Compare the two new-curve sections; optionally write only column D."""
    comparisons: list[dict[str, Any]] = []
    for daily in report.get("daily_results") or []:
        day = date.fromisoformat(str(daily["date"]))
        for spec in XINQUXIAN_SPECS:
            title = spec["section_title"]
            item = _api_item(daily, spec["search_tag"])
            api_cost = _decimal(item.get("cost"))
            located = ensure_xinquxian_day_row(
                day,
                title,
                overrides={"cost": float(api_cost)},
                write=write_cost,
            )
            if located is None:
                comparisons.append({
                    "date": day.isoformat(),
                    "section_title": title,
                    "sheet_title": _month_sheet_title(day),
                    "row": "",
                    "api_cost": f"{api_cost:.2f}",
                    "feishu_cost": "",
                    "difference": "",
                    "status": "跳过（未找到可写入的工作表）",
                    "written": False,
                })
                continue
            target_sheet_id = located["sheet_id"]
            row_number = located["row"]
            rows = located["rows"]
            row = rows[row_number - 1]
            feishu_cost = _decimal(row[3] if len(row) > 3 else 0)
            difference = api_cost - feishu_cost
            if write_cost:
                put_values(
                    XINQUXIAN_DOC,
                    f"{target_sheet_id}!D{row_number}:D{row_number}",
                    [[float(api_cost)]],
                )
            comparisons.append(
                {
                    "date": day.isoformat(),
                    "section_title": title,
                    "sheet_title": located["sheet_title"],
                    "row": row_number,
                    "api_cost": f"{api_cost:.2f}",
                    "feishu_cost": f"{feishu_cost:.2f}",
                    "difference": f"{difference:.2f}",
                    "status": "一致" if abs(difference) <= Decimal("0.01") else "不一致",
                    "written": write_cost,
                }
            )

    return {
        "mode": "write_cost" if write_cost else "read_only",
        "write_scope": "仅账户消耗 D 列；不写订单和GMV",
        "comparisons": comparisons,
    }


def sync_xinquxian_juhuomai_orders(
    report: dict[str, Any],
    juhuomai_result: dict[str, Any],
    *,
    write_orders: bool = False,
) -> dict[str, Any]:
    """Compare and optionally write Juhomai order metrics into the two sections.

    The Tencent report remains the comparison source. Juhomai supplies the
    order-list totals because its export contains the total/paying/refund
    distinctions that the New Curve sheet stores in F/G/K/O/P.
    """
    target_day = date.fromisoformat(str(juhuomai_result["date"]))
    stats_by_tag = {
        "新曲线": juhuomai_result["total"],
        "-通": juhuomai_result["nonvideo"],
    }
    daily = next(
        (item for item in report.get("daily_results") or [] if str(item.get("date")) == target_day.isoformat()),
        None,
    )
    if daily is None:
        raise FeishuError(f"腾讯日报结果中未找到新曲线日期：{target_day.isoformat()}。")

    comparisons: list[dict[str, Any]] = []

    for spec in XINQUXIAN_SPECS:
        title = spec["section_title"]
        item = _api_item(daily, spec["search_tag"])
        jhm = stats_by_tag[spec["search_tag"]]
        api_orders = _decimal(item.get("orders"))
        api_gmv = _decimal(item.get("gmv"))
        api_refund_orders = _decimal(item.get("refund_count"))
        api_refund_gmv = _decimal(item.get("refund_gmv"))
        located = ensure_xinquxian_day_row(
            target_day,
            title,
            overrides={"cost": float(_decimal(item.get("cost")))},
            write=write_orders,
        )
        if located is None:
            comparisons.append({
                "date": target_day.isoformat(),
                "section_title": title,
                "sheet_title": _month_sheet_title(target_day),
                "row": "",
                "juhuomai": {},
                "tencent": {},
                "differences": {},
                "status": "跳过（未找到可写入的工作表）",
                "written": False,
            })
            continue
        target_sheet_id = located["sheet_id"]
        row_number = located["row"]
        rows = located["rows"]
        jhm_orders = _decimal(jhm.get("paid_orders"))
        jhm_gmv = _decimal(jhm.get("paid_gmv"))
        jhm_refund_orders = _decimal(jhm.get("refund_orders"))
        jhm_refund_gmv = _decimal(jhm.get("refund_gmv"))
        differences = {
            "orders": jhm_orders - api_orders,
            "gmv": jhm_gmv - api_gmv,
            "refund_orders": jhm_refund_orders - api_refund_orders,
            "refund_gmv": jhm_refund_gmv - api_refund_gmv,
        }
        same = (
            abs(differences["orders"]) <= Decimal("0.01")
            and abs(differences["gmv"]) <= Decimal("0.01")
            and abs(differences["refund_orders"]) <= Decimal("0.01")
            and abs(differences["refund_gmv"]) <= Decimal("0.01")
        )
        if write_orders:
            _write_juhuomai_order_fields(target_sheet_id, row_number, jhm)
        comparisons.append(
            {
                "date": target_day.isoformat(),
                "section_title": title,
                "sheet_title": located["sheet_title"],
                "row": row_number,
                "juhuomai": {
                    "total_orders": jhm["total_orders"],
                    "orders": jhm["paid_orders"],
                    "gmv": f"{jhm_gmv:.2f}",
                    "refund_orders": jhm["refund_orders"],
                    "refund_gmv": f"{jhm_refund_gmv:.2f}",
                },
                "tencent": {
                    "orders": f"{api_orders:.0f}",
                    "gmv": f"{api_gmv:.2f}",
                    "refund_orders": f"{api_refund_orders:.0f}",
                    "refund_gmv": f"{api_refund_gmv:.2f}",
                },
                "differences": {key: f"{value:.2f}" for key, value in differences.items()},
                "status": "一致" if same else "不一致",
                "written": write_orders,
            }
        )

    return {
        "mode": "write_orders" if write_orders else "read_only",
        "write_scope": "聚好麦写入 F/G/K/O/P；不修改公式列",
        "target_day": target_day.isoformat(),
        "source_rows": juhuomai_result.get("source_rows", 0),
        "unique_rows": juhuomai_result.get("unique_rows", 0),
        "output_path": juhuomai_result.get("output_path", ""),
        "comparisons": comparisons,
    }


def write_xinquxian_juhuomai_orders(juhuomai_result: dict[str, Any]) -> dict[str, Any]:
    """Write Juhomai order metrics without requiring a Tencent API report.

    This is used for a manual backfill when the Tencent login session is
    expired.  It still uses the same date-row and section discovery logic as
    the comparison path, so it cannot silently write into the wrong month.
    """
    target_day = date.fromisoformat(str(juhuomai_result["date"]))
    stats_by_tag = {
        "新曲线": juhuomai_result["total"],
        "-通": juhuomai_result["nonvideo"],
    }
    written: list[dict[str, Any]] = []
    for spec in XINQUXIAN_SPECS:
        title = spec["section_title"]
        jhm = stats_by_tag[spec["search_tag"]]
        located = ensure_xinquxian_day_row(
            target_day,
            title,
            write=True,
        )
        if located is None:
            raise FeishuError(f"未找到可写入新曲线日期 {target_day.isoformat()} 的工作表。")
        target_sheet_id = located["sheet_id"]
        row_number = located["row"]
        _write_juhuomai_order_fields(target_sheet_id, row_number, jhm)
        written.append(
            {
                "date": target_day.isoformat(),
                "section_title": title,
                "sheet_title": located["sheet_title"],
                "row": row_number,
                "orders": jhm["paid_orders"],
                "gmv": f"{_decimal(jhm['paid_gmv']):.2f}",
                "refund_orders": jhm["refund_orders"],
                "refund_gmv": f"{_decimal(jhm['refund_gmv']):.2f}",
                "written": True,
            }
        )
    return {
        "mode": "write_orders_without_tencent_report",
        "write_scope": "聚好麦写入 F/G/K/O/P；未执行腾讯对比",
        "target_day": target_day.isoformat(),
        "source_rows": juhuomai_result.get("source_rows", 0),
        "unique_rows": juhuomai_result.get("unique_rows", 0),
        "output_path": juhuomai_result.get("output_path", ""),
        "comparisons": written,
    }
