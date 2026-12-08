from __future__ import annotations

import calendar
import re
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
    rename_sheet,
    set_rows_visible,
    sheet_metadata,
    sheet_id,
    unmerge_cells,
)
from .tag_config import CID_PRODUCT_TAGS


@dataclass(frozen=True)
class FeishuTencentSheetConfig:
    doc_key: str
    report_name: str
    product_name: str
    media_name: str = "腾讯"


@dataclass(frozen=True)
class FeishuTencentChannelConfig:
    report_name: str
    media_name: str


@dataclass(frozen=True)
class FeishuTencentMultiChannelSheetConfig:
    doc_key: str
    product_name: str
    channels: tuple[FeishuTencentChannelConfig, ...]


@dataclass(frozen=True)
class FeishuTencentExtendedSheetConfig:
    doc_key: str
    report_name: str
    product_name: str
    media_name: str = "腾讯"


@dataclass(frozen=True)
class FeishuTencentBalanceSheetConfig:
    doc_key: str
    report_name: str
    product_name: str
    media_name: str = "腾讯"


@dataclass(frozen=True)
class FeishuTencentCashAccountSheetConfig:
    doc_key: str
    report_name: str
    product_name: str
    media_name: str = "腾讯"


@dataclass(frozen=True)
class FeishuTencentRefundSheetConfig:
    doc_key: str
    report_name: str
    product_name: str
    media_name: str = "腾讯"
    channel_name: str = "腾讯"


@dataclass(frozen=True)
class FeishuTencentDiseaseSheetConfig:
    doc_key: str
    report_name: str
    product_name: str
    diseases: tuple[str, ...]
    sheet_title_suffix: str
    media_name: str = "腾讯"


@dataclass(frozen=True)
class DailyMetrics:
    day: date
    cost: Decimal
    orders: Decimal
    gmv: Decimal
    refund_count: Decimal | None = None
    refund_gmv: Decimal | None = None
    recharge: Decimal | None = None
    wallet_balance: Decimal | None = None
    grant_compensation: Decimal | None = None


@dataclass(frozen=True)
class ChannelDailyMetrics:
    day: date
    channels: tuple[DailyMetrics, ...]


@dataclass(frozen=True)
class DiseaseDailyMetrics:
    day: date
    diseases: tuple[DailyMetrics, ...]


RUILONGAN_CONFIG = FeishuTencentSheetConfig(
    doc_key="瑞隆安",
    report_name="瑞隆安",
    product_name="瑞隆安",
)

CAO_QINGHUA_CONFIG = FeishuTencentMultiChannelSheetConfig(
    doc_key="曹清华",
    product_name="曹清华",
    channels=(
        FeishuTencentChannelConfig("曹清华", "腾讯"),
        FeishuTencentChannelConfig("曹清华-腾讯-JDS", "腾讯-JDS"),
    ),
)

RONGFA_CONFIG = FeishuTencentBalanceSheetConfig(
    doc_key="荣发",
    report_name="荣发",
    product_name="养血荣发",
    media_name="腾讯JDS",
)

BAINIAN_SHANGSHI_CONFIG = FeishuTencentCashAccountSheetConfig(
    doc_key="百年尚氏",
    report_name="百年尚氏",
    product_name="百年尚氏",
)

WUJI_BAIFENGWAN_CONFIG = FeishuTencentRefundSheetConfig(
    doc_key="乌鸡白凤丸",
    report_name="乌鸡白凤丸",
    product_name="乌鸡白凤丸",
)

ZHENSHUFU_CONFIG = FeishuTencentDiseaseSheetConfig(
    doc_key="珍疏服-聚好麦2贴-",
    report_name="珍疏服-聚好麦2贴-",
    product_name="珍疏服",
    diseases=("肩周", "腰椎", "颈椎", "关节"),
    sheet_title_suffix="珍疏服",
)

DEFAULT_TENCENT_SHEET_CONFIGS = [RUILONGAN_CONFIG]


SUMMARY_STYLE = {
    "font": {"bold": True, "clean": False},
    "hAlign": 1,
    "vAlign": 1,
    "backColor": "#F2F2F2",
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}
NUMBER_2_STYLE = {
    "formatter": "#,##0.00",
    "hAlign": 1,
    "vAlign": 1,
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}
INTEGER_STYLE = {
    "formatter": "#,##0",
    "hAlign": 1,
    "vAlign": 1,
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}
BLANK_TAIL_STYLE = {
    "backColor": "#FFFFFF",
    "borderType": "NO_BORDER",
    "clean": False,
}
HEADER_STYLE = {
    "font": {"bold": True, "clean": False},
    "hAlign": 1,
    "vAlign": 1,
    "backColor": "#83D7F0",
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
DAILY_SUMMARY_STYLE = {
    "font": {"bold": True, "clean": False},
    "hAlign": 1,
    "vAlign": 1,
    "backColor": "#D9EDF7",
    "borderType": "FULL_BORDER",
    "borderColor": "#D9D9D9",
    "clean": False,
}


def excel_serial(day: date) -> int:
    return (day - date(1899, 12, 30)).days


def month_title(day: date) -> str:
    return f"{day.year % 100}年{day.month}月"


def month_summary_title(day: date) -> str:
    return f"{day.month}月数据汇总"


def days_in_month(day: date) -> int:
    return calendar.monthrange(day.year, day.month)[1]


def summary_row_for_month(day: date) -> int:
    return days_in_month(day) + 2


def decimal_metric(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value or "0").replace(",", ""))


