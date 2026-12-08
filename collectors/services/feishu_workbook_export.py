from __future__ import annotations

import math
import re
import tempfile
import unicodedata
from copy import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.conf import settings

from .feishu_sheets import FEISHU_DOCS, FeishuDoc, export_spreadsheet_xlsx


MICROSOFT_YAHEI = "微软雅黑"
EXPORT_DOC_KEYS = ("荣发",)
EXPORT_FILE_NAMES = {"荣发": "养血荣发CID投放数据"}


@dataclass(frozen=True)
class WorkbookExportResult:
    doc: str
    output_path: str
    file_size: int
    hidden_rows_deleted: int


def desktop_dir() -> Path:
    return Path.home() / "Desktop"


def export_rongfa_to_desktop() -> list[dict[str, Any]]:
    results = []
    for doc_key in EXPORT_DOC_KEYS:
        doc = FEISHU_DOCS[doc_key]
        output_path = desktop_dir() / f"{EXPORT_FILE_NAMES.get(doc_key, doc.name)}.xlsx"
        results.append(export_feishu_workbook_to_desktop(doc, output_path).__dict__)
    return results


def export_feishu_workbook_to_desktop(doc: FeishuDoc, output_path: Path) -> WorkbookExportResult:
    with tempfile.TemporaryDirectory(prefix="feishu-xlsx-", dir=settings.BASE_DIR) as tmp_dir:
        raw_path = Path(tmp_dir) / f"{doc.name}.xlsx"
        export_spreadsheet_xlsx(doc, raw_path)
        hidden_rows_deleted = normalize_workbook_for_wps(raw_path, output_path)
    return WorkbookExportResult(
        doc=doc.name,
        output_path=str(output_path),
        file_size=output_path.stat().st_size,
        hidden_rows_deleted=hidden_rows_deleted,
    )


def normalize_workbook_for_wps(input_path: Path, output_path: Path) -> int:
    from openpyxl import load_workbook

    workbook = load_workbook(input_path)
    values_workbook = load_workbook(input_path, data_only=True)
    hidden_rows_deleted = 0

    for sheet in workbook.worksheets:
        values_sheet = values_workbook[sheet.title] if sheet.title in values_workbook.sheetnames else None
        hidden_rows_deleted += _delete_hidden_rows(sheet)
        if values_sheet is not None:
            _delete_hidden_rows(values_sheet)
        _trim_trailing_hidden_empty_rows(sheet)
        if values_sheet is not None:
            _trim_trailing_hidden_empty_rows(values_sheet)
        _cleanup_trailing_empty_merges(sheet)
        if values_sheet is not None:
            _cleanup_trailing_empty_merges(values_sheet)
        _ensure_summary_merges(sheet)
        _cleanup_non_summary_label_merges(sheet)
        _repair_summary_formulas(sheet)
        _show_summary_rows(sheet)
        _apply_font(sheet, MICROSOFT_YAHEI)
        _set_row_height(sheet, 20)
        _fit_columns(sheet, values_sheet)

    _apply_workbook_default_font(workbook, MICROSOFT_YAHEI)
    _force_formula_recalculation(workbook)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return hidden_rows_deleted


def _delete_hidden_rows(sheet: Any) -> int:
    deleted_rows: list[int] = []
    for row_index in range(sheet.max_row, 0, -1):
        row_dimension = sheet.row_dimensions[row_index]
        if bool(row_dimension.hidden):
            if _is_summary_row(sheet, row_index):
                row_dimension.hidden = False
                continue
            sheet.delete_rows(row_index, 1)
            deleted_rows.append(row_index)
    if deleted_rows:
        _shift_formula_rows_after_deletes(sheet, sorted(deleted_rows))
    for row_index in range(1, sheet.max_row + 1):
        sheet.row_dimensions[row_index].hidden = False
    return len(deleted_rows)