def decimal_display_value(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    if text.startswith("="):
        text = text[1:].strip()
    allowed = set("0123456789.+- ")
    if not set(text) <= allowed:
        return None
    try:
        return sum((Decimal(part.strip()) for part in text.split("+") if part.strip()), Decimal("0"))
    except Exception:
        return None


def displayed_decimal(doc: FeishuDoc, target_sheet_id: str, cell: str) -> Decimal | None:
    values = get_values_payload(
        doc,
        f"{target_sheet_id}!{cell}:{cell}",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    rows = ((values.get("data") or {}).get("valueRange") or {}).get("values") or []
    if not rows or not rows[0]:
        return None
    return decimal_display_value(rows[0][0])


def numeric(value: Decimal) -> int | float:
    if value == value.to_integral_value():
        return int(value)
    return float(value)


def formula_operand(value: Decimal | int | float | str | None) -> str:
    if value is None:
        return "0"
    if isinstance(value, Decimal):
        return str(value.quantize(Decimal("0.01")))
    return str(value)


def optional_numeric(value: Decimal | None) -> int | float | None:
    if value is None:
        return None
    return numeric(value)


def daily_row(row: int, metrics: DailyMetrics, config: FeishuTencentSheetConfig) -> list[Any]:
    return [
        excel_serial(metrics.day),
        config.product_name,
        config.media_name,
        numeric(metrics.cost),
        numeric(metrics.orders),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        numeric(metrics.gmv),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
    ]


def empty_daily_row(row: int, day: date, config: FeishuTencentSheetConfig) -> list[Any]:
    return daily_row(
        row,
        DailyMetrics(day=day, cost=Decimal("0"), orders=Decimal("0"), gmv=Decimal("0")),
        config,
    )


def month_summary_row(row: int, title: str, start_row: int, end_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=SUM(D{start_row}:D{end_row})"),
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=SUM(G{start_row}:G{end_row})"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
    ]


def one_day_summary_row(row: int, title: str, source_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=D{source_row}"),
        formula(f"=E{source_row}"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=G{source_row}"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
    ]


def text_date(day: date) -> dict[str, str]:
    return formula(f'=TEXT(DATE({day.year},{day.month},{day.day}),"m月d日")')


def extended_daily_row(
    row: int,
    metrics: DailyMetrics,
    config: FeishuTencentExtendedSheetConfig,
    *,
    wallet_fallback: Decimal | None = None,
) -> list[Any]:
    wallet = metrics.wallet_balance if metrics.wallet_balance is not None else wallet_fallback
    return [
        excel_serial(metrics.day),
        config.product_name,
        config.media_name,
        numeric(metrics.cost),
        numeric(metrics.orders),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        numeric(metrics.gmv),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
        optional_numeric(metrics.refund_gmv) or 0,
        formula(f"=G{row}-K{row}"),
        formula(f"=L{row}/(D{row}/1.02)"),
        optional_numeric(metrics.recharge) or 0,
        optional_numeric(wallet),
    ]


def empty_extended_daily_row(
    row: int,
    day: date,
    config: FeishuTencentExtendedSheetConfig,
) -> list[Any]:
    return extended_daily_row(
        row,
        DailyMetrics(day=day, cost=Decimal("0"), orders=Decimal("0"), gmv=Decimal("0"), refund_gmv=Decimal("0"), recharge=Decimal("0")),
        config,
    )


def extended_summary_row(
    row: int,
    title: str,
    start_row: int,
    end_row: int,
    wallet_balance: Decimal | None,
) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=SUM(D{start_row}:D{end_row})"),
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=SUM(G{start_row}:G{end_row})"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
        formula(f"=SUM(K{start_row}:K{end_row})"),
        formula(f"=SUM(L{start_row}:L{end_row})"),
        formula(f"=L{row}/(D{row}/1.02)"),
        formula(f"=SUM(N{start_row}:N{end_row})"),
        optional_numeric(wallet_balance),
    ]


def extended_one_day_summary_row(row: int, title: str, source_row: int, wallet_balance: Decimal | None) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=D{source_row}"),
        formula(f"=E{source_row}"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=G{source_row}"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
        formula(f"=K{source_row}"),
        formula(f"=L{source_row}"),
        formula(f"=L{row}/(D{row}/1.02)"),
        formula(f"=N{source_row}"),
        optional_numeric(wallet_balance),
    ]


def _doc_for_config(config: FeishuTencentSheetConfig) -> FeishuDoc:
    try:
        return FEISHU_DOCS[config.doc_key]
    except KeyError as exc:
        raise FeishuError(f"未配置飞书文档：{config.doc_key}") from exc


def ensure_month_sheet(doc: FeishuDoc, source_sheet_id: str, target_month: date) -> str:
    title = month_title(target_month)
    return ensure_sheet_with_title(doc, source_sheet_id, title)


GENERIC_SHEET_TITLES = {"", "Sheet1", "Sheet 1", "工作表1", "工作表 1"}


def rename_single_generic_sheet_if_missing(doc: FeishuDoc, title: str) -> str | None:
    sheets = sheet_metadata(doc)
    if find_sheet_by_title(doc, title):
        return sheet_id(find_sheet_by_title(doc, title) or {})
    if len(sheets) != 1:
        return None
    candidate = sheets[0]
    candidate_title = str(candidate.get("title") or "").strip()
    if candidate_title not in GENERIC_SHEET_TITLES:
        return None
    target_sheet_id = sheet_id(candidate)
    if not target_sheet_id:
        return None
    rename_sheet(doc, target_sheet_id, title)
    return target_sheet_id


def ensure_sheet_with_title(doc: FeishuDoc, source_sheet_id: str, title: str) -> str:
    existing = find_sheet_by_title(doc, title)
    if existing:
        return sheet_id(existing)
    renamed_sheet_id = rename_single_generic_sheet_if_missing(doc, title)
    if renamed_sheet_id:
        return renamed_sheet_id
    return copy_sheet(doc, source_sheet_id, title)


def suffixed_month_title(day: date, suffix: str) -> str:
    return f"{month_title(day)}{suffix}"


def current_month_rows(
    run_date: date,
    today_metrics: DailyMetrics,
    config: FeishuTencentSheetConfig,
) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for offset in range(days_in_month(run_date)):
        row = 2 + offset
        day = run_date.replace(day=1) + timedelta(days=offset)
        if day == run_date:
            rows.append(daily_row(row, today_metrics, config))
        else:
            rows.append(empty_daily_row(row, day, config))
    summary_row = summary_row_for_month(run_date)
    rows.append(month_summary_row(summary_row, month_summary_title(run_date), 2, summary_row - 1))
    return rows


def style_month_summary(doc: FeishuDoc, target_sheet_id: str, row: int) -> None:
    merge_cells(doc, f"{target_sheet_id}!A{row}:C{row}")
    append_style(doc, f"{target_sheet_id}!A{row}:J{row}", SUMMARY_STYLE)
    append_style(doc, f"{target_sheet_id}!D{row}:J{row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!E{row}:E{row}", INTEGER_STYLE)


def format_value_rows(doc: FeishuDoc, target_sheet_id: str, start_row: int, end_row: int) -> None:
    append_style(doc, f"{target_sheet_id}!D{start_row}:D{end_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!F{start_row}:J{end_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!E{start_row}:E{end_row}", INTEGER_STYLE)


def format_extended_value_rows(doc: FeishuDoc, target_sheet_id: str, start_row: int, end_row: int) -> None:
    append_style(doc, f"{target_sheet_id}!D{start_row}:D{end_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!F{start_row}:O{end_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!E{start_row}:E{end_row}", INTEGER_STYLE)


def style_extended_summary(doc: FeishuDoc, target_sheet_id: str, row: int) -> None:
    merge_cells(doc, f"{target_sheet_id}!A{row}:C{row}")
    append_style(doc, f"{target_sheet_id}!A{row}:O{row}", SUMMARY_STYLE)
    format_extended_value_rows(doc, target_sheet_id, row, row)


def balance_daily_row(
    row: int,
    metrics: DailyMetrics,
    config: FeishuTencentBalanceSheetConfig,
    *,
    opening_balance: Decimal | None = None,
    balance_reference: str | None = None,
    wallet_balance: Decimal | None = None,
    include_grant_compensation: bool = False,
) -> list[Any]:
    if balance_reference:
        balance_value: Any = formula(f"={balance_reference}-D{row}+N{row}")
    elif opening_balance is not None:
        balance_value = formula(f"={formula_operand(opening_balance)}-D{row}+N{row}")
    elif row > 2:
        balance_value = formula(f"=O{row - 1}-D{row}+N{row}")
    else:
        balance_value = None
    values = [
        excel_serial(metrics.day),
        config.product_name,
        config.media_name,
        numeric(metrics.cost),
        numeric(metrics.orders),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        numeric(metrics.gmv),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
        optional_numeric(metrics.refund_count) or 0,
        optional_numeric(metrics.refund_gmv) or 0,
        formula(f"=IFERROR((G{row}-L{row})/(D{row}/1.02),0)"),
        optional_numeric(metrics.recharge) or 0,
        balance_value,
        optional_numeric(metrics.grant_compensation) or 0,
    ]
    return values


def empty_balance_daily_row(
    row: int,
    day: date,
    config: FeishuTencentBalanceSheetConfig,
    *,
    include_grant_compensation: bool = False,
) -> list[Any]:
    return balance_daily_row(
        row,
        DailyMetrics(day=day, cost=Decimal("0"), orders=Decimal("0"), gmv=Decimal("0"), refund_gmv=Decimal("0"), recharge=Decimal("0")),
        config,
        include_grant_compensation=include_grant_compensation,
    )


def balance_summary_row(
    row: int,
    title: str,
    start_row: int,
    end_row: int,
    *,
    include_grant_compensation: bool = False,
) -> list[Any]:
    values = [
        title,
        None,
        None,
        formula(f"=SUM(D{start_row}:D{end_row})"),
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=SUM(G{start_row}:G{end_row})"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
        formula(f"=SUM(K{start_row}:K{end_row})"),
        formula(f"=SUM(L{start_row}:L{end_row})"),
        formula(f"=IFERROR((G{row}-L{row})/(D{row}/1.02),0)"),
        formula(f"=SUM(N{start_row}:N{end_row})"),
        formula(f"=O{end_row}"),
        formula(f"=SUM(P{start_row}:P{end_row})"),
    ]
    return values


def balance_one_day_summary_row(
    row: int,
    title: str,
    source_row: int,
    *,
    include_grant_compensation: bool = False,
) -> list[Any]:
    values = [
        title,
        None,
        None,
        formula(f"=D{source_row}"),
        formula(f"=E{source_row}"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=G{source_row}"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
        formula(f"=K{source_row}"),
        formula(f"=L{source_row}"),
        formula(f"=IFERROR((G{row}-L{row})/(D{row}/1.02),0)"),
        formula(f"=N{source_row}"),
        formula(f"=O{source_row}"),
        formula(f"=P{source_row}"),
    ]
    return values


def format_balance_value_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    start_row: int,
    end_row: int,
    *,
    include_grant_compensation: bool = False,
) -> None:
    append_style(doc, f"{target_sheet_id}!D{start_row}:D{end_row}", NUMBER_2_STYLE)
    end_column = "P" if include_grant_compensation else "N"
    append_style(doc, f"{target_sheet_id}!F{start_row}:{end_column}{end_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!E{start_row}:E{end_row}", INTEGER_STYLE)


def style_balance_summary(
    doc: FeishuDoc,
    target_sheet_id: str,
    row: int,
    *,
    include_grant_compensation: bool = False,
) -> None:
    merge_cells(doc, f"{target_sheet_id}!A{row}:C{row}")
    end_column = "P" if include_grant_compensation else "N"
    append_style(doc, f"{target_sheet_id}!A{row}:{end_column}{row}", SUMMARY_STYLE)
    format_balance_value_rows(doc, target_sheet_id, row, row, include_grant_compensation=include_grant_compensation)


def cash_account_daily_row(
    row: int,
    metrics: DailyMetrics,
    config: FeishuTencentCashAccountSheetConfig,
    *,
    opening_cash_balance: Decimal | None = None,
    opening_account_balance: Decimal | None = None,
    previous_cash_recharge: Decimal | str | None = None,
    previous_account_recharge: Decimal | str | None = None,
) -> list[Any]:
    if opening_cash_balance is not None:
        cash_balance: Any = formula(f"={formula_operand(opening_cash_balance)}-G{row}+D{row}")
        account_balance: Any = formula(f"={formula_operand(opening_account_balance)}-F{row}+E{row}")
    elif row > 2:
        cash_balance = formula(f"=N{row - 1}-G{row}+D{row}")
        account_balance = formula(f"=O{row - 1}-F{row}+E{row}")
    else:
        cash_balance = None
        account_balance = None
    return [
        excel_serial(metrics.day),
        config.product_name,
        config.media_name,
        formula(f"=E{row}/1.02"),
        optional_numeric(metrics.recharge) or 0,
        numeric(metrics.cost),
        formula(f"=F{row}/1.02"),
        numeric(metrics.orders),
        formula(f"=IFERROR(F{row}/H{row},0)"),
        numeric(metrics.gmv),
        formula(f"=IFERROR(J{row}/H{row},0)"),
        formula(f"=IFERROR(J{row}/F{row},0)"),
        formula(f"=J{row}/(F{row}/1.02)"),
        cash_balance,
        account_balance,
    ]


def empty_cash_account_daily_row(row: int, day: date, config: FeishuTencentCashAccountSheetConfig) -> list[Any]:
    return cash_account_daily_row(
        row,
        DailyMetrics(day=day, cost=Decimal("0"), orders=Decimal("0"), gmv=Decimal("0"), recharge=Decimal("0")),
        config,
    )


def cash_account_summary_row(row: int, title: str, start_row: int, end_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=SUM(D{start_row}:D{end_row})"),
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=SUM(F{start_row}:F{end_row})"),
        formula(f"=F{row}/1.02"),
        formula(f"=SUM(H{start_row}:H{end_row})"),
        formula(f"=IFERROR(F{row}/H{row},0)"),
        formula(f"=SUM(J{start_row}:J{end_row})"),
        formula(f"=IFERROR(J{row}/H{row},0)"),
        formula(f"=IFERROR(J{row}/F{row},0)"),
        formula(f"=J{row}/(F{row}/1.02)"),
        formula(f"=N{end_row}"),
        formula(f"=O{end_row}"),
    ]


def cash_account_one_day_summary_row(row: int, title: str, source_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=D{source_row}"),
        formula(f"=E{source_row}"),
        formula(f"=F{source_row}"),
        formula(f"=G{source_row}"),
        formula(f"=H{source_row}"),
        formula(f"=IFERROR(F{row}/H{row},0)"),
        formula(f"=J{source_row}"),
        formula(f"=IFERROR(J{row}/H{row},0)"),
        formula(f"=IFERROR(J{row}/F{row},0)"),
        formula(f"=J{row}/(F{row}/1.02)"),
        formula(f"=N{source_row}"),
        formula(f"=O{source_row}"),
    ]


def format_cash_account_value_rows(doc: FeishuDoc, target_sheet_id: str, start_row: int, end_row: int) -> None:
    append_style(doc, f"{target_sheet_id}!D{start_row}:G{end_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!I{start_row}:O{end_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!H{start_row}:H{end_row}", INTEGER_STYLE)


def style_cash_account_summary(doc: FeishuDoc, target_sheet_id: str, row: int) -> None:
    merge_cells(doc, f"{target_sheet_id}!A{row}:C{row}")
    append_style(doc, f"{target_sheet_id}!A{row}:O{row}", SUMMARY_STYLE)
    format_cash_account_value_rows(doc, target_sheet_id, row, row)


def disease_block_start_row(day_of_month: int, disease_count: int) -> int:
    return 2 + (day_of_month - 1) * disease_count


def disease_month_summary_row(day: date, disease_count: int) -> int:
    return 2 + days_in_month(day) * disease_count


def disease_daily_rows(
    start_row: int,
    metrics: DiseaseDailyMetrics,
    config: FeishuTencentDiseaseSheetConfig,
) -> list[list[Any]]:
    rows: list[list[Any]] = []
    first_row = start_row
    last_row = start_row + len(config.diseases) - 1
    for index, disease in enumerate(config.diseases):
        row = start_row + index
        item = metrics.diseases[index]
        rows.append([
            excel_serial(metrics.day) if index == 0 else None,
            config.product_name if index == 0 else None,
            config.media_name if index == 0 else None,
            disease,
            numeric(item.cost),
            numeric(item.orders),
            formula(f"=IFERROR(E{row}/F{row},0)"),
            numeric(item.gmv),
            formula(f"=IFERROR(H{row}/F{row},0)"),
            formula(f"=IFERROR(H{row}/E{row},0)"),
            formula(f"=H{row}/(E{row}/1)"),
            formula(f"=SUM(E{first_row}:E{last_row})") if index == 0 else None,
            formula(f"=SUM(H{first_row}:H{last_row})/SUM(E{first_row}:E{last_row})") if index == 0 else None,
            formula(f"=SUM(H{first_row}:H{last_row})/(SUM(E{first_row}:E{last_row})/1.01)") if index == 0 else None,
        ])
    return rows


def empty_disease_metrics(day: date, config: FeishuTencentDiseaseSheetConfig) -> DiseaseDailyMetrics:
    return DiseaseDailyMetrics(
        day=day,
        diseases=tuple(
            DailyMetrics(day=day, cost=Decimal("0"), orders=Decimal("0"), gmv=Decimal("0"))
            for _disease in config.diseases
        ),
    )


def disease_month_summary_values(row: int, title: str, first_row: int, last_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        None,
        formula(f"=SUM(E{first_row}:E{last_row})"),
        formula(f"=SUM(F{first_row}:F{last_row})"),
        formula(f"=IFERROR(E{row}/F{row},0)"),
        formula(f"=SUM(H{first_row}:H{last_row})"),
        formula(f"=IFERROR(H{row}/F{row},0)"),
        formula(f"=IFERROR(H{row}/E{row},0)"),
        formula(f"=H{row}/(E{row}/1)"),
        formula(f"=E{row}"),
        formula(f"=J{row}"),
        formula(f"=K{row}"),
    ]


def disease_one_day_summary_values(row: int, title: str, start_row: int, end_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        None,
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=SUM(F{start_row}:F{end_row})"),
        formula(f"=IFERROR(E{row}/F{row},0)"),
        formula(f"=SUM(H{start_row}:H{end_row})"),
        formula(f"=IFERROR(H{row}/F{row},0)"),
        formula(f"=IFERROR(H{row}/E{row},0)"),
        formula(f"=H{row}/(E{row}/1)"),
        formula(f"=E{row}"),
        formula(f"=J{row}"),
        formula(f"=K{row}"),
    ]


def format_disease_value_rows(doc: FeishuDoc, target_sheet_id: str, start_row: int, end_row: int) -> None:
    append_style(doc, f"{target_sheet_id}!E{start_row}:N{end_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!F{start_row}:F{end_row}", INTEGER_STYLE)


def style_disease_day_block(
    doc: FeishuDoc,
    target_sheet_id: str,
    start_row: int,
    disease_count: int,
) -> None:
    end_row = start_row + disease_count - 1
    for column in ("A", "B", "C", "L", "M", "N"):
        merge_cells(doc, f"{target_sheet_id}!{column}{start_row}:{column}{end_row}")
    append_style(doc, f"{target_sheet_id}!A{start_row}:N{end_row}", NORMAL_ROW_STYLE)
    format_disease_value_rows(doc, target_sheet_id, start_row, end_row)


def style_disease_summary(doc: FeishuDoc, target_sheet_id: str, row: int) -> None:
    merge_cells(doc, f"{target_sheet_id}!A{row}:D{row}")
    append_style(doc, f"{target_sheet_id}!A{row}:N{row}", SUMMARY_STYLE)
    format_disease_value_rows(doc, target_sheet_id, row, row)


def _clear_or_style_blank_tail(
    doc: FeishuDoc,
    target_sheet_id: str,
    start_row: int,
    end_row: int,
    end_column: str,
) -> None:
    try:
        delete_dimension_rows(doc, target_sheet_id, start_row, end_row)
        return
    except FeishuError as exc:
        message = str(exc)
        if "sheetMaxRowCount" in message or "range exceeds grid limits" in message or "row range is invalid" in message:
            return
    append_style(doc, f"{target_sheet_id}!A{start_row}:{end_column}{end_row}", BLANK_TAIL_STYLE)


def prepare_current_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    config: FeishuTencentSheetConfig,
) -> None:
    summary_row = summary_row_for_month(run_date)
    rows = current_month_rows(run_date, today_metrics, config)
    put_values(doc, f"{target_sheet_id}!A2:J{summary_row}", rows)
    style_month_summary(doc, target_sheet_id, summary_row)
    format_value_rows(doc, target_sheet_id, 2, summary_row)

    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, run_date.day + 2, summary_row - 1, False)
    set_rows_visible(doc, target_sheet_id, run_date.day + 1, run_date.day + 1, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
    _clear_or_style_blank_tail(doc, target_sheet_id, summary_row + 1, summary_row + 8, "J")


def prepare_extended_current_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    config: FeishuTencentExtendedSheetConfig,
) -> None:
    summary_row = summary_row_for_month(run_date)
    rows: list[list[Any]] = []
    for offset in range(days_in_month(run_date)):
        row = 2 + offset
        day = run_date.replace(day=1) + timedelta(days=offset)
        if day == run_date:
            rows.append(extended_daily_row(row, today_metrics, config))
        else:
            rows.append(empty_extended_daily_row(row, day, config))
    rows.append(
        extended_summary_row(
            summary_row,
            month_summary_title(run_date),
            2,
            summary_row - 1,
            today_metrics.wallet_balance,
        )
    )
    put_values(doc, f"{target_sheet_id}!A2:O{summary_row}", rows)
    style_extended_summary(doc, target_sheet_id, summary_row)
    format_extended_value_rows(doc, target_sheet_id, 2, summary_row)

    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, run_date.day + 2, summary_row - 1, False)
    set_rows_visible(doc, target_sheet_id, run_date.day + 1, run_date.day + 1, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
    _clear_or_style_blank_tail(doc, target_sheet_id, summary_row + 1, summary_row + 8, "O")


def prepare_balance_current_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    config: FeishuTencentBalanceSheetConfig,
    opening_balance: Decimal,
) -> None:
    # Rongfa's current and future sheets carry the manually maintained grant-compensation column.
    include_grant_compensation = config.doc_key == "荣发"
    summary_row = summary_row_for_month(run_date)
    rows: list[list[Any]] = []
    for offset in range(days_in_month(run_date)):
        row = 2 + offset
        day = run_date.replace(day=1) + timedelta(days=offset)
        if day == run_date:
            rows.append(
                balance_daily_row(
                    row,
                    today_metrics,
                    config,
                    opening_balance=opening_balance,
                    wallet_balance=today_metrics.wallet_balance,
                    include_grant_compensation=include_grant_compensation,
                )
            )
        else:
            rows.append(empty_balance_daily_row(row, day, config, include_grant_compensation=include_grant_compensation))
    rows.append(
        balance_summary_row(
            summary_row,
            month_summary_title(run_date),
            2,
            summary_row - 1,
            include_grant_compensation=include_grant_compensation,
        )
    )
    end_column = "P" if include_grant_compensation else "O"
    put_values(doc, f"{target_sheet_id}!A2:{end_column}{summary_row}", rows)
    style_balance_summary(doc, target_sheet_id, summary_row, include_grant_compensation=include_grant_compensation)
    format_balance_value_rows(doc, target_sheet_id, 2, summary_row, include_grant_compensation=include_grant_compensation)

    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, run_date.day + 2, summary_row - 1, False)
    set_rows_visible(doc, target_sheet_id, run_date.day + 1, run_date.day + 1, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
    _clear_or_style_blank_tail(doc, target_sheet_id, summary_row + 1, summary_row + 8, end_column)


def prepare_cash_account_current_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    config: FeishuTencentCashAccountSheetConfig,
    *,
    opening_cash_balance: Decimal,
    opening_account_balance: Decimal,
    previous_cash_recharge: Decimal,
    previous_account_recharge: Decimal,
) -> None:
    summary_row = summary_row_for_month(run_date)
    rows: list[list[Any]] = []
    for offset in range(days_in_month(run_date)):
        row = 2 + offset
        day = run_date.replace(day=1) + timedelta(days=offset)
        if day == run_date:
            rows.append(
                cash_account_daily_row(
                    row,
                    today_metrics,
                    config,
                    opening_cash_balance=opening_cash_balance,
                    opening_account_balance=opening_account_balance,
                    previous_cash_recharge=previous_cash_recharge,
                    previous_account_recharge=previous_account_recharge,
                )
            )
        else:
            rows.append(empty_cash_account_daily_row(row, day, config))
    rows.append(cash_account_summary_row(summary_row, month_summary_title(run_date), 2, summary_row - 1))
    put_values(doc, f"{target_sheet_id}!A2:O{summary_row}", rows)
    style_cash_account_summary(doc, target_sheet_id, summary_row)
    format_cash_account_value_rows(doc, target_sheet_id, 2, summary_row)

    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, run_date.day + 2, summary_row - 1, False)
    set_rows_visible(doc, target_sheet_id, run_date.day + 1, run_date.day + 1, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
    _clear_or_style_blank_tail(doc, target_sheet_id, summary_row + 1, summary_row + 8, "O")


def prepare_disease_current_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DiseaseDailyMetrics,
    config: FeishuTencentDiseaseSheetConfig,
) -> None:
    disease_count = len(config.diseases)
    target_summary_row = disease_month_summary_row(run_date, disease_count)
    source_summary_row = summary_row_for_existing_disease_sheet(doc, target_sheet_id)
    if source_summary_row and source_summary_row != target_summary_row:
        delete_dimension_rows(doc, target_sheet_id, target_summary_row, source_summary_row)
        insert_dimension_rows(doc, target_sheet_id, target_summary_row - 1, target_summary_row, inherit_style="BEFORE")

    rows: list[list[Any]] = []
    for offset in range(days_in_month(run_date)):
        day = run_date.replace(day=1) + timedelta(days=offset)
        block_metrics = today_metrics if day == run_date else empty_disease_metrics(day, config)
        rows.extend(disease_daily_rows(disease_block_start_row(day.day, disease_count), block_metrics, config))
    rows.append(disease_month_summary_values(target_summary_row, month_summary_title(run_date), 2, target_summary_row - 1))
    put_values(doc, f"{target_sheet_id}!A2:N{target_summary_row}", rows)

    style_disease_summary(doc, target_sheet_id, target_summary_row)
    format_disease_value_rows(doc, target_sheet_id, 2, target_summary_row)
    if run_date.day < days_in_month(run_date):
        first_future = disease_block_start_row(run_date.day + 1, disease_count)
        set_rows_visible(doc, target_sheet_id, first_future, target_summary_row - 1, False)
    today_start = disease_block_start_row(run_date.day, disease_count)
    set_rows_visible(doc, target_sheet_id, today_start, today_start + disease_count - 1, True)
    set_rows_visible(doc, target_sheet_id, target_summary_row, target_summary_row, True)
    _clear_or_style_blank_tail(doc, target_sheet_id, target_summary_row + 1, target_summary_row + 8, "N")