def _shift_formula_rows_after_deletes(sheet: Any, deleted_rows: list[int]) -> None:
    if not deleted_rows:
        return

    def shifted_row(row: int) -> int:
        shift = sum(1 for deleted_row in deleted_rows if deleted_row < row)
        return max(1, row - shift)

    def replace_ref(match: re.Match[str]) -> str:
        col, absolute_row, row_text = match.groups()
        return f"{col}{absolute_row}{shifted_row(int(row_text))}"

    for row in sheet.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.value = CELL_REF_RE.sub(replace_ref, cell.value)


def _trim_trailing_hidden_empty_rows(sheet: Any) -> int:
    last_value_row = 1
    for row_index in range(sheet.max_row, 0, -1):
        if not _is_empty_row(sheet, row_index):
            last_value_row = row_index
            break
    if last_value_row >= sheet.max_row:
        return 0
    tail_rows = range(last_value_row + 1, sheet.max_row + 1)
    if not any(sheet.row_dimensions[row_index].hidden for row_index in tail_rows):
        return 0
    count = sheet.max_row - last_value_row
    sheet.delete_rows(last_value_row + 1, count)
    for key in list(getattr(sheet, "_cells", {}).keys()):
        row_index, _col_index = key
        if row_index > last_value_row:
            del sheet._cells[key]
    for row_index in list(sheet.row_dimensions.keys()):
        if row_index > last_value_row:
            del sheet.row_dimensions[row_index]
    return count


def _cleanup_trailing_empty_merges(sheet: Any) -> None:
    last_value_row = _last_value_row(sheet)
    for merged_range in list(sheet.merged_cells.ranges):
        if merged_range.min_row <= last_value_row:
            continue
        has_value = False
        for row_index in range(merged_range.min_row, merged_range.max_row + 1):
            for col_index in range(merged_range.min_col, merged_range.max_col + 1):
                if _existing_cell_value(sheet, row_index, col_index) is not None:
                    has_value = True
                    break
            if has_value:
                break
        if not has_value:
            _remove_merged_range(sheet, merged_range)
    for key in list(getattr(sheet, "_cells", {}).keys()):
        row_index, _col_index = key
        if row_index > last_value_row and _existing_cell_value(sheet, row_index, _col_index) is None:
            del sheet._cells[key]
    for row_index in list(sheet.row_dimensions.keys()):
        if row_index > last_value_row:
            del sheet.row_dimensions[row_index]


def _ensure_summary_merges(sheet: Any) -> None:
    for row_index in range(1, sheet.max_row + 1):
        if not _is_summary_row(sheet, row_index):
            continue
        target = f"A{row_index}:C{row_index}"
        if any(str(merged_range) == target for merged_range in sheet.merged_cells.ranges):
            continue
        for merged_range in list(sheet.merged_cells.ranges):
            if merged_range.min_row <= row_index <= merged_range.max_row and merged_range.min_col <= 3:
                _remove_merged_range(sheet, merged_range)
        sheet.merge_cells(target)


def _cleanup_non_summary_label_merges(sheet: Any) -> None:
    for merged_range in list(sheet.merged_cells.ranges):
        if (
            merged_range.min_row != merged_range.max_row
            or merged_range.min_col > 1
            or merged_range.max_col < 3
            or _is_summary_row(sheet, merged_range.min_row)
        ):
            continue
        row_index = merged_range.min_row
        first_value = str(_existing_cell_value(sheet, row_index, 1) or "").strip()
        _remove_merged_range(sheet, merged_range)
        if first_value == "日期":
            source = sheet.cell(row_index, 1)
            for col_index, value in ((2, "产品"), (3, "渠道")):
                target = sheet.cell(row_index, col_index)
                target.value = value
                target._style = copy(source._style)
                target.font = copy(source.font)
                target.fill = copy(source.fill)
                target.border = copy(source.border)
                target.alignment = copy(source.alignment)
                target.number_format = source.number_format


def _remove_merged_range(sheet: Any, merged_range: Any) -> None:
    try:
        sheet.unmerge_cells(str(merged_range))
    except KeyError:
        try:
            sheet.merged_cells.ranges.remove(merged_range)
        except KeyError:
            pass