def summary_row_for_existing_disease_sheet(doc: FeishuDoc, target_sheet_id: str) -> int | None:
    values = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:A150",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    rows = ((values.get("data") or {}).get("valueRange") or {}).get("values") or []
    for index, row in enumerate(rows, start=1):
        value = row[0] if row else None
        if isinstance(value, str) and value.endswith("月数据汇总"):
            return index
    return None


def rebuild_extended_previous_month_tail(
    doc: FeishuDoc,
    source_sheet_id: str,
    previous_month_day: date,
    previous_metrics: DailyMetrics,
    today_metrics: DailyMetrics,
    config: FeishuTencentExtendedSheetConfig,
) -> None:
    previous_summary_row = summary_row_for_month(previous_month_day)
    previous_last_day_row = previous_summary_row - 1
    next_day_row = previous_summary_row + 1
    next_summary_row = previous_summary_row + 2
    existing_previous_wallet = displayed_decimal(doc, source_sheet_id, f"O{previous_last_day_row}")
    previous_wallet = (
        previous_metrics.wallet_balance
        if previous_metrics.wallet_balance is not None
        else existing_previous_wallet
    )

    put_values(
        doc,
        f"{source_sheet_id}!A{previous_last_day_row}:O{previous_last_day_row}",
        [extended_daily_row(previous_last_day_row, previous_metrics, config, wallet_fallback=previous_wallet)],
    )

    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_summary_row, True)
    try:
        delete_dimension_rows(doc, source_sheet_id, previous_summary_row, next_summary_row)
    except FeishuError:
        pass
    insert_dimension_rows(
        doc,
        source_sheet_id,
        previous_summary_row - 1,
        next_summary_row,
        inherit_style="BEFORE",
    )
    put_values(
        doc,
        f"{source_sheet_id}!A{previous_summary_row}:O{next_summary_row}",
        [
            extended_summary_row(
                previous_summary_row,
                month_summary_title(previous_month_day),
                2,
                previous_last_day_row,
                previous_wallet,
            ),
            extended_daily_row(next_day_row, today_metrics, config),
            extended_one_day_summary_row(
                next_summary_row,
                month_summary_title(today_metrics.day),
                next_day_row,
                today_metrics.wallet_balance,
            ),
        ],
    )
    style_extended_summary(doc, source_sheet_id, previous_summary_row)
    style_extended_summary(doc, source_sheet_id, next_summary_row)
    format_extended_value_rows(doc, source_sheet_id, previous_summary_row, next_summary_row)
    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_summary_row, True)


























def preserve_formula_or_value(value: Any) -> Any:
    text = rich_cell_text(value)
    if isinstance(value, dict) and value.get("type") == "formula":
        return value
    if text.startswith("="):
        static_value = static_numeric_formula_value(text)
        if static_value is not None:
            return numeric(static_value)
        return formula(text)
    return value


def static_numeric_formula_value(text: str) -> Decimal | None:
    expression = text.lstrip("=").replace(",", "").strip()
    if not expression or not re.fullmatch(r"[0-9.+\-\s]+", expression):
        return None
    tokens = [match.group(0).replace(" ", "") for match in re.finditer(r"[+-]?\s*\d+(?:\.\d+)?", expression)]
    if not tokens:
        return None
    compact_tokens = "".join(tokens)
    compact_expression = re.sub(r"\s+", "", expression)
    if compact_tokens != compact_expression:
        return None
    total = Decimal("0")
    for token in tokens:
        total += Decimal(token)
    return total








def rebuild_balance_previous_month_tail(
    doc: FeishuDoc,
    source_sheet_id: str,
    previous_month_day: date,
    previous_metrics: DailyMetrics,
    today_metrics: DailyMetrics,
    config: FeishuTencentBalanceSheetConfig,
) -> None:
    include_grant_compensation = _balance_sheet_has_grant_compensation_column(doc, source_sheet_id)
    end_column = "O" if include_grant_compensation else "N"
    previous_summary_row = summary_row_for_month(previous_month_day)
    previous_last_day_row = previous_summary_row - 1
    next_day_row = previous_summary_row + 1
    next_summary_row = previous_summary_row + 2

    previous_wallet = displayed_decimal(doc, source_sheet_id, f"N{previous_last_day_row}")

    put_values(
        doc,
        f"{source_sheet_id}!A{previous_last_day_row}:{end_column}{previous_last_day_row}",
        [balance_daily_row(
            previous_last_day_row,
            previous_metrics,
            config,
            wallet_balance=previous_wallet,
            include_grant_compensation=include_grant_compensation,
        )],
    )

    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_summary_row, True)
    try:
        delete_dimension_rows(doc, source_sheet_id, previous_summary_row, next_summary_row)
    except FeishuError:
        pass
    insert_dimension_rows(
        doc,
        source_sheet_id,
        previous_summary_row - 1,
        next_summary_row,
        inherit_style="BEFORE",
    )
    put_values(
        doc,
        f"{source_sheet_id}!A{previous_summary_row}:{end_column}{next_summary_row}",
        [
            balance_summary_row(
                previous_summary_row,
                month_summary_title(previous_month_day),
                2,
                previous_last_day_row,
                include_grant_compensation=include_grant_compensation,
            ),
            balance_daily_row(
                next_day_row,
                today_metrics,
                config,
                wallet_balance=today_metrics.wallet_balance,
                include_grant_compensation=include_grant_compensation,
            ),
            balance_one_day_summary_row(
                next_summary_row,
                month_summary_title(today_metrics.day),
                next_day_row,
                include_grant_compensation=include_grant_compensation,
            ),
        ],
    )
    style_balance_summary(doc, source_sheet_id, previous_summary_row, include_grant_compensation=include_grant_compensation)
    style_balance_summary(doc, source_sheet_id, next_summary_row, include_grant_compensation=include_grant_compensation)
    format_balance_value_rows(doc, source_sheet_id, previous_summary_row, next_summary_row, include_grant_compensation=include_grant_compensation)
    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_summary_row, True)


def rebuild_cash_account_previous_month_tail(
    doc: FeishuDoc,
    source_sheet_id: str,
    previous_month_day: date,
    previous_metrics: DailyMetrics,
    today_metrics: DailyMetrics,
    config: FeishuTencentCashAccountSheetConfig,
) -> None:
    previous_summary_row = summary_row_for_month(previous_month_day)
    previous_last_day_row = previous_summary_row - 1
    next_day_row = previous_summary_row + 1
    next_summary_row = previous_summary_row + 2

    put_values(
        doc,
        f"{source_sheet_id}!A{previous_last_day_row}:O{previous_last_day_row}",
        [cash_account_daily_row(previous_last_day_row, previous_metrics, config)],
    )

    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_summary_row, True)
    try:
        delete_dimension_rows(doc, source_sheet_id, previous_summary_row, next_summary_row)
    except FeishuError:
        pass
    insert_dimension_rows(
        doc,
        source_sheet_id,
        previous_summary_row - 1,
        next_summary_row,
        inherit_style="BEFORE",
    )
    put_values(
        doc,
        f"{source_sheet_id}!A{previous_summary_row}:O{next_summary_row}",
        [
            cash_account_summary_row(previous_summary_row, month_summary_title(previous_month_day), 2, previous_last_day_row),
            cash_account_daily_row(
                next_day_row,
                today_metrics,
                config,
                opening_cash_balance=Decimal(0),
                opening_account_balance=Decimal(0),
                previous_cash_recharge=0,
                previous_account_recharge=0,
            ),
            cash_account_one_day_summary_row(next_summary_row, month_summary_title(today_metrics.day), next_day_row),
        ],
    )
    put_values(
        doc,
        f"{source_sheet_id}!N{next_day_row}:O{next_day_row}",
        [[
            formula(f"=N{previous_last_day_row}-G{next_day_row}+D{next_day_row}"),
            formula(f"=O{previous_last_day_row}-F{next_day_row}+E{next_day_row}"),
        ]],
    )
    style_cash_account_summary(doc, source_sheet_id, previous_summary_row)
    style_cash_account_summary(doc, source_sheet_id, next_summary_row)
    format_cash_account_value_rows(doc, source_sheet_id, previous_summary_row, next_summary_row)
    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_summary_row, True)


def rebuild_disease_previous_month_tail(
    doc: FeishuDoc,
    source_sheet_id: str,
    previous_month_day: date,
    previous_metrics: DiseaseDailyMetrics,
    today_metrics: DiseaseDailyMetrics,
    config: FeishuTencentDiseaseSheetConfig,
) -> None:
    disease_count = len(config.diseases)
    previous_summary_row = disease_month_summary_row(previous_month_day, disease_count)
    previous_last_start = disease_block_start_row(previous_month_day.day, disease_count)
    previous_last_end = previous_last_start + disease_count - 1
    next_day_start = previous_summary_row + 1
    next_day_end = next_day_start + disease_count - 1
    next_month_summary = next_day_end + 1

    put_values(
        doc,
        f"{source_sheet_id}!A{previous_last_start}:N{previous_last_end}",
        disease_daily_rows(previous_last_start, previous_metrics, config),
    )

    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_month_summary, True)
    try:
        delete_dimension_rows(doc, source_sheet_id, previous_summary_row, next_month_summary)
    except FeishuError:
        pass
    insert_dimension_rows(
        doc,
        source_sheet_id,
        previous_summary_row - 1,
        next_month_summary,
        inherit_style="BEFORE",
    )
    put_values(
        doc,
        f"{source_sheet_id}!A{previous_summary_row}:N{next_month_summary}",
        [
            disease_month_summary_values(
                previous_summary_row,
                month_summary_title(previous_month_day),
                2,
                previous_last_end,
            ),
            *disease_daily_rows(next_day_start, today_metrics, config),
            disease_one_day_summary_values(
                next_month_summary,
                month_summary_title(today_metrics.day),
                next_day_start,
                next_day_end,
            ),
        ],
    )
    style_disease_summary(doc, source_sheet_id, previous_summary_row)
    style_disease_day_block(doc, source_sheet_id, next_day_start, disease_count)
    style_disease_summary(doc, source_sheet_id, next_month_summary)
    format_disease_value_rows(doc, source_sheet_id, previous_summary_row, next_month_summary)
    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_month_summary, True)


def rebuild_previous_month_tail(
    doc: FeishuDoc,
    source_sheet_id: str,
    previous_month_day: date,
    previous_metrics: DailyMetrics,
    today_metrics: DailyMetrics,
    config: FeishuTencentSheetConfig,
) -> None:
    previous_summary_row = summary_row_for_month(previous_month_day)
    previous_last_day_row = previous_summary_row - 1
    next_day_row = previous_summary_row + 1
    next_summary_row = previous_summary_row + 2

    put_values(
        doc,
        f"{source_sheet_id}!A{previous_last_day_row}:J{previous_last_day_row}",
        [daily_row(previous_last_day_row, previous_metrics, config)],
    )

    # Delete and reinsert these rows so the next-month day inherits the real
    # date display format from the previous month's last day.
    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_summary_row, True)
    delete_dimension_rows(doc, source_sheet_id, previous_summary_row, next_summary_row)
    insert_dimension_rows(
        doc,
        source_sheet_id,
        previous_summary_row - 1,
        next_summary_row,
        inherit_style="BEFORE",
    )

    put_values(
        doc,
        f"{source_sheet_id}!A{previous_summary_row}:J{next_summary_row}",
        [
            month_summary_row(previous_summary_row, month_summary_title(previous_month_day), 2, previous_last_day_row),
            daily_row(next_day_row, today_metrics, config),
            one_day_summary_row(next_summary_row, month_summary_title(today_metrics.day), next_day_row),
        ],
    )
    style_month_summary(doc, source_sheet_id, previous_summary_row)
    style_month_summary(doc, source_sheet_id, next_summary_row)
    format_value_rows(doc, source_sheet_id, previous_summary_row, next_summary_row)
    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_summary_row, True)


def _formatted_dates(doc: FeishuDoc, sheet: str, start_row: int, end_row: int) -> list[list[Any]]:
    payload = get_values_payload(
        doc,
        f"{sheet}!A{start_row}:A{end_row}",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    return ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []


def multi_day_start_row(day_of_month: int, channel_count: int) -> int:
    return 2 + (day_of_month - 1) * (channel_count + 1)


def multi_day_summary_row(day_of_month: int, channel_count: int) -> int:
    return multi_day_start_row(day_of_month, channel_count) + channel_count


def multi_month_summary_row(day: date, channel_count: int) -> int:
    return 2 + days_in_month(day) * (channel_count + 1)


def multi_channel_daily_rows(
    start_row: int,
    metrics: ChannelDailyMetrics,
    config: FeishuTencentMultiChannelSheetConfig,
    *,
    display_date_with_formula: bool = False,
) -> list[list[Any]]:
    rows: list[list[Any]] = []
    for index, channel in enumerate(config.channels):
        row = start_row + index
        item = metrics.channels[index]
        rows.append([
            text_date(metrics.day) if index == 0 and display_date_with_formula else (excel_serial(metrics.day) if index == 0 else None),
            config.product_name if index == 0 else None,
            channel.media_name,
            numeric(item.cost),
            numeric(item.orders),
            formula(f"=IFERROR(D{row}/E{row},0)"),
            numeric(item.gmv),
            formula(f"=IFERROR(G{row}/E{row},0)"),
            formula(f"=IFERROR(G{row}/D{row},0)"),
            formula(f"=G{row}/(D{row}/1.02)"),
        ])
    summary_row = start_row + len(config.channels)
    first_channel_row = start_row
    last_channel_row = start_row + len(config.channels) - 1
    rows.append([
        "数据汇总",
        None,
        None,
        formula(f"=SUM(D{first_channel_row}:D{last_channel_row})"),
        formula(f"=SUM(E{first_channel_row}:E{last_channel_row})"),
        formula(f"=IFERROR(D{summary_row}/E{summary_row},0)"),
        formula(f"=SUM(G{first_channel_row}:G{last_channel_row})"),
        formula(f"=IFERROR(G{summary_row}/E{summary_row},0)"),
        formula(f"=IFERROR(G{summary_row}/D{summary_row},0)"),
        formula(f"=G{summary_row}/(D{summary_row}/1.02)"),
    ])
    return rows


def empty_channel_metrics(
    day: date,
    config: FeishuTencentMultiChannelSheetConfig,
) -> ChannelDailyMetrics:
    zero = tuple(
        DailyMetrics(day=day, cost=Decimal("0"), orders=Decimal("0"), gmv=Decimal("0"))
        for _channel in config.channels
    )
    return ChannelDailyMetrics(day=day, channels=zero)


def multi_month_summary_values(
    row: int,
    title: str,
    first_row: int,
    last_daily_summary_row: int,
) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=SUM(D{first_row}:D{last_daily_summary_row})/2"),
        formula(f"=SUM(E{first_row}:E{last_daily_summary_row})/2"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=SUM(G{first_row}:G{last_daily_summary_row})/2"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
    ]


def multi_one_day_summary_values(row: int, title: str, source_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        formula(f"=D{source_row}"),
        formula(f"=E{source_row}"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=G{source_row}"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=G{row}/(D{row}/1.02)"),
    ]


def style_multi_day_block(
    doc: FeishuDoc,
    target_sheet_id: str,
    start_row: int,
    channel_count: int,
) -> None:
    first_row = start_row
    last_channel_row = start_row + channel_count - 1
    summary_row = start_row + channel_count
    merge_cells(doc, f"{target_sheet_id}!A{first_row}:A{last_channel_row}")
    merge_cells(doc, f"{target_sheet_id}!B{first_row}:B{last_channel_row}")
    merge_cells(doc, f"{target_sheet_id}!A{summary_row}:C{summary_row}")
    append_style(doc, f"{target_sheet_id}!A{first_row}:J{last_channel_row}", NORMAL_ROW_STYLE)
    append_style(doc, f"{target_sheet_id}!A{summary_row}:J{summary_row}", DAILY_SUMMARY_STYLE)
    format_value_rows(doc, target_sheet_id, first_row, summary_row)


def prepare_multi_channel_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: ChannelDailyMetrics,
    config: FeishuTencentMultiChannelSheetConfig,
) -> None:
    channel_count = len(config.channels)
    target_summary_row = multi_month_summary_row(run_date, channel_count)
    source_summary_row = summary_row_for_existing_multi_sheet(doc, target_sheet_id, channel_count)
    if source_summary_row and source_summary_row != target_summary_row:
        delete_dimension_rows(doc, target_sheet_id, target_summary_row, source_summary_row)
        insert_dimension_rows(doc, target_sheet_id, target_summary_row - 1, target_summary_row, inherit_style="BEFORE")

    rows: list[list[Any]] = []
    for offset in range(days_in_month(run_date)):
        day = run_date.replace(day=1) + timedelta(days=offset)
        day_metrics = today_metrics if day == run_date else empty_channel_metrics(day, config)
        rows.extend(multi_channel_daily_rows(multi_day_start_row(day.day, channel_count), day_metrics, config))
    rows.append(
        multi_month_summary_values(
            target_summary_row,
            month_summary_title(run_date),
            2,
            target_summary_row - 1,
        )
    )
    put_values(doc, f"{target_sheet_id}!A2:J{target_summary_row}", rows)

    style_month_summary(doc, target_sheet_id, target_summary_row)
    format_value_rows(doc, target_sheet_id, 2, target_summary_row)
    if run_date.day < days_in_month(run_date):
        first_future = multi_day_start_row(run_date.day + 1, channel_count)
        set_rows_visible(doc, target_sheet_id, first_future, target_summary_row - 1, False)
    today_start = multi_day_start_row(run_date.day, channel_count)
    set_rows_visible(doc, target_sheet_id, today_start, today_start + channel_count, True)
    set_rows_visible(doc, target_sheet_id, target_summary_row, target_summary_row, True)
    _clear_or_style_blank_tail(doc, target_sheet_id, target_summary_row + 1, target_summary_row + 8, "J")


def summary_row_for_existing_multi_sheet(doc: FeishuDoc, target_sheet_id: str, channel_count: int) -> int | None:
    values = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:A140",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    rows = ((values.get("data") or {}).get("valueRange") or {}).get("values") or []
    for index, row in enumerate(rows, start=1):
        value = row[0] if row else None
        if isinstance(value, str) and value.endswith("月数据汇总"):
            return index
    # Fallback for copied sheets whose first month summary was hidden beyond the read window.
    return multi_month_summary_row(date.today().replace(day=1), channel_count)


def rebuild_multi_previous_month_tail(
    doc: FeishuDoc,
    source_sheet_id: str,
    previous_month_day: date,
    previous_metrics: ChannelDailyMetrics,
    today_metrics: ChannelDailyMetrics,
    config: FeishuTencentMultiChannelSheetConfig,
) -> None:
    channel_count = len(config.channels)
    previous_summary_row = multi_month_summary_row(previous_month_day, channel_count)
    previous_last_start = multi_day_start_row(previous_month_day.day, channel_count)
    previous_last_summary = multi_day_summary_row(previous_month_day.day, channel_count)
    next_day_start = previous_summary_row + 1
    next_day_summary = next_day_start + channel_count
    next_month_summary = next_day_summary + 1

    put_values(
        doc,
        f"{source_sheet_id}!A{previous_last_start}:J{previous_last_summary}",
        multi_channel_daily_rows(previous_last_start, previous_metrics, config),
    )

    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_month_summary, True)
    try:
        delete_dimension_rows(doc, source_sheet_id, previous_summary_row, next_month_summary)
    except FeishuError:
        pass
    insert_dimension_rows(
        doc,
        source_sheet_id,
        previous_summary_row - 1,
        next_month_summary,
        inherit_style="BEFORE",
    )
    put_values(
        doc,
        f"{source_sheet_id}!A{previous_summary_row}:J{next_month_summary}",
        [
            multi_month_summary_values(
                previous_summary_row,
                month_summary_title(previous_month_day),
                2,
                previous_last_summary,
            ),
            *multi_channel_daily_rows(
                next_day_start,
                today_metrics,
                config,
                display_date_with_formula=True,
            ),
            multi_one_day_summary_values(next_month_summary, month_summary_title(today_metrics.day), next_day_summary),
        ],
    )
    style_month_summary(doc, source_sheet_id, previous_summary_row)
    style_multi_day_block(doc, source_sheet_id, next_day_start, channel_count)
    style_month_summary(doc, source_sheet_id, next_month_summary)
    format_value_rows(doc, source_sheet_id, previous_summary_row, next_month_summary)
    set_rows_visible(doc, source_sheet_id, previous_summary_row, next_month_summary, True)


def run_month_start_rollover(
    *,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentSheetConfig = RUILONGAN_CONFIG,
    force: bool = False,
) -> dict[str, Any]:
    if run_date.day != 1 and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "不是每月 1 号，跳过跨月建表。",
            "run_date": run_date.isoformat(),
        }

    doc = _doc_for_config(config)
    previous_month_day = run_date - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, month_title(previous_month_day))
    if not previous_sheet:
        raise FeishuError(f"未找到上月工作表：{month_title(previous_month_day)}")
    previous_sheet_id = sheet_id(previous_sheet)
    current_sheet_id = ensure_month_sheet(doc, previous_sheet_id, run_date)

    prepare_current_month_sheet(doc, current_sheet_id, run_date, today_metrics, config)
    rebuild_previous_month_tail(
        doc,
        previous_sheet_id,
        previous_month_day,
        previous_metrics,
        today_metrics,
        config,
    )

    previous_summary_row = summary_row_for_month(previous_month_day)
    current_summary_row = summary_row_for_month(run_date)
    return {
        "ok": True,
        "skipped": False,
        "doc": doc.name,
        "previous_sheet_id": previous_sheet_id,
        "current_sheet_id": current_sheet_id,
        "previous_sheet": month_title(previous_month_day),
        "current_sheet": month_title(run_date),
        "previous_formatted_dates": _formatted_dates(
            doc,
            previous_sheet_id,
            previous_summary_row - 1,
            previous_summary_row + 2,
        ),
        "current_summary_row": current_summary_row,
    }


def metrics_from_tencent_report(report: dict[str, Any], report_name: str, target_index: int, mapped_day: date) -> DailyMetrics:
    try:
        daily = report["daily_results"][target_index]
    except (KeyError, IndexError) as exc:
        raise FeishuError("腾讯日报结果缺少今天/昨天数据。") from exc

    for item in daily.get("reports") or []:
        if item.get("name") == report_name:
            return DailyMetrics(
                day=mapped_day,
                cost=decimal_metric(item.get("cost")),
                orders=decimal_metric(item.get("orders")),
                gmv=decimal_metric(item.get("gmv")),
            )
    raise FeishuError(f"腾讯日报结果中未找到标签：{report_name}")


def run_rollover_from_tencent_report(
    report: dict[str, Any],
    *,
    run_date: date,
    config: FeishuTencentSheetConfig = RUILONGAN_CONFIG,
    force: bool = False,
) -> dict[str, Any]:
    today_metrics = metrics_from_tencent_report(report, config.report_name, 0, run_date)
    previous_metrics = metrics_from_tencent_report(report, config.report_name, 1, run_date - timedelta(days=1))
    return run_month_start_rollover(
        run_date=run_date,
        today_metrics=today_metrics,
        previous_metrics=previous_metrics,
        config=config,
        force=force,
    )


def channel_metrics_from_tencent_report(
    report: dict[str, Any],
    config: FeishuTencentMultiChannelSheetConfig,
    target_index: int,
    mapped_day: date,
) -> ChannelDailyMetrics:
    try:
        daily = report["daily_results"][target_index]
    except (KeyError, IndexError) as exc:
        raise FeishuError("腾讯日报结果缺少今天/昨天数据。") from exc

    report_items = {item.get("name"): item for item in daily.get("reports") or []}
    metrics = []
    for channel in config.channels:
        item = report_items.get(channel.report_name)
        if not item:
            raise FeishuError(f"腾讯日报结果中未找到标签：{channel.report_name}")
        metrics.append(
            DailyMetrics(
                day=mapped_day,
                cost=decimal_metric(item.get("cost")),
                orders=decimal_metric(item.get("orders")),
                gmv=decimal_metric(item.get("gmv")),
            )
        )
    return ChannelDailyMetrics(day=mapped_day, channels=tuple(metrics))


def run_multi_channel_month_start_rollover(
    *,
    run_date: date,
    today_metrics: ChannelDailyMetrics,
    previous_metrics: ChannelDailyMetrics,
    config: FeishuTencentMultiChannelSheetConfig,
    force: bool = False,
) -> dict[str, Any]:
    if run_date.day != 1 and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "不是每月 1 号，跳过跨月建表。",
            "run_date": run_date.isoformat(),
        }

    doc = _doc_for_config(FeishuTencentSheetConfig(config.doc_key, config.channels[0].report_name, config.product_name))
    previous_month_day = run_date - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, month_title(previous_month_day))
    if not previous_sheet:
        raise FeishuError(f"未找到上月工作表：{month_title(previous_month_day)}")
    previous_sheet_id = sheet_id(previous_sheet)
    current_sheet_id = ensure_month_sheet(doc, previous_sheet_id, run_date)

    prepare_multi_channel_month_sheet(doc, current_sheet_id, run_date, today_metrics, config)
    rebuild_multi_previous_month_tail(
        doc,
        previous_sheet_id,
        previous_month_day,
        previous_metrics,
        today_metrics,
        config,
    )

    channel_count = len(config.channels)
    previous_summary_row = multi_month_summary_row(previous_month_day, channel_count)
    current_summary_row = multi_month_summary_row(run_date, channel_count)
    return {
        "ok": True,
        "skipped": False,
        "doc": doc.name,
        "previous_sheet_id": previous_sheet_id,
        "current_sheet_id": current_sheet_id,
        "previous_sheet": month_title(previous_month_day),
        "current_sheet": month_title(run_date),
        "previous_formatted_dates": _formatted_dates(
            doc,
            previous_sheet_id,
            previous_summary_row - 3,
            previous_summary_row + 4,
        ),
        "current_summary_row": current_summary_row,
    }


def run_multi_channel_rollover_from_tencent_report(
    report: dict[str, Any],
    *,
    run_date: date,
    config: FeishuTencentMultiChannelSheetConfig = CAO_QINGHUA_CONFIG,
    force: bool = False,
) -> dict[str, Any]:
    today_metrics = channel_metrics_from_tencent_report(report, config, 0, run_date)
    previous_metrics = channel_metrics_from_tencent_report(report, config, 1, run_date - timedelta(days=1))
    return run_multi_channel_month_start_rollover(
        run_date=run_date,
        today_metrics=today_metrics,
        previous_metrics=previous_metrics,
        config=config,
        force=force,
    )


def disease_metrics_from_tencent_report(
    report: dict[str, Any],
    config: FeishuTencentDiseaseSheetConfig,
    target_index: int,
    mapped_day: date,
) -> DiseaseDailyMetrics:
    try:
        daily = report["daily_results"][target_index]
    except (KeyError, IndexError) as exc:
        raise FeishuError("腾讯日报结果缺少今天/昨天数据。") from exc

    report_items = daily.get("reports") or []
    metrics = []
    for disease in config.diseases:
        prefix = f"{config.report_name}{disease}"
        item = next(
            (
                candidate
                for candidate in report_items
                if str(candidate.get("name") or "") == prefix
                or str(candidate.get("name") or "").startswith(f"{prefix}（")
            ),
            None,
        )
        if not item:
            raise FeishuError(f"腾讯日报结果中未找到病种：{prefix}")
        metrics.append(
            DailyMetrics(
                day=mapped_day,
                cost=decimal_metric(item.get("cost")),
                orders=decimal_metric(item.get("orders")),
                gmv=decimal_metric(item.get("gmv")),
            )
        )
    return DiseaseDailyMetrics(day=mapped_day, diseases=tuple(metrics))