def _last_value_row(sheet: Any) -> int:
    for row_index in range(sheet.max_row, 0, -1):
        if not _is_empty_row(sheet, row_index):
            return row_index
    return 1


def _show_summary_rows(sheet: Any) -> None:
    for row_index in range(1, sheet.max_row + 1):
        if _is_summary_row(sheet, row_index):
            sheet.row_dimensions[row_index].hidden = False


def _is_summary_row(sheet: Any, row_index: int) -> bool:
    for col_index in range(1, sheet.max_column + 1):
        value = _existing_cell_value(sheet, row_index, col_index)
        if isinstance(value, str) and "数据汇总" in value:
            return True
    return False


def _is_header_row(sheet: Any, row_index: int) -> bool:
    values = {
        str(_existing_cell_value(sheet, row_index, col_index) or "").strip()
        for col_index in range(1, min(sheet.max_column, 8) + 1)
    }
    return "日期" in values and ("产品" in values or "媒体" in values)


def _is_empty_row(sheet: Any, row_index: int) -> bool:
    return all(_existing_cell_value(sheet, row_index, col_index) is None for col_index in range(1, sheet.max_column + 1))


def _existing_cell_value(sheet: Any, row_index: int, col_index: int) -> Any:
    cell = getattr(sheet, "_cells", {}).get((row_index, col_index))
    return None if cell is None else cell.value


def _repair_summary_formulas(sheet: Any) -> None:
    summary_rows = [
        row_index
        for row_index in range(1, sheet.max_row + 1)
        if _is_summary_row(sheet, row_index)
    ]
    previous_summary_row = 1
    for summary_row in summary_rows:
        data_rows = [
            row_index
            for row_index in range(previous_summary_row + 1, summary_row)
            if not _is_empty_row(sheet, row_index)
            and not _is_header_row(sheet, row_index)
            and not _is_summary_row(sheet, row_index)
        ]
        if not data_rows:
            previous_summary_row = summary_row
            continue
        data_start = min(data_rows)
        data_end = max(data_rows)
        for col_index in range(1, sheet.max_column + 1):
            cell = sheet.cell(summary_row, col_index)
            if isinstance(cell.value, str) and cell.value.startswith("="):
                cell.value = _repair_summary_formula(cell.value, summary_row, data_start, data_end)
        previous_summary_row = summary_row


SUM_REF_RE = re.compile(r"SUM\((\$?[A-Z]{1,3})\$?\d+(?::(\$?[A-Z]{1,3})?\$?\d+)?\)")
CELL_REF_RE = re.compile(r"(?<![A-Za-z0-9_])(\$?[A-Z]{1,3})(\$?)(\d+)")
SINGLE_CELL_FORMULA_RE = re.compile(r"^=(\$?[A-Z]{1,3})\$?\d+$")


def _repair_summary_formula(formula: str, summary_row: int, data_start: int, data_end: int) -> str:
    def replace_sum(match: re.Match[str]) -> str:
        start_col = match.group(1)
        end_col = match.group(2) or start_col
        if start_col.replace("$", "") != end_col.replace("$", ""):
            return match.group(0)
        return f"SUM({start_col}{data_start}:{end_col}{data_end})"

    formula = SUM_REF_RE.sub(replace_sum, formula)

    simple_reference_points_to_old_data_end = bool(SINGLE_CELL_FORMULA_RE.match(formula))

    def replace_ref(match: re.Match[str]) -> str:
        col, absolute_row, row_text = match.groups()
        row = int(row_text)
        if row <= summary_row:
            return match.group(0)
        target_row = data_end if simple_reference_points_to_old_data_end else summary_row
        return f"{col}{absolute_row}{target_row}"

    return CELL_REF_RE.sub(replace_ref, formula)


def _force_formula_recalculation(workbook: Any) -> None:
    calculation = getattr(workbook, "calculation", None)
    if calculation is not None:
        calculation.calcMode = "auto"
        calculation.fullCalcOnLoad = True
        calculation.forceFullCalc = True


def _apply_font(sheet: Any, font_name: str) -> None:
    for row in sheet.iter_rows(
        min_row=1,
        max_row=sheet.max_row,
        min_col=1,
        max_col=sheet.max_column,
    ):
        for cell in row:
            font = copy(cell.font)
            font.name = font_name
            font.charset = 134
            font.family = 2
            font.scheme = None
            cell.font = font


def _apply_workbook_default_font(workbook: Any, font_name: str) -> None:
    def yahei_font(font: Any) -> Any:
        updated = copy(font)
        updated.name = font_name
        updated.charset = 134
        updated.family = 2
        updated.scheme = None
        return updated

    fonts = getattr(workbook, "_fonts", None)
    if fonts:
        fonts[0] = yahei_font(fonts[0])

    for named_style in getattr(workbook, "_named_styles", []):
        if getattr(named_style, "name", "") == "Normal":
            named_style.font = yahei_font(named_style.font)


def _set_row_height(sheet: Any, height: float) -> None:
    for row_index in range(1, sheet.max_row + 1):
        if not sheet.row_dimensions[row_index].hidden:
            sheet.row_dimensions[row_index].height = height


def _fit_columns(sheet: Any, values_sheet: Any | None) -> None:
    from openpyxl.utils import get_column_letter

    for col_index in range(1, sheet.max_column + 1):
        letter = get_column_letter(col_index)
        dimension = sheet.column_dimensions[letter]
        if dimension.hidden:
            continue

        current_width = float(dimension.width or 8.43)
        required_width = current_width
        has_numeric_or_date = False

        for row_index in range(1, sheet.max_row + 1):
            cell = sheet.cell(row_index, col_index)
            value_cell = values_sheet.cell(row_index, col_index) if values_sheet is not None else cell
            display_value = value_cell.value if value_cell.value is not None else cell.value
            if display_value is None:
                continue
            if getattr(cell, "is_date", False) or isinstance(display_value, (int, float)):
                has_numeric_or_date = True
            display_text = _display_text(display_value, cell.number_format)
            required_width = max(required_width, _excel_width(display_text))

        if has_numeric_or_date:
            required_width = max(required_width + 1.8, 11.0)
        else:
            required_width += 1.2
        dimension.width = min(max(current_width, math.ceil(required_width * 10) / 10), 60)


def _display_text(value: Any, number_format: str | None) -> str:
    if value is None:
        return ""
    if hasattr(value, "strftime"):
        return _format_datetime(value, number_format or "")
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return _format_number(float(value), number_format or "")
    return str(value)


def _format_datetime(value: Any, number_format: str) -> str:
    lowered = number_format.lower()
    if "月" in number_format and "日" in number_format:
        return f"{value.month}月{value.day}日"
    if "yyyy" in lowered:
        return value.strftime("%Y-%m-%d")
    return value.strftime("%Y-%m-%d") if hasattr(value, "year") else str(value)


def _format_number(value: float, number_format: str) -> str:
    if "%" in number_format:
        decimals = _decimal_places(number_format)
        return f"{value * 100:,.{decimals}f}%"
    decimals = _decimal_places(number_format)
    if "," in number_format:
        return f"{value:,.{decimals}f}"
    if decimals > 0:
        return f"{value:.{decimals}f}"
    return f"{value:.0f}"


def _decimal_places(number_format: str) -> int:
    if "." not in number_format:
        return 0
    tail = number_format.split(".", 1)[1]
    digits = 0
    for char in tail:
        if char in {"0", "#"}:
            digits += 1
        else:
            break
    return min(digits, 6)


def _excel_width(text: str) -> float:
    width = 0.0
    for char in text:
        east_asian_width = unicodedata.east_asian_width(char)
        if east_asian_width in {"F", "W"}:
            width += 2.0
        elif east_asian_width == "A":
            width += 1.4
        else:
            width += 1.0
    return width + 1.0