def run_disease_month_start_rollover(
    *,
    run_date: date,
    today_metrics: DiseaseDailyMetrics,
    previous_metrics: DiseaseDailyMetrics,
    config: FeishuTencentDiseaseSheetConfig,
    force: bool = False,
) -> dict[str, Any]:
    if run_date.day != 1 and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "不是每月 1 号，跳过跨月建表。",
            "run_date": run_date.isoformat(),
        }

    doc = _doc_for_config(FeishuTencentSheetConfig(config.doc_key, config.report_name, config.product_name))
    previous_month_day = run_date - timedelta(days=1)
    previous_title = suffixed_month_title(previous_month_day, config.sheet_title_suffix)
    current_title = suffixed_month_title(run_date, config.sheet_title_suffix)
    previous_sheet = find_sheet_by_title(doc, previous_title)
    if not previous_sheet:
        raise FeishuError(f"未找到上月工作表：{previous_title}")
    previous_sheet_id = sheet_id(previous_sheet)
    current_sheet_id = ensure_sheet_with_title(doc, previous_sheet_id, current_title)

    prepare_disease_current_month_sheet(doc, current_sheet_id, run_date, today_metrics, config)
    rebuild_disease_previous_month_tail(
        doc,
        previous_sheet_id,
        previous_month_day,
        previous_metrics,
        today_metrics,
        config,
    )

    disease_count = len(config.diseases)
    previous_summary_row = disease_month_summary_row(previous_month_day, disease_count)
    current_summary_row = disease_month_summary_row(run_date, disease_count)
    return {
        "ok": True,
        "skipped": False,
        "doc": doc.name,
        "previous_sheet_id": previous_sheet_id,
        "current_sheet_id": current_sheet_id,
        "previous_sheet": previous_title,
        "current_sheet": current_title,
        "previous_formatted_dates": _formatted_dates(
            doc,
            previous_sheet_id,
            previous_summary_row - disease_count,
            previous_summary_row + disease_count + 1,
        ),
        "current_summary_row": current_summary_row,
    }


def run_disease_rollover_from_tencent_report(
    report: dict[str, Any],
    *,
    run_date: date,
    config: FeishuTencentDiseaseSheetConfig = ZHENSHUFU_CONFIG,
    force: bool = False,
) -> dict[str, Any]:
    today_metrics = disease_metrics_from_tencent_report(report, config, 0, run_date)
    previous_metrics = disease_metrics_from_tencent_report(report, config, 1, run_date - timedelta(days=1))
    return run_disease_month_start_rollover(
        run_date=run_date,
        today_metrics=today_metrics,
        previous_metrics=previous_metrics,
        config=config,
        force=force,
    )


def extended_metrics_from_tencent_report(
    report: dict[str, Any],
    report_name: str,
    target_index: int,
    mapped_day: date,
) -> DailyMetrics:
    try:
        daily = report["daily_results"][target_index]
    except (KeyError, IndexError) as exc:
        raise FeishuError("腾讯日报结果缺少今天/昨天数据。") from exc

    for item in daily.get("reports") or []:
        if item.get("name") == report_name:
            return DailyMetrics(
                day=mapped_day,
                cost=decimal_metric(item.get("cost")),
                orders=decimal_metric(item.get("orders")),
                gmv=decimal_metric(item.get("gmv")),
                refund_count=decimal_metric(item.get("refund_count")) if item.get("refund_count") is not None else None,
                refund_gmv=decimal_metric(item.get("refund_gmv")) if item.get("refund_gmv") is not None else None,
                recharge=decimal_metric(item.get("recharge")) if item.get("recharge") is not None else None,
                wallet_balance=decimal_metric(item.get("wallet_balance")) if item.get("wallet_balance") is not None else None,
                grant_compensation=decimal_metric(item.get("grant_compensation")) if item.get("grant_compensation") is not None else None,
            )
    raise FeishuError(f"腾讯日报结果中未找到标签：{report_name}")


def _require_refund_gmv(metrics: DailyMetrics, report_name: str) -> None:
    if metrics.refund_gmv is None:
        raise FeishuError(
            f"腾讯日报未获取到 {report_name} {month_day_label(metrics.day)} 的退货 GMV，已停止同步。"
        )


def _require_rongfa_finance_metrics(metrics: DailyMetrics, report_name: str) -> None:
    if metrics.recharge is None or metrics.grant_compensation is None:
        raise FeishuError(
            f"未获取到 {report_name} {month_day_label(metrics.day)} 的充值/赠款赔付数据，已停止同步。"
        )


def _rongfa_daily_row(day: date) -> int:
    return day.day + 1


def _rongfa_header_row(doc: FeishuDoc, target_sheet_id: str) -> int:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:P5",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    rows = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    expected = {
        "日期": 0,
        "产品": 1,
        "媒体": 2,
        "账户消耗": 3,
        "订单数": 4,
        "前端转化成本": 5,
        "前端GMV": 6,
        "前端客单价": 7,
        "前端ROI": 8,
        "现金ROI": 9,
        "当日退货订单数": 10,
        "当日退货GMV": 11,
        "退货ROI": 12,
        "充值金额": 13,
        "账户余额": 14,
        "赠款赔付": 15,
    }
    for row_number, row in enumerate(rows, start=1):
        if all(len(row) > index and str(row[index] or "").strip() == label for label, index in expected.items()):
            if row_number != 1:
                raise FeishuError(f"荣发表头位于第 {row_number} 行，当前写入逻辑要求首行为表头。")
            return row_number
    raise FeishuError("荣发飞书表头与日报列结构不一致，已停止写入以避免错列。")


def _rongfa_daily_values(
    row: int,
    metrics: DailyMetrics,
    config: FeishuTencentBalanceSheetConfig,
) -> tuple[list[Any], Any]:
    values = [
        excel_serial(metrics.day),
        config.product_name,
        config.media_name,
        numeric(metrics.cost),
        numeric(metrics.orders),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        numeric(metrics.gmv),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=IFERROR(G{row}/(D{row}/1.02),0)"),
        optional_numeric(metrics.refund_count) or 0,
        optional_numeric(metrics.refund_gmv) or 0,
        formula(f"=IFERROR((G{row}-L{row})/(D{row}/1.02),0)"),
        optional_numeric(metrics.recharge) or 0,
    ]
    return values, optional_numeric(metrics.grant_compensation) or 0


def _write_rongfa_daily_row(
    doc: FeishuDoc,
    target_sheet_id: str,
    row: int,
    metrics: DailyMetrics,
    config: FeishuTencentBalanceSheetConfig,
) -> None:
    values, grant_compensation = _rongfa_daily_values(row, metrics, config)
    # The O-column account-balance formula is maintained in the workbook.
    put_values(doc, f"{target_sheet_id}!A{row}:N{row}", [values])
    put_values(doc, f"{target_sheet_id}!P{row}:P{row}", [[grant_compensation]])


def _empty_rongfa_metrics(day: date) -> DailyMetrics:
    return DailyMetrics(
        day=day,
        cost=Decimal("0"),
        orders=Decimal("0"),
        gmv=Decimal("0"),
        refund_count=Decimal("0"),
        refund_gmv=Decimal("0"),
        recharge=Decimal("0"),
        grant_compensation=Decimal("0"),
    )


def _rongfa_month_summary_values(
    row: int,
    title: str,
    start_row: int,
    end_row: int,
) -> tuple[list[Any], Any, Any]:
    values = [
        title,
        None,
        None,
        formula(f"=SUM(D{start_row}:D{end_row})"),
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=IFERROR(D{row}/E{row},0)"),
        formula(f"=SUM(G{start_row}:G{end_row})"),
        formula(f"=IFERROR(G{row}/E{row},0)"),
        formula(f"=IFERROR(G{row}/D{row},0)"),
        formula(f"=IFERROR(G{row}/(D{row}/1.02),0)"),
        formula(f"=SUM(K{start_row}:K{end_row})"),
        formula(f"=SUM(L{start_row}:L{end_row})"),
        formula(f"=IFERROR((G{row}-L{row})/(D{row}/1.02),0)"),
        formula(f"=SUM(N{start_row}:N{end_row})"),
    ]
    return values, formula(f"=O{end_row}"), formula(f"=SUM(P{start_row}:P{end_row})")


def _formatted_date_matches(value: Any, target: date) -> bool:
    if isinstance(value, (int, float)):
        try:
            parsed = date(1899, 12, 30) + timedelta(days=int(value))
            return parsed == target
        except (OverflowError, ValueError):
            return False
    text = str(value or "").strip()
    if not text:
        return False
    match = re.search(r"(?:(\d{4})\s*[-/.年]\s*)?(\d{1,2})\s*[-/.月]\s*(\d{1,2})\s*日?", text)
    if not match:
        return False
    year_text, month_text, day_text = match.groups()
    return int(month_text) == target.month and int(day_text) == target.day and (
        year_text is None or int(year_text) == target.year
    )


def _find_rongfa_daily_row(doc: FeishuDoc, target_sheet_id: str, day: date, config: FeishuTencentBalanceSheetConfig) -> int:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:C200",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    rows = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    last_product = ""
    last_media = ""
    matches: list[int] = []
    for row_number, row in enumerate(rows, start=1):
        date_value = row[0] if row else None
        product = str(row[1] or "").strip() if len(row) > 1 else ""
        media = str(row[2] or "").strip() if len(row) > 2 else ""
        if product:
            last_product = product
        if media:
            last_media = media
        if _formatted_date_matches(date_value, day) and last_product == config.product_name and last_media == config.media_name:
            matches.append(row_number)
    if len(matches) != 1:
        raise FeishuError(
            f"在 {month_title(day)} 中无法唯一定位荣发 {day.month}月{day.day}日的数据行（找到 {len(matches)} 行）。"
        )
    return matches[0]


def _find_rongfa_summary_row_after(
    doc: FeishuDoc,
    target_sheet_id: str,
    data_row: int,
    month_day: date,
) -> int:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A{data_row + 1}:A200",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    rows = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    for offset, row in enumerate(rows, start=1):
        value = str(row[0] or "").strip() if row else ""
        if value.endswith("月数据汇总"):
            return data_row + offset
        if value == "日期":
            break
    raise FeishuError(f"未找到荣发 {month_day.month} 月数据汇总行。")


def _write_rongfa_summary_row(
    doc: FeishuDoc,
    target_sheet_id: str,
    row: int,
    title: str,
    start_row: int,
    end_row: int,
) -> None:
    values, balance_formula, grant_formula = _rongfa_month_summary_values(row, title, start_row, end_row)
    put_values(doc, f"{target_sheet_id}!A{row}:N{row}", [values])
    put_values(doc, f"{target_sheet_id}!O{row}:O{row}", [[balance_formula]])
    put_values(doc, f"{target_sheet_id}!P{row}:P{row}", [[grant_formula]])
    style_balance_summary(doc, target_sheet_id, row, include_grant_compensation=True)


def _append_rongfa_cross_month_row(
    doc: FeishuDoc,
    previous_sheet_id: str,
    previous_day: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentBalanceSheetConfig,
) -> dict[str, Any]:
    previous_row = _find_rongfa_daily_row(doc, previous_sheet_id, previous_day, config)
    _write_rongfa_daily_row(doc, previous_sheet_id, previous_row, previous_metrics, config)
    summary_row = _find_rongfa_summary_row_after(doc, previous_sheet_id, previous_row, previous_day)
    day_row = summary_row + 1
    one_day_summary_row = summary_row + 2
    current_values = get_values_payload(
        doc,
        f"{previous_sheet_id}!A{day_row}:P{one_day_summary_row}",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    tail_rows = ((current_values.get("data") or {}).get("valueRange") or {}).get("values") or []
    already_appended = bool(
        tail_rows
        and tail_rows[0]
        and _formatted_date_matches(tail_rows[0][0], today_metrics.day)
        and len(tail_rows[0]) > 2
        and str(tail_rows[0][1] or "").strip() == config.product_name
        and str(tail_rows[0][2] or "").strip() == config.media_name
    )
    if not already_appended and any(any(cell not in (None, "") for cell in row) for row in tail_rows):
        insert_dimension_rows(
            doc,
            previous_sheet_id,
            summary_row,
            summary_row + 2,
            inherit_style="BEFORE",
        )
    _write_rongfa_daily_row(doc, previous_sheet_id, day_row, today_metrics, config)
    previous_sheet_title = month_title(previous_day)
    put_values(
        doc,
        f"{previous_sheet_id}!O{day_row}:O{day_row}",
        [[formula(f"='{previous_sheet_title}'!O{previous_row}-D{day_row}+N{day_row}")]],
    )
    _write_rongfa_summary_row(
        doc,
        previous_sheet_id,
        one_day_summary_row,
        month_summary_title(today_metrics.day),
        day_row,
        day_row,
    )
    append_style(doc, f"{previous_sheet_id}!A{day_row}:P{day_row}", NORMAL_ROW_STYLE)
    format_balance_value_rows(doc, previous_sheet_id, day_row, day_row, include_grant_compensation=True)
    set_rows_visible(doc, previous_sheet_id, summary_row, one_day_summary_row, True)
    return {"previous_day_row": previous_row, "cross_month_row": day_row, "summary_row": one_day_summary_row}


def _prepare_rongfa_current_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_sheet_id: str,
    previous_day_row: int,
    config: FeishuTencentBalanceSheetConfig,
) -> int:
    _rongfa_header_row(doc, target_sheet_id)
    if run_date.day != 1:
        raise FeishuError("荣发跨月初始化只能用于每月 1 号。")
    summary_row = summary_row_for_month(run_date)
    daily_rows: list[list[Any]] = []
    grant_values: list[list[Any]] = []
    for offset in range(days_in_month(run_date)):
        day = run_date.replace(day=1) + timedelta(days=offset)
        metrics = today_metrics if day == run_date else _empty_rongfa_metrics(day)
        row_number = _rongfa_daily_row(day)
        values, grant = _rongfa_daily_values(row_number, metrics, config)
        daily_rows.append(values)
        grant_values.append([grant])

    last_day_row = summary_row - 1
    put_values(doc, f"{target_sheet_id}!A2:N{last_day_row}", daily_rows)
    put_values(doc, f"{target_sheet_id}!P2:P{last_day_row}", grant_values)
    previous_title = month_title(run_date - timedelta(days=1))
    balance_formulas = [
        [formula(f"='{previous_title}'!O{previous_day_row}-D2+N2")]
    ] + [
        [formula(f"=O{row - 1}-D{row}+N{row}")]
        for row in range(3, last_day_row + 1)
    ]
    put_values(doc, f"{target_sheet_id}!O2:O{last_day_row}", balance_formulas)
    _write_rongfa_summary_row(
        doc,
        target_sheet_id,
        summary_row,
        month_summary_title(run_date),
        2,
        last_day_row,
    )
    format_balance_value_rows(doc, target_sheet_id, 2, summary_row, include_grant_compensation=True)
    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, run_date.day + 2, summary_row - 1, False)
    set_rows_visible(doc, target_sheet_id, run_date.day + 1, run_date.day + 1, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
    return summary_row


def run_extended_month_start_rollover(
    *,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentExtendedSheetConfig,
    force: bool = False,
) -> dict[str, Any]:
    if run_date.day != 1 and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "不是每月 1 号，跳过跨月建表。",
            "run_date": run_date.isoformat(),
        }

    _require_refund_gmv(previous_metrics, config.report_name)
    _require_refund_gmv(today_metrics, config.report_name)

    doc = _doc_for_config(FeishuTencentSheetConfig(config.doc_key, config.report_name, config.product_name))
    previous_month_day = run_date - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, month_title(previous_month_day))
    if not previous_sheet:
        raise FeishuError(f"未找到上月工作表：{month_title(previous_month_day)}")
    previous_sheet_id = sheet_id(previous_sheet)
    current_sheet_id = ensure_month_sheet(doc, previous_sheet_id, run_date)

    prepare_extended_current_month_sheet(doc, current_sheet_id, run_date, today_metrics, config)
    rebuild_extended_previous_month_tail(
        doc,
        previous_sheet_id,
        previous_month_day,
        previous_metrics,
        today_metrics,
        config,
    )

    previous_summary_row = summary_row_for_month(previous_month_day)
    current_summary_row = summary_row_for_month(run_date)
    return {
        "ok": True,
        "skipped": False,
        "doc": doc.name,
        "previous_sheet_id": previous_sheet_id,
        "current_sheet_id": current_sheet_id,
        "previous_sheet": month_title(previous_month_day),
        "current_sheet": month_title(run_date),
        "previous_formatted_dates": _formatted_dates(
            doc,
            previous_sheet_id,
            previous_summary_row - 1,
            previous_summary_row + 2,
        ),
        "current_summary_row": current_summary_row,
    }


def run_extended_rollover_from_tencent_report(
    report: dict[str, Any],
    *,
    run_date: date,
    config: FeishuTencentExtendedSheetConfig,
    force: bool = False,
) -> dict[str, Any]:
    today_metrics = extended_metrics_from_tencent_report(report, config.report_name, 0, run_date)
    previous_metrics = extended_metrics_from_tencent_report(report, config.report_name, 1, run_date - timedelta(days=1))
    return run_extended_month_start_rollover(
        run_date=run_date,
        today_metrics=today_metrics,
        previous_metrics=previous_metrics,
        config=config,
        force=force,
    )




def run_balance_month_start_rollover(
    *,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentBalanceSheetConfig,
    force: bool = False,
) -> dict[str, Any]:
    if run_date.day != 1 and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "不是每月 1 号，跳过跨月建表。",
            "run_date": run_date.isoformat(),
        }

    _require_refund_gmv(previous_metrics, config.report_name)
    _require_refund_gmv(today_metrics, config.report_name)

    doc = _doc_for_config(FeishuTencentSheetConfig(config.doc_key, config.report_name, config.product_name))
    previous_month_day = run_date - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, month_title(previous_month_day))
    if not previous_sheet:
        raise FeishuError(f"未找到上月工作表：{month_title(previous_month_day)}")
    _require_rongfa_finance_metrics(previous_metrics, config.report_name)
    _require_rongfa_finance_metrics(today_metrics, config.report_name)
    previous_sheet_id = sheet_id(previous_sheet)
    _rongfa_header_row(doc, previous_sheet_id)
    previous_last_day_row = _find_rongfa_daily_row(doc, previous_sheet_id, previous_month_day, config)
    current_sheet_id = ensure_month_sheet(doc, previous_sheet_id, run_date)
    current_summary_row = _prepare_rongfa_current_month_sheet(
        doc,
        current_sheet_id,
        run_date,
        today_metrics,
        previous_sheet_id,
        previous_last_day_row,
        config,
    )
    cross_month_result = _append_rongfa_cross_month_row(
        doc,
        previous_sheet_id,
        previous_month_day,
        today_metrics,
        previous_metrics,
        config,
    )
    return {
        "ok": True,
        "skipped": False,
        "doc": doc.name,
        "previous_sheet_id": previous_sheet_id,
        "current_sheet_id": current_sheet_id,
        "previous_sheet": month_title(previous_month_day),
        "current_sheet": month_title(run_date),
        "previous_last_day_row": previous_last_day_row,
        "cross_month": cross_month_result,
        "current_summary_row": current_summary_row,
    }


def run_balance_rollover_from_tencent_report(
    report: dict[str, Any],
    *,
    run_date: date,
    config: FeishuTencentBalanceSheetConfig = RONGFA_CONFIG,
    force: bool = False,
) -> dict[str, Any]:
    today_metrics = extended_metrics_from_tencent_report(report, config.report_name, 0, run_date)
    previous_metrics = extended_metrics_from_tencent_report(report, config.report_name, 1, run_date - timedelta(days=1))
    return run_balance_month_start_rollover(
        run_date=run_date,
        today_metrics=today_metrics,
        previous_metrics=previous_metrics,
        config=config,
        force=force,
    )


def run_cash_account_month_start_rollover(
    *,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentCashAccountSheetConfig,
    force: bool = False,
) -> dict[str, Any]:
    if run_date.day != 1 and not force:
        return {
            "ok": True,
            "skipped": True,
            "reason": "不是每月 1 号，跳过跨月建表。",
            "run_date": run_date.isoformat(),
        }

    doc = _doc_for_config(FeishuTencentSheetConfig(config.doc_key, config.report_name, config.product_name))
    previous_month_day = run_date - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, month_title(previous_month_day))
    if not previous_sheet:
        raise FeishuError(f"未找到上月工作表：{month_title(previous_month_day)}")
    previous_sheet_id = sheet_id(previous_sheet)
    previous_summary_row = summary_row_for_month(previous_month_day)
    previous_last_day_row = previous_summary_row - 1

    previous_cash_balance_base = displayed_decimal(doc, previous_sheet_id, f"N{previous_last_day_row - 1}")
    previous_account_balance_base = displayed_decimal(doc, previous_sheet_id, f"O{previous_last_day_row - 1}")
    last_day_cash_recharge = displayed_decimal(doc, previous_sheet_id, f"D{previous_last_day_row}") or Decimal("0")
    last_day_account_recharge = displayed_decimal(doc, previous_sheet_id, f"E{previous_last_day_row}") or Decimal("0")
    opening_cash_balance = (
        previous_cash_balance_base - (previous_metrics.cost / Decimal("1.02")) + last_day_cash_recharge
        if previous_cash_balance_base is not None
        else displayed_decimal(doc, previous_sheet_id, f"N{previous_last_day_row}")
    )
    opening_account_balance = (
        previous_account_balance_base - previous_metrics.cost + last_day_account_recharge
        if previous_account_balance_base is not None
        else displayed_decimal(doc, previous_sheet_id, f"O{previous_last_day_row}")
    )
    previous_account_recharge = (
        previous_metrics.recharge
        if previous_metrics.recharge is not None
        else displayed_decimal(doc, previous_sheet_id, f"E{previous_last_day_row}")
    )
    previous_cash_recharge = (
        previous_account_recharge / Decimal("1.02")
        if previous_metrics.recharge is not None and previous_account_recharge is not None
        else displayed_decimal(doc, previous_sheet_id, f"D{previous_last_day_row}")
    )
    if previous_cash_recharge is None and previous_account_recharge is not None:
        previous_cash_recharge = previous_account_recharge / Decimal("1.02")
    if opening_cash_balance is None or opening_account_balance is None:
        raise FeishuError(f"未能读取 {month_title(previous_month_day)} N/O{previous_last_day_row} 的余额。")
    if previous_cash_recharge is None or previous_account_recharge is None:
        raise FeishuError(f"未能读取 {month_title(previous_month_day)} D/E{previous_last_day_row} 的充值。")

    current_sheet_id = ensure_month_sheet(doc, previous_sheet_id, run_date)
    prepare_cash_account_current_month_sheet(
        doc,
        current_sheet_id,
        run_date,
        today_metrics,
        config,
        opening_cash_balance=opening_cash_balance,
        opening_account_balance=opening_account_balance,
        previous_cash_recharge=previous_cash_recharge,
        previous_account_recharge=previous_account_recharge,
    )
    rebuild_cash_account_previous_month_tail(
        doc,
        previous_sheet_id,
        previous_month_day,
        previous_metrics,
        today_metrics,
        config,
    )

    current_summary_row = summary_row_for_month(run_date)
    return {
        "ok": True,
        "skipped": False,
        "doc": doc.name,
        "previous_sheet_id": previous_sheet_id,
        "current_sheet_id": current_sheet_id,
        "previous_sheet": month_title(previous_month_day),
        "current_sheet": month_title(run_date),
        "opening_cash_balance": numeric(opening_cash_balance),
        "opening_account_balance": numeric(opening_account_balance),
        "previous_formatted_dates": _formatted_dates(
            doc,
            previous_sheet_id,
            previous_summary_row - 1,
            previous_summary_row + 2,
        ),
        "current_summary_row": current_summary_row,
    }


def run_cash_account_rollover_from_tencent_report(
    report: dict[str, Any],
    *,
    run_date: date,
    config: FeishuTencentCashAccountSheetConfig = BAINIAN_SHANGSHI_CONFIG,
    force: bool = False,
) -> dict[str, Any]:
    today_metrics = extended_metrics_from_tencent_report(report, config.report_name, 0, run_date)
    previous_metrics = extended_metrics_from_tencent_report(report, config.report_name, 1, run_date - timedelta(days=1))
    return run_cash_account_month_start_rollover(
        run_date=run_date,
        today_metrics=today_metrics,
        previous_metrics=previous_metrics,
        config=config,
        force=force,
    )


def ensure_cash_account_month_sheet_for_day(
    doc: FeishuDoc,
    target_day: date,
    metrics: DailyMetrics,
    config: FeishuTencentCashAccountSheetConfig,
) -> str:
    title = month_title(target_day)
    existing = find_sheet_by_title(doc, title)
    if existing:
        return sheet_id(existing)

    renamed_sheet_id = rename_single_generic_sheet_if_missing(doc, title)
    if renamed_sheet_id:
        return renamed_sheet_id

    if target_day.day != 1:
        raise FeishuError(f"未找到工作表：{title}")

    previous_month_day = target_day - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, month_title(previous_month_day))
    if not previous_sheet:
        raise FeishuError(f"未找到上月工作表：{month_title(previous_month_day)}")

    previous_sheet_id = sheet_id(previous_sheet)
    previous_summary_row = summary_row_for_month(previous_month_day)
    previous_last_day_row = previous_summary_row - 1
    opening_cash_balance = displayed_decimal(doc, previous_sheet_id, f"N{previous_last_day_row}")
    opening_account_balance = displayed_decimal(doc, previous_sheet_id, f"O{previous_last_day_row}")
    previous_cash_recharge = displayed_decimal(doc, previous_sheet_id, f"D{previous_last_day_row}") or Decimal("0")
    previous_account_recharge = displayed_decimal(doc, previous_sheet_id, f"E{previous_last_day_row}") or Decimal("0")
    if opening_cash_balance is None or opening_account_balance is None:
        raise FeishuError(f"未能读取 {month_title(previous_month_day)} N/O{previous_last_day_row} 的余额。")

    current_sheet_id = ensure_month_sheet(doc, previous_sheet_id, target_day)
    prepare_cash_account_current_month_sheet(
        doc,
        current_sheet_id,
        target_day,
        metrics,
        config,
        opening_cash_balance=opening_cash_balance,
        opening_account_balance=opening_account_balance,
        previous_cash_recharge=previous_cash_recharge,
        previous_account_recharge=previous_account_recharge,
    )
    return current_sheet_id


FEISHU_DAILY_SYNC_TAGS = [
    RUILONGAN_CONFIG.report_name,
    RONGFA_CONFIG.report_name,
    BAINIAN_SHANGSHI_CONFIG.report_name,
    *CID_PRODUCT_TAGS,
]


def ensure_blocking_validations_passed(report: dict[str, Any]) -> None:
    errors = []
    for daily in report.get("daily_results") or []:
        day_label = daily.get("date") or "未知日期"
        for validation in daily.get("validations") or []:
            if validation.get("blocking") and not validation.get("passed"):
                differences = validation.get("differences") or {}
                errors.append(
                    f"{day_label} 珍疏服校验失败："
                    f"消耗差 {differences.get('cost', 0)}，"
                    f"订单差 {differences.get('order_pv', 0)}，"
                    f"GMV 差 {differences.get('gmv', 0)}"
                )
    if errors:
        raise FeishuError("；".join(errors) + "。已停止同步飞书。")


def _month_sheet_id(doc: FeishuDoc, title: str) -> str:
    sheet = find_sheet_by_title(doc, title)
    if not sheet:
        renamed_sheet_id = rename_single_generic_sheet_if_missing(doc, title)
        if renamed_sheet_id:
            return renamed_sheet_id
        raise FeishuError(f"未找到工作表：{title}")
    return sheet_id(sheet)


def _hide_future_single_rows(doc: FeishuDoc, target_sheet_id: str, run_date: date, summary_row: int) -> None:
    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, run_date.day + 2, summary_row - 1, False)
    set_rows_visible(doc, target_sheet_id, run_date.day + 1, run_date.day + 1, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)


def _balance_sheet_has_grant_compensation_column(doc: FeishuDoc, target_sheet_id: str) -> bool:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!P1:P1",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    rows = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    return bool(rows and rows[0] and str(rows[0][0]).strip() == "赠款赔付")


def ensure_balance_first_row_formula(doc: FeishuDoc, target_sheet_id: str, run_date: date) -> None:
    month_first_day = run_date.replace(day=1)
    current_formula_payload = get_values_payload(
        doc,
        f"{target_sheet_id}!O2:O2",
        value_render_option="Formula",
        datetime_render_option="FormattedString",
    )
    current_rows = ((current_formula_payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    current_value = current_rows[0][0] if current_rows and current_rows[0] else None
    if current_value not in (None, ""):
        return

    previous_month_day = month_first_day - timedelta(days=1)
    previous_sheet = find_sheet_by_title(doc, month_title(previous_month_day))
    if not previous_sheet:
        return
    previous_sheet_id = sheet_id(previous_sheet)
    previous_last_day_row = _find_rongfa_daily_row(doc, previous_sheet_id, previous_month_day, RONGFA_CONFIG)
    put_values(
        doc,
        f"{target_sheet_id}!O2:O2",
        [[formula(f"='{month_title(previous_month_day)}'!O{previous_last_day_row}-D2+N2")]],
    )


def ensure_balance_formula_chain(doc: FeishuDoc, target_sheet_id: str, run_date: date) -> None:
    ensure_balance_first_row_formula(doc, target_sheet_id, run_date)
    summary_row = summary_row_for_month(run_date)
    if summary_row <= 3:
        return
    rows = [[formula(f"=O{row - 1}-D{row}+N{row}")] for row in range(3, summary_row)]
    put_values(doc, f"{target_sheet_id}!O3:O{summary_row - 1}", rows)


def row_from_current_or_previous_template(
    doc: FeishuDoc,
    target_sheet_id: str,
    row: int,
    end_column: str,
    fallback: list[Any],
) -> list[Any]:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A{row}:{end_column}{row}",
        value_render_option="Formula",
        datetime_render_option="FormattedString",
    )
    rows = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    if rows and any(value not in (None, "") for value in rows[0]):
        width = len(fallback)
        template = list(rows[0])
        if len(template) < width:
            template.extend([None] * (width - len(template)))
        return [formula_value_from_template(value, 0) for value in template[:width]]
    return row_from_previous_template(doc, target_sheet_id, row, end_column, fallback)


CELL_REF_RE = re.compile(r"(?<![A-Za-z0-9_])(\$?[A-Z]{1,3})(\$?)(\d+)")
FORMULA_LIKE_RE = re.compile(r"(^[A-Z]+\(|\$?[A-Z]{1,3}\$?\d+)")


def shift_formula_rows(text: str, row_delta: int) -> str:
    if row_delta == 0:
        return text
    leading_equals = text.startswith("=")
    expression = text[1:] if leading_equals else text

    def replace(match: re.Match[str]) -> str:
        column, absolute_row, row_text = match.groups()
        if absolute_row:
            return match.group(0)
        return f"{column}{int(row_text) + row_delta}"

    shifted = CELL_REF_RE.sub(replace, expression)
    return f"={shifted}" if leading_equals else shifted


def formula_value_from_template(value: Any, row_delta: int) -> Any:
    if isinstance(value, str):
        if value.startswith("="):
            return formula(shift_formula_rows(value, row_delta))
        if FORMULA_LIKE_RE.search(value):
            return formula(f"={shift_formula_rows(value, row_delta)}")
    return value


def row_from_previous_template(
    doc: FeishuDoc,
    target_sheet_id: str,
    row: int,
    end_column: str,
    fallback: list[Any],
) -> list[Any]:
    if row <= 2:
        return fallback
    rows = rows_from_previous_template(
        doc,
        target_sheet_id,
        row - 1,
        row - 1,
        row,
        end_column,
        [fallback],
    )
    return rows[0]


def row_from_existing_or_previous_template(
    doc: FeishuDoc,
    target_sheet_id: str,
    row: int,
    end_column: str,
    fallback: list[Any],
) -> list[Any]:
    if row > 2:
        return row_from_previous_template(doc, target_sheet_id, row, end_column, fallback)
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A{row}:{end_column}{row}",
        value_render_option="Formula",
        datetime_render_option="FormattedString",
    )
    rows = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    if not rows:
        return fallback
    width = len(fallback)
    template = list(rows[0])
    if len(template) < width:
        template.extend([None] * (width - len(template)))
    return [formula_value_from_template(value, 0) for value in template[:width]]


def rows_from_previous_template(
    doc: FeishuDoc,
    target_sheet_id: str,
    source_start_row: int,
    source_end_row: int,
    target_start_row: int,
    end_column: str,
    fallback: list[list[Any]],
) -> list[list[Any]]:
    row_delta = target_start_row - source_start_row
    if source_start_row < 2:
        return fallback
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A{source_start_row}:{end_column}{source_end_row}",
        value_render_option="Formula",
        datetime_render_option="FormattedString",
    )
    values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    if not values:
        return fallback
    width = max(len(row) for row in fallback)
    rows: list[list[Any]] = []
    for index, fallback_row in enumerate(fallback):
        template = list(values[index]) if index < len(values) else list(fallback_row)
        if len(template) < width:
            template.extend([None] * (width - len(template)))
        rows.append([formula_value_from_template(value, row_delta) for value in template[:width]])
    return rows


def rich_cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, Decimal)):
        return str(value).strip()
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
            else:
                parts.append(rich_cell_text(item))
        return "".join(parts).strip()
    if isinstance(value, dict):
        return str(value.get("text") or "").strip()
    return str(value).strip()


def month_day_label(day: date) -> str:
    return f"{day.month}月{day.day}日"


def parse_month_day_label(label: str, year: int) -> date | None:
    match = re.search(r"(\d{1,2})月(\d{1,2})日", label)
    if not match:
        return None
    try:
        return date(year, int(match.group(1)), int(match.group(2)))
    except ValueError:
        return None


def parse_sheet_date_value(value: Any, year: int) -> date | None:
    text = rich_cell_text(value)
    parsed = parse_month_day_label(text, year)
    if parsed:
        return parsed
    match = re.search(r"DATE\(\s*(\d{4})\s*,\s*(\d{1,2})\s*,\s*(\d{1,2})\s*\)", text, re.IGNORECASE)
    if match:
        try:
            parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return None
        if parsed.year == year:
            return parsed
    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        return None
    try:
        parsed = date(1899, 12, 30) + timedelta(days=int(float(text)))
    except ValueError:
        return None
    if parsed.year != year:
        return None
    return parsed


def contiguous_ranges(row_numbers: list[int]) -> list[tuple[int, int]]:
    ranges: list[tuple[int, int]] = []
    for row in sorted(set(row_numbers)):
        if not ranges or row > ranges[-1][1] + 1:
            ranges.append((row, row))
        else:
            ranges[-1] = (ranges[-1][0], row)
    return ranges












def _sync_single_daily_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentSheetConfig,
) -> dict[str, Any]:
    for metrics in (previous_metrics, today_metrics):
        row = metrics.day.day + 1
        values = row_from_previous_template(doc, target_sheet_id, row, "J", daily_row(row, metrics, config))
        values[0] = excel_serial(metrics.day)
        values[1] = config.product_name
        values[2] = config.media_name
        values[3] = numeric(metrics.cost)
        values[4] = numeric(metrics.orders)
        values[6] = numeric(metrics.gmv)
        put_values(doc, f"{target_sheet_id}!A{row}:J{row}", [values])
    summary_row = summary_row_for_month(run_date)
    _hide_future_single_rows(doc, target_sheet_id, run_date, summary_row)
    return {"doc": doc.name, "sheet_id": target_sheet_id, "rows": [previous_metrics.day.day + 1, today_metrics.day.day + 1]}


def _sync_multi_daily_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: ChannelDailyMetrics,
    previous_metrics: ChannelDailyMetrics,
    config: FeishuTencentMultiChannelSheetConfig,
) -> dict[str, Any]:
    channel_count = len(config.channels)
    touched = []
    for metrics in (previous_metrics, today_metrics):
        start_row = multi_day_start_row(metrics.day.day, channel_count)
        end_row = multi_day_summary_row(metrics.day.day, channel_count)
        fallback = multi_channel_daily_rows(start_row, metrics, config)
        values = rows_from_previous_template(
            doc,
            target_sheet_id,
            start_row - channel_count - 1,
            end_row - channel_count - 1,
            start_row,
            "J",
            fallback,
        )
        for index, channel in enumerate(config.channels):
            row_values = values[index]
            item = metrics.channels[index]
            row_values[0] = excel_serial(metrics.day) if index == 0 else None
            row_values[1] = config.product_name if index == 0 else None
            row_values[2] = channel.media_name
            row_values[3] = numeric(item.cost)
            row_values[4] = numeric(item.orders)
            row_values[6] = numeric(item.gmv)
        put_values(doc, f"{target_sheet_id}!A{start_row}:J{end_row}", values)
        touched.extend([start_row, end_row])
    summary_row = multi_month_summary_row(run_date, channel_count)
    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, multi_day_start_row(run_date.day + 1, channel_count), summary_row - 1, False)
    today_start = multi_day_start_row(run_date.day, channel_count)
    set_rows_visible(doc, target_sheet_id, today_start, today_start + channel_count, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
    return {"doc": doc.name, "sheet_id": target_sheet_id, "rows": touched}


def _sync_extended_daily_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentExtendedSheetConfig,
) -> dict[str, Any]:
    _require_refund_gmv(previous_metrics, config.report_name)
    _require_refund_gmv(today_metrics, config.report_name)
    touched = []
    for metrics in (previous_metrics, today_metrics):
        row = metrics.day.day + 1
        existing_wallet = displayed_decimal(doc, target_sheet_id, f"O{row}")
        wallet_fallback = existing_wallet if metrics.wallet_balance is None else None
        values = row_from_previous_template(
            doc,
            target_sheet_id,
            row,
            "O",
            extended_daily_row(row, metrics, config, wallet_fallback=wallet_fallback),
        )
        values[0] = excel_serial(metrics.day)
        values[1] = config.product_name
        values[2] = config.media_name
        values[3] = numeric(metrics.cost)
        values[4] = numeric(metrics.orders)
        values[6] = numeric(metrics.gmv)
        values[10] = optional_numeric(metrics.refund_gmv) or 0
        values[13] = optional_numeric(metrics.recharge) or 0
        wallet = metrics.wallet_balance if metrics.wallet_balance is not None else existing_wallet
        if wallet is not None:
            values[14] = numeric(wallet)
        put_values(doc, f"{target_sheet_id}!A{row}:O{row}", [values])
        touched.append(row)
    summary_row = summary_row_for_month(run_date)
    summary_wallet = (
        today_metrics.wallet_balance
        if today_metrics.wallet_balance is not None
        else displayed_decimal(doc, target_sheet_id, f"O{today_metrics.day.day + 1}")
    )
    if summary_wallet is not None:
        put_values(doc, f"{target_sheet_id}!O{summary_row}:O{summary_row}", [[numeric(summary_wallet)]])
    _hide_future_single_rows(doc, target_sheet_id, run_date, summary_row)
    return {"doc": doc.name, "sheet_id": target_sheet_id, "rows": touched}




def _sync_balance_daily_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentBalanceSheetConfig,
) -> dict[str, Any]:
    _require_refund_gmv(previous_metrics, config.report_name)
    _require_refund_gmv(today_metrics, config.report_name)
    _require_rongfa_finance_metrics(previous_metrics, config.report_name)
    _require_rongfa_finance_metrics(today_metrics, config.report_name)
    _rongfa_header_row(doc, target_sheet_id)
    touched = []
    for metrics in (previous_metrics, today_metrics):
        row = _rongfa_daily_row(metrics.day)
        _write_rongfa_daily_row(doc, target_sheet_id, row, metrics, config)
        touched.append(row)
    _repair_balance_future_tail_row(doc, target_sheet_id, run_date, config, True)
    summary_row = summary_row_for_month(run_date)
    _hide_future_single_rows(doc, target_sheet_id, run_date, summary_row)
    return {"doc": doc.name, "sheet_id": target_sheet_id, "rows": touched}


def _repair_balance_future_tail_row(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    config: FeishuTencentBalanceSheetConfig,
    include_grant_compensation: bool,
) -> None:
    """Repair a blank 31st daily row left behind by an older month template."""
    if run_date.day >= 31 or days_in_month(run_date) < 31:
        return
    row = 32
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!B{row}:C{row}",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
    )
    values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    if values and len(values[0]) >= 2 and values[0][0] not in (None, "") and values[0][1] not in (None, ""):
        return
    fallback_metrics = _empty_rongfa_metrics(run_date.replace(day=31))
    try:
        unmerge_cells(doc, f"{target_sheet_id}!A{row}:C{row}")
    except FeishuError:
        pass
    _write_rongfa_daily_row(doc, target_sheet_id, row, fallback_metrics, config)
    put_values(doc, f"{target_sheet_id}!O{row}:O{row}", [[formula(f"=O{row - 1}-D{row}+N{row}")]])
    append_style(doc, f"{target_sheet_id}!A{row}:P{row}", NORMAL_ROW_STYLE)
    format_balance_value_rows(doc, target_sheet_id, row, row, include_grant_compensation=include_grant_compensation)


def _sync_cash_account_daily_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentCashAccountSheetConfig,
) -> dict[str, Any]:
    touched = []
    metrics = previous_metrics
    row = metrics.day.day + 1
    values = row_from_existing_or_previous_template(
        doc,
        target_sheet_id,
        row,
        "O",
        cash_account_daily_row(row, metrics, config),
    )
    values[0] = excel_serial(metrics.day)
    values[1] = config.product_name
    values[2] = config.media_name
    values[4] = optional_numeric(metrics.recharge) or 0
    values[5] = numeric(metrics.cost)
    values[7] = numeric(metrics.orders)
    values[9] = numeric(metrics.gmv)
    put_values(doc, f"{target_sheet_id}!A{row}:O{row}", [values])
    touched.append(row)
    summary_row = summary_row_for_month(metrics.day)
    _hide_future_single_rows(doc, target_sheet_id, metrics.day, summary_row)
    return {"doc": doc.name, "sheet_id": target_sheet_id, "rows": touched}


def refund_sheet_daily_row(row: int, metrics: DailyMetrics, config: FeishuTencentRefundSheetConfig) -> list[Any]:
    return [
        text_date(metrics.day),
        config.product_name,
        config.media_name,
        config.channel_name,
        numeric(metrics.cost),
        formula(f"=E{row}/1.01"),
        numeric(metrics.orders),
        formula(f"=IFERROR(E{row}/G{row},0)"),
        numeric(metrics.gmv),
        formula(f"=IFERROR(I{row}/G{row},0)"),
        formula(f"=IFERROR(I{row}/E{row},0)"),
        formula(f"=I{row}/F{row}"),
        optional_numeric(metrics.refund_count) or 0,
        optional_numeric(metrics.refund_gmv) or 0,
        formula(f"=IFERROR(M{row}/G{row},0)"),
        formula(f"=(I{row}-N{row})/F{row}"),
    ]


def empty_refund_sheet_daily_row(row: int, day: date, config: FeishuTencentRefundSheetConfig) -> list[Any]:
    return refund_sheet_daily_row(
        row,
        DailyMetrics(
            day=day,
            cost=Decimal("0"),
            orders=Decimal("0"),
            gmv=Decimal("0"),
            refund_count=Decimal("0"),
            refund_gmv=Decimal("0"),
        ),
        config,
    )


def refund_sheet_summary_row(row: int, title: str, start_row: int, end_row: int) -> list[Any]:
    return [
        title,
        None,
        None,
        None,
        formula(f"=SUM(E{start_row}:E{end_row})"),
        formula(f"=SUM(F{start_row}:F{end_row})"),
        formula(f"=SUM(G{start_row}:G{end_row})"),
        formula(f"=IFERROR(E{row}/G{row},0)"),
        formula(f"=SUM(I{start_row}:I{end_row})"),
        formula(f"=IFERROR(I{row}/G{row},0)"),
        formula(f"=IFERROR(I{row}/E{row},0)"),
        formula(f"=I{row}/F{row}"),
        formula(f"=SUM(M{start_row}:M{end_row})"),
        formula(f"=SUM(N{start_row}:N{end_row})"),
        formula(f"=IFERROR(M{row}/G{row},0)"),
        formula(f"=(I{row}-N{row})/F{row}"),
    ]


def prepare_refund_month_sheet(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    config: FeishuTencentRefundSheetConfig,
) -> None:
    header = [
        "日期",
        "产品",
        "媒体",
        "渠道",
        "账户消耗",
        "现金消耗",
        "订单数",
        "前端转化成本",
        "前端GMV",
        "前端客单价",
        "前端ROI",
        "现金ROI",
        "当日退货数",
        "当日退货GMV",
        "当日退货率",
        "当日现金ROI",
    ]
    rows: list[list[Any]] = [header]
    for offset in range(days_in_month(run_date)):
        row_number = 2 + offset
        day = run_date.replace(day=1) + timedelta(days=offset)
        metrics = today_metrics if day == run_date else DailyMetrics(
            day=day,
            cost=Decimal("0"),
            orders=Decimal("0"),
            gmv=Decimal("0"),
            refund_count=Decimal("0"),
            refund_gmv=Decimal("0"),
        )
        rows.append(refund_sheet_daily_row(row_number, metrics, config))
    summary_row = days_in_month(run_date) + 2
    rows.append(refund_sheet_summary_row(summary_row, month_summary_title(run_date), 2, summary_row - 1))

    safe_unmerge_cells(doc, f"{target_sheet_id}!A1:P{summary_row}")
    put_values(doc, f"{target_sheet_id}!A1:P{summary_row}", rows)
    append_style(doc, f"{target_sheet_id}!A1:P1", HEADER_STYLE)
    append_style(doc, f"{target_sheet_id}!A2:P{summary_row - 1}", NORMAL_ROW_STYLE)
    merge_cells(doc, f"{target_sheet_id}!A{summary_row}:D{summary_row}")
    append_style(doc, f"{target_sheet_id}!E2:F{summary_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!H2:P{summary_row}", NUMBER_2_STYLE)
    append_style(doc, f"{target_sheet_id}!G2:G{summary_row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!M2:M{summary_row}", INTEGER_STYLE)
    append_style(doc, f"{target_sheet_id}!A{summary_row}:P{summary_row}", SUMMARY_STYLE)
    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, run_date.day + 2, summary_row - 1, False)
    set_rows_visible(doc, target_sheet_id, run_date.day + 1, run_date.day + 1, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
    _clear_or_style_blank_tail(doc, target_sheet_id, summary_row + 1, summary_row + 8, "P")


def safe_unmerge_cells(doc: FeishuDoc, range_ref: str) -> None:
    try:
        unmerge_cells(doc, range_ref)
    except FeishuError as exc:
        text = str(exc)
        if "merge" not in text.lower() and "合并" not in text and "拆分" not in text:
            raise


def refund_sheet_layout(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
) -> dict[str, Any]:
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A1:P250",
        value_render_option="Formula",
        datetime_render_option="FormattedString",
    )
    rows = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    date_rows: dict[date, int] = {}
    summary_row: int | None = None
    for index, row in enumerate(rows, start=1):
        first = row[0] if row else ""
        text = rich_cell_text(first)
        if "数据汇总" in text:
            parsed_month = re.search(r"(\d{1,2})月", text)
            if not parsed_month or int(parsed_month.group(1)) == run_date.month:
                summary_row = index
        parsed = parse_sheet_date_value(first, run_date.year)
        if parsed and parsed.month == run_date.month:
            date_rows[parsed] = index
    if summary_row is None and date_rows:
        summary_row = max(date_rows.values()) + 1
    return {"rows": rows, "date_rows": date_rows, "summary_row": summary_row}


def _sync_refund_sheet_daily_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DailyMetrics,
    previous_metrics: DailyMetrics,
    config: FeishuTencentRefundSheetConfig,
) -> dict[str, Any]:
    layout = refund_sheet_layout(doc, target_sheet_id, run_date)
    date_rows: dict[date, int] = layout["date_rows"]
    touched = []
    skipped = []
    for metrics in (previous_metrics, today_metrics):
        row = date_rows.get(metrics.day)
        if not row:
            if metrics.day.month != run_date.month:
                skipped.append(month_day_label(metrics.day))
                continue
            raise FeishuError(f"{doc.name} 表中未找到日期行：{month_day_label(metrics.day)}")
        values = row_from_existing_or_previous_template(
            doc,
            target_sheet_id,
            row,
            "P",
            refund_sheet_daily_row(row, metrics, config),
        )
        values[0] = excel_serial(metrics.day)
        values[1] = config.product_name
        values[2] = config.media_name
        values[4] = numeric(metrics.cost)
        values[6] = numeric(metrics.orders)
        values[8] = numeric(metrics.gmv)
        values[12] = optional_numeric(metrics.refund_count) or 0
        values[13] = optional_numeric(metrics.refund_gmv) or 0
        put_values(doc, f"{target_sheet_id}!A{row}:P{row}", [values])
        touched.append(row)

    summary_row = layout["summary_row"]
    future_rows = [
        row
        for row_day, row in date_rows.items()
        if row_day > run_date
    ]
    for start, end in contiguous_ranges(future_rows):
        set_rows_visible(doc, target_sheet_id, start, end, False)
    visible_rows = [row for row_day, row in date_rows.items() if row_day <= run_date]
    if summary_row:
        visible_rows.append(summary_row)
    for start, end in contiguous_ranges(visible_rows):
        set_rows_visible(doc, target_sheet_id, start, end, True)
    return {"doc": doc.name, "sheet_id": target_sheet_id, "rows": touched, "skipped_dates": skipped}


def sync_refund_sheet_from_tencent_report(
    report: dict[str, Any],
    *,
    run_date: date,
    config: FeishuTencentRefundSheetConfig = WUJI_BAIFENGWAN_CONFIG,
) -> dict[str, Any]:
    previous_day = run_date - timedelta(days=1)
    doc = _doc_for_config(FeishuTencentSheetConfig(config.doc_key, config.report_name, config.product_name))
    today_metrics = extended_metrics_from_tencent_report(report, config.report_name, 0, run_date)
    previous_metrics = extended_metrics_from_tencent_report(report, config.report_name, 1, previous_day)
    _require_refund_gmv(previous_metrics, config.report_name)
    _require_refund_gmv(today_metrics, config.report_name)
    if run_date.day == 1:
        previous_sheet = find_sheet_by_title(doc, month_title(previous_day))
        previous_sheet_id = sheet_id(previous_sheet) if previous_sheet else doc.sheet_id
        previous_result = _sync_refund_sheet_daily_rows(
            doc,
            previous_sheet_id,
            previous_day,
            previous_metrics,
            previous_metrics,
            config,
        )
        current_sheet_id = ensure_sheet_with_title(doc, previous_sheet_id, month_title(run_date))
        prepare_refund_month_sheet(doc, current_sheet_id, run_date, today_metrics, config)
        return {
            "doc": doc.name,
            "previous_sheet_id": previous_sheet_id,
            "current_sheet_id": current_sheet_id,
            "previous": previous_result,
            "current_rows": [run_date.day + 1],
        }

    target_sheet = find_sheet_by_title(doc, month_title(run_date))
    target_sheet_id = sheet_id(target_sheet) if target_sheet else doc.sheet_id
    return _sync_refund_sheet_daily_rows(
        doc,
        target_sheet_id,
        run_date,
        today_metrics,
        previous_metrics,
        config,
    )


def sync_cash_account_previous_day_from_tencent_report(
    report: dict[str, Any],
    *,
    run_date: date,
    config: FeishuTencentCashAccountSheetConfig = BAINIAN_SHANGSHI_CONFIG,
) -> dict[str, Any]:
    previous_day = run_date - timedelta(days=1)
    previous_metrics = extended_metrics_from_tencent_report(report, config.report_name, 1, previous_day)
    doc = _doc_for_config(FeishuTencentSheetConfig(config.doc_key, config.report_name, config.product_name))
    target_sheet_id = ensure_cash_account_month_sheet_for_day(doc, previous_day, previous_metrics, config)
    return _sync_cash_account_daily_rows(
        doc,
        target_sheet_id,
        previous_day,
        previous_metrics,
        previous_metrics,
        config,
    )


def _sync_disease_daily_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    run_date: date,
    today_metrics: DiseaseDailyMetrics,
    previous_metrics: DiseaseDailyMetrics,
    config: FeishuTencentDiseaseSheetConfig,
) -> dict[str, Any]:
    disease_count = len(config.diseases)
    touched = []
    for metrics in (previous_metrics, today_metrics):
        start_row = disease_block_start_row(metrics.day.day, disease_count)
        end_row = start_row + disease_count - 1
        fallback = disease_daily_rows(start_row, metrics, config)
        values = rows_from_previous_template(
            doc,
            target_sheet_id,
            start_row - disease_count,
            end_row - disease_count,
            start_row,
            "N",
            fallback,
        )
        for index, disease in enumerate(config.diseases):
            row_values = values[index]
            item = metrics.diseases[index]
            row_values[0] = excel_serial(metrics.day) if index == 0 else None
            row_values[1] = config.product_name if index == 0 else None
            row_values[2] = config.media_name if index == 0 else None
            row_values[3] = disease
            row_values[4] = numeric(item.cost)
            row_values[5] = numeric(item.orders)
            row_values[7] = numeric(item.gmv)
        put_values(doc, f"{target_sheet_id}!A{start_row}:N{end_row}", values)
        touched.extend([start_row, end_row])
    summary_row = disease_month_summary_row(run_date, disease_count)
    if run_date.day < days_in_month(run_date):
        set_rows_visible(doc, target_sheet_id, disease_block_start_row(run_date.day + 1, disease_count), summary_row - 1, False)
    today_start = disease_block_start_row(run_date.day, disease_count)
    set_rows_visible(doc, target_sheet_id, today_start, today_start + disease_count - 1, True)
    set_rows_visible(doc, target_sheet_id, summary_row, summary_row, True)
    return {"doc": doc.name, "sheet_id": target_sheet_id, "rows": touched}


def sync_rongfa_report_to_feishu(report: dict[str, Any], *, run_date: date) -> dict[str, Any]:
    """Write only Rongfa's yesterday/today rows, including month rollover."""
    ensure_blocking_validations_passed(report)

    if run_date.day == 1:
        return {
            "ok": True,
            "mode": "month_start_rollover",
            "results": [
                run_balance_rollover_from_tencent_report(
                    report,
                    run_date=run_date,
                    config=RONGFA_CONFIG,
                )
            ],
        }

    previous_day = run_date - timedelta(days=1)
    if previous_day.month != run_date.month:
        raise FeishuError("跨月首日请使用每月 1 号跨月逻辑。")

    doc = _doc_for_config(
        FeishuTencentSheetConfig(
            RONGFA_CONFIG.doc_key,
            RONGFA_CONFIG.report_name,
            RONGFA_CONFIG.product_name,
        )
    )
    target_sheet_id = _month_sheet_id(doc, month_title(run_date))
    result = _sync_balance_daily_rows(
        doc,
        target_sheet_id,
        run_date,
        extended_metrics_from_tencent_report(report, RONGFA_CONFIG.report_name, 0, run_date),
        extended_metrics_from_tencent_report(report, RONGFA_CONFIG.report_name, 1, previous_day),
        RONGFA_CONFIG,
    )
    return {
        "ok": True,
        "mode": "daily_rows",
        "run_date": run_date.isoformat(),
        "results": [result],
    }


def sync_rongfa_finance_to_feishu(
    finance_result: dict[str, Any],
    *,
    run_date: date,
) -> dict[str, Any]:
    """Update only Rongfa's recharge and grant-compensation cells."""
    if finance_result.get("account") != "荣发_养血1":
        raise FeishuError("荣发金额同步未使用独立的荣发_养血1财务登录态。")

    expected_days = [run_date - timedelta(days=1), run_date]
    applied = {
        item.get("date"): item
        for item in finance_result.get("applied") or []
        if item.get("date")
    }
    missing_days = [day.isoformat() for day in expected_days if day.isoformat() not in applied]
    if missing_days:
        raise FeishuError(f"荣发金额查询缺少日期结果：{', '.join(missing_days)}。")

    doc = _doc_for_config(
        FeishuTencentSheetConfig(
            RONGFA_CONFIG.doc_key,
            RONGFA_CONFIG.report_name,
            RONGFA_CONFIG.product_name,
        )
    )
    rows_by_sheet: dict[tuple[str, str], list[int]] = {}
    for day in expected_days:
        target_sheet_id = _month_sheet_id(doc, month_title(day))
        _rongfa_header_row(doc, target_sheet_id)
        row = _find_rongfa_daily_row(doc, target_sheet_id, day, RONGFA_CONFIG)
        item = applied[day.isoformat()]
        put_values(doc, f"{target_sheet_id}!N{row}:N{row}", [[numeric(decimal_metric(item["recharge"]))]])
        put_values(
            doc,
            f"{target_sheet_id}!P{row}:P{row}",
            [[numeric(decimal_metric(item["grant_compensation"]))]],
        )
        rows_by_sheet.setdefault((month_title(day), target_sheet_id), []).append(row)

    return {
        "ok": True,
        "mode": "finance_only",
        "run_date": run_date.isoformat(),
        "results": [
            {"doc": doc.name, "sheet": title, "sheet_id": target_sheet_id, "rows": rows}
            for (title, target_sheet_id), rows in rows_by_sheet.items()
        ],
    }


def sync_tencent_report_to_feishu(
    report: dict[str, Any],
    *,
    run_date: date,
    skip_reports: set[str] | None = None,
) -> dict[str, Any]:
    ensure_blocking_validations_passed(report)
    skipped = skip_reports or set()

    if run_date.day == 1:
        rollover_results = [
            run_rollover_from_tencent_report(report, run_date=run_date, config=RUILONGAN_CONFIG),
        ]
        if RONGFA_CONFIG.report_name not in skipped:
            rollover_results.append(
                run_balance_rollover_from_tencent_report(report, run_date=run_date, config=RONGFA_CONFIG)
            )
        rollover_results.append(
            sync_cash_account_previous_day_from_tencent_report(
                report,
                run_date=run_date,
                config=BAINIAN_SHANGSHI_CONFIG,
            )
        )
        return {
            "ok": True,
            "mode": "month_start_rollover",
            "results": rollover_results,
        }

    previous_day = run_date - timedelta(days=1)
    if previous_day.month != run_date.month:
        raise FeishuError("跨月首日请使用每月 1 号跨月逻辑。")

    results = []

    ruilongan_doc = _doc_for_config(RUILONGAN_CONFIG)
    ruilongan_sheet = _month_sheet_id(ruilongan_doc, month_title(run_date))
    results.append(_sync_single_daily_rows(
        ruilongan_doc,
        ruilongan_sheet,
        run_date,
        metrics_from_tencent_report(report, RUILONGAN_CONFIG.report_name, 0, run_date),
        metrics_from_tencent_report(report, RUILONGAN_CONFIG.report_name, 1, previous_day),
        RUILONGAN_CONFIG,
    ))

    if RONGFA_CONFIG.report_name not in skipped:
        rongfa_doc = _doc_for_config(FeishuTencentSheetConfig(RONGFA_CONFIG.doc_key, RONGFA_CONFIG.report_name, RONGFA_CONFIG.product_name))
        rongfa_sheet = _month_sheet_id(rongfa_doc, month_title(run_date))
        results.append(_sync_balance_daily_rows(
            rongfa_doc,
            rongfa_sheet,
            run_date,
            extended_metrics_from_tencent_report(report, RONGFA_CONFIG.report_name, 0, run_date),
            extended_metrics_from_tencent_report(report, RONGFA_CONFIG.report_name, 1, previous_day),
            RONGFA_CONFIG,
        ))

    results.append(sync_cash_account_previous_day_from_tencent_report(
        report,
        run_date=run_date,
        config=BAINIAN_SHANGSHI_CONFIG,
    ))

    return {"ok": True, "mode": "daily_rows", "run_date": run_date.isoformat(), "results": results}
