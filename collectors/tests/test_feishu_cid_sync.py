from __future__ import annotations

from copy import deepcopy
from datetime import date
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services import feishu_cid_sync as cid_sync
from collectors.services.feishu_sheets import FeishuDoc


HEADERS = [
    "日期",
    "产品",
    "媒体",
    "账户消耗",
    "赠款消耗",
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


def _column_number(column: str) -> int:
    value = 0
    for char in column:
        value = value * 26 + ord(char.upper()) - ord("A") + 1
    return value


def _fake_sheet_api(test: SimpleTestCase, sheets: dict[str, list[list[object]]]) -> None:
    def get_rows(_doc: FeishuDoc, sheet_id: str) -> list[list[object]]:
        return deepcopy(sheets[sheet_id])

    def put_values(_doc: FeishuDoc, range_ref: str, values: list[list[object]]) -> dict:
        sheet_id, cell_range = range_ref.split("!", 1)
        start, _, end = cell_range.partition(":")
        start_col = "".join(char for char in start if char.isalpha())
        start_row = int("".join(char for char in start if char.isdigit()))
        end_col = "".join(char for char in end if char.isalpha()) or start_col
        end_row = int("".join(char for char in end if char.isdigit())) if end else start_row
        left, right = _column_number(start_col) - 1, _column_number(end_col)
        rows = sheets[sheet_id]
        for row_offset, source in enumerate(values):
            row_index = start_row - 1 + row_offset
            while len(rows) <= row_index:
                rows.append([])
            target = rows[row_index]
            if len(target) < right:
                target.extend([None] * (right - len(target)))
            for column_offset, value in enumerate(source[: right - left]):
                target[left + column_offset] = value
        return {"code": 0}

    def insert_rows(_doc: FeishuDoc, sheet_id: str, start: int, end: int, **_kwargs) -> dict:
        for _ in range(end - start):
            sheets[sheet_id].insert(start, [None] * 15)
        return {"code": 0}

    def delete_rows(_doc: FeishuDoc, sheet_id: str, start: int, end: int) -> dict:
        del sheets[sheet_id][start:end]
        return {"code": 0}

    test.enterContext(patch.object(cid_sync, "_values", get_rows))
    test.enterContext(patch.object(cid_sync, "_formula_values", get_rows))
    test.enterContext(patch.object(cid_sync, "put_values", put_values))
    test.enterContext(patch.object(cid_sync, "insert_dimension_rows", insert_rows))
    test.enterContext(patch.object(cid_sync, "delete_dimension_rows", delete_rows))
    test.enterContext(patch.object(cid_sync, "set_rows_visible", lambda *_args, **_kwargs: None))
    test.enterContext(patch.object(cid_sync, "append_style", lambda *_args, **_kwargs: None))
    test.enterContext(patch.object(cid_sync, "merge_cells", lambda *_args, **_kwargs: None))


def _november_sheet(products: tuple[str, ...]) -> list[list[object]]:
    rows: list[list[object]] = []
    for product in products:
        rows.extend(
            [
                [product],
                list(HEADERS),
                ["11月30日", product, "腾讯-拼多多", 100, 0, 1, 100, 100, 100, 1, 1, 0, 0, 0, 1],
                ["11月数据汇总"] + [None] * 14,
            ]
        )
    return rows


def _metrics(product: str, cost: float) -> dict[str, object]:
    return {
        "name": product,
        "cost": cost,
        "total_order_count": 2,
        "payment_gmv": 210,
        "refund_count": 1,
        "refund_gmv": 35,
    }


class FeishuGrantCostWriteTests(SimpleTestCase):
    def test_daily_row_builders_put_grant_cost_in_column_e(self):
        item = _metrics("肠胃宁", 100)
        item["grant_cost"] = 23.45

        cid_row = cid_sync._cid_daily_row(3, date(2026, 11, 10), "肠胃宁", item)
        tiaojing_row = cid_sync._tiaojing_daily_row(3, date(2026, 11, 10), item)

        self.assertEqual(cid_row[4], 23.45)
        self.assertEqual(tiaojing_row[4], 23.45)

    def test_existing_cid_rows_update_grant_cost_header(self):
        rows = [
            list(HEADERS),
            ["11月10日", "肠胃宁", "腾讯-拼多多", 100, 0, 1, 100, 100, 100, 1, 1, 0, 0, 0, 1],
        ]
        writes: list[tuple[str, list[list[object]]]] = []
        item = _metrics("肠胃宁", 100)
        item["grant_cost"] = 23.45

        with (
            patch.object(cid_sync, "_ensure_row", return_value=(rows, 2, False)),
            patch.object(cid_sync, "_values", return_value=rows),
            patch.object(cid_sync, "put_values", side_effect=lambda _doc, range_ref, values: writes.append((range_ref, values))),
        ):
            cid_sync._write_item(
                FeishuDoc("test", "spreadsheet", "configured"),
                "sheet",
                rows,
                "肠胃宁",
                date(2026, 11, 10),
                item,
                date(2026, 11, 11),
            )

        self.assertIn(("sheet!E2:E2", [[23.45]]), writes)

    def test_existing_tiaojing_row_updates_grant_cost_header(self):
        rows = [
            list(HEADERS),
            ["11月10日", "调经膏", "腾讯-拼多多", 100, 0, 1, 100, 100, 100, 1, 1, 0, 0, 0, 1],
        ]
        writes: list[tuple[str, list[list[object]]]] = []
        item = _metrics("调经膏", 100)
        item["grant_cost"] = 23.45

        with (
            patch.object(cid_sync, "_values", return_value=rows),
            patch.object(cid_sync, "put_values", side_effect=lambda _doc, range_ref, values: writes.append((range_ref, values))),
        ):
            cid_sync._write_tiaojing_item(
                FeishuDoc("test", "spreadsheet", "configured"),
                "sheet",
                rows,
                date(2026, 11, 10),
                item,
                date(2026, 11, 11),
            )

        self.assertIn(("sheet!E2:E2", [[23.45]]), writes)

    def test_daily_row_builders_leave_unavailable_grant_blank(self):
        item = _metrics("肠胃宁", 100)

        cid_row = cid_sync._cid_daily_row(3, date(2026, 12, 3), "肠胃宁", item)
        tiaojing_row = cid_sync._tiaojing_daily_row(3, date(2026, 12, 3), item)

        self.assertIsNone(cid_row[4])
        self.assertIsNone(tiaojing_row[4])

    def test_existing_cid_row_preserves_grant_when_today_value_unavailable(self):
        rows = [
            list(HEADERS),
            ["12月3日", "肠胃宁", "腾讯-拼多多", 100, 23.45, 1, 100, 100, 100, 1, 1, 0, 0, 0, 1],
        ]
        writes: list[tuple[str, list[list[object]]]] = []

        with (
            patch.object(cid_sync, "_ensure_row", return_value=(rows, 2, False)),
            patch.object(cid_sync, "_values", return_value=rows),
            patch.object(cid_sync, "put_values", side_effect=lambda _doc, range_ref, values: writes.append((range_ref, values))),
            patch.object(cid_sync, "set_rows_visible", lambda *_args, **_kwargs: None),
        ):
            cid_sync._write_item(
                FeishuDoc("test", "spreadsheet", "configured"),
                "sheet",
                rows,
                "肠胃宁",
                date(2026, 12, 3),
                _metrics("肠胃宁", 120),
                date(2026, 12, 3),
            )

        self.assertFalse(any("!E" in range_ref for range_ref, _ in writes))

    def test_existing_tiaojing_row_preserves_grant_when_today_value_unavailable(self):
        rows = [
            list(HEADERS),
            ["12月3日", "调经膏", "腾讯-拼多多", 100, 23.45, 1, 100, 100, 100, 1, 1, 0, 0, 0, 1],
        ]
        writes: list[tuple[str, list[list[object]]]] = []

        with (
            patch.object(cid_sync, "_values", return_value=rows),
            patch.object(cid_sync, "put_values", side_effect=lambda _doc, range_ref, values: writes.append((range_ref, values))),
            patch.object(cid_sync, "set_rows_visible", lambda *_args, **_kwargs: None),
        ):
            cid_sync._write_tiaojing_item(
                FeishuDoc("test", "spreadsheet", "configured"),
                "sheet",
                rows,
                date(2026, 12, 3),
                _metrics("调经膏", 120),
                date(2026, 12, 3),
            )

        self.assertFalse(any("!E" in range_ref for range_ref, _ in writes))


class FeishuCidMonthRolloverTests(SimpleTestCase):
    def setUp(self) -> None:
        self.doc = FeishuDoc("test", "spreadsheet", "configured")
        self.products = cid_sync.CID_PRODUCTS

    def test_sync_routes_each_day_to_its_own_month_sheet(self):
        report = {
            "daily_results": [
                {"date": "2026-11-30", "reports": [_metrics(product, 30) for product in self.products]},
                {"date": "2026-12-01", "reports": [_metrics(product, 40) for product in self.products]},
            ]
        }
        writes: list[tuple[date, str, str]] = []
        sheet_for_day = lambda _doc, _configured, day, _suffix: "nov" if day.month == 11 else "dec"

        def write_item(_doc, sheet_id, rows, product, day, _item, _run_date):
            writes.append((day, sheet_id, product))
            return rows, {"date": day.isoformat(), "product": product, "row": 1}

        with (
            patch.object(cid_sync, "CID_TARGETS", ((self.doc, self.products, "腾讯"),)),
            patch.object(cid_sync, "_ensure_sheet", side_effect=sheet_for_day),
            patch.object(cid_sync, "_values", return_value=[]),
            patch.object(cid_sync, "_write_item", side_effect=write_item),
            patch.object(cid_sync, "_refresh_summaries") as refresh,
            patch.object(cid_sync, "_append_cid_previous_month_tails") as append_tail,
        ):
            result = cid_sync.sync_cid_report_to_feishu(report, run_date=date(2026, 12, 1))

        self.assertEqual({sheet for day, sheet, _ in writes if day.month == 11}, {"nov"})
        self.assertEqual({sheet for day, sheet, _ in writes if day.month == 12}, {"dec"})
        self.assertEqual(len(writes), 2 * len(self.products))
        self.assertEqual(result["targets"][0]["sheet_id"], "dec")
        self.assertEqual({call.args[1] for call in refresh.call_args_list}, {"nov", "dec"})
        append_tail.assert_called_once()

    def test_month_start_tail_is_updated_without_duplicate_rows_and_removed_from_copy(self):
        sheets = {"nov": _november_sheet(self.products), "copy": []}
        _fake_sheet_api(self, sheets)
        with (
            patch.object(
                cid_sync,
                "find_sheet_by_title",
                return_value={"sheet_id": "nov", "title": "11月腾讯"},
            ),
            patch.object(cid_sync, "_style_cid_daily_row"),
            patch.object(cid_sync, "_style_cid_summary_row"),
        ):
            day = date(2026, 12, 1)
            first = {product: _metrics(product, 200) for product in self.products}
            cid_sync._append_cid_previous_month_tails(self.doc, "腾讯", day, first)
            row_count_after_first_sync = len(sheets["nov"])

            second = {product: _metrics(product, 321) for product in self.products}
            cid_sync._append_cid_previous_month_tails(self.doc, "腾讯", day, second)

        rows = sheets["nov"]
        for product in self.products:
            daily_row = cid_sync._find_row(rows, product, day)
            self.assertIsNotNone(daily_row)
            self.assertEqual(rows[daily_row - 1][3], 321)
            self.assertIn("12月数据汇总", str(rows[daily_row][0]))
        self.assertEqual(len(rows), row_count_after_first_sync)

        sheets["copy"] = deepcopy(rows)
        with patch.object(cid_sync, "_style_cid_summary_row"), patch.object(cid_sync, "_style_cid_daily_row"):
            cid_sync._reset_copied_month_sheet(self.doc, "copy", date(2026, 12, 1))
        copied = sheets["copy"]
        self.assertEqual(sum("数据汇总" in str(row[0]) for row in copied if row), len(self.products))
        for data_start, data_end, _summary, _product in cid_sync._section_ranges(copied):
            self.assertEqual(data_end - data_start + 1, 31)

    def test_tiaojing_month_start_tail_is_idempotent(self):
        sheets = {
            "nov": [
                ["调经膏"],
                list(HEADERS),
                ["11月30日", "调经膏", "腾讯-拼多多", 100, 0, 1, 100, 100, 100, 1, 1, 0, 0, 0, 1],
                ["11月数据汇总"] + [None] * 14,
            ]
        }
        _fake_sheet_api(self, sheets)
        with (
            patch.object(
                cid_sync,
                "find_sheet_by_title",
                return_value={"sheet_id": "nov", "title": "11月"},
            ),
            patch.object(cid_sync, "_style_cid_daily_row"),
            patch.object(cid_sync, "_style_cid_summary_row"),
        ):
            day = date(2026, 12, 1)
            cid_sync._append_tiaojing_previous_month_tail(self.doc, day, _metrics("调经膏", 200))
            first_row_count = len(sheets["nov"])
            cid_sync._append_tiaojing_previous_month_tail(self.doc, day, _metrics("调经膏", 345))

        daily_row = cid_sync._find_row(sheets["nov"], "调经膏", day)
        self.assertIsNotNone(daily_row)
        self.assertEqual(sheets["nov"][daily_row - 1][3], 345)
        self.assertEqual(sheets["nov"][daily_row][0], "12月数据汇总")
        self.assertEqual(len(sheets["nov"]), first_row_count)

    def test_tiaojing_creates_and_resets_current_month_sheet(self):
        sheets = {
            "nov": [
                ["调经膏"],
                list(HEADERS),
                ["11月30日", "调经膏", "腾讯-拼多多", 100, 0, 1, 100, 100, 100, 1, 1, 0, 0, 0, 1],
                ["11月数据汇总"] + [None] * 14,
                ["12月1日", "调经膏", "腾讯-拼多多", 210, 0, 2, 105, 210, 105, 1, 1, 1, 35, 0.5, 1],
                ["12月2日", "调经膏", "腾讯-拼多多", 220, 0, 2, 110, 220, 110, 1, 1, 1, 35, 0.5, 1],
                ["12月数据汇总"] + [None] * 14,
            ]
        }
        _fake_sheet_api(self, sheets)

        def find_month_sheet(_doc, title):
            if title == "12月":
                return None
            return {"sheet_id": "nov", "title": title} if title == "11月" else None

        def copy_month_sheet(_doc, source_id, title):
            self.assertEqual(source_id, "nov")
            self.assertEqual(title, "12月")
            sheets["dec"] = deepcopy(sheets[source_id])
            return "dec"

        with (
            patch.object(cid_sync, "find_sheet_by_title", side_effect=find_month_sheet),
            patch.object(cid_sync, "copy_sheet", side_effect=copy_month_sheet),
            patch.object(cid_sync, "_format_cid_summary_cells") as format_summary,
        ):
            sheet_id = cid_sync._ensure_tiaojing_sheet(self.doc, "nov", date(2026, 12, 2))

        rows = sheets["dec"]
        self.assertEqual(sheet_id, "dec")
        format_summary.assert_called_once_with(self.doc, "dec", 34)
        self.assertEqual(
            [cid_sync._date_matches(row[0], date(2026, 12, day)) for day, row in enumerate(rows[2:33], start=1)],
            [True] * 31,
        )
        self.assertNotIn("11月30日", [str(row[0]) for row in rows])
        self.assertEqual(sum("数据汇总" in str(row[0]) for row in rows if row), 1)
        self.assertEqual(rows[33][0], "12月数据汇总")

    def test_sync_writes_december_to_december_and_only_december_first_to_november_tail(self):
        november = [
            ["调经膏"],
            list(HEADERS),
            ["11月30日", "调经膏", "腾讯-拼多多", 100, 0, 1, 100, 100, 100, 1, 1, 0, 0, 0, 1],
            ["11月数据汇总"] + [None] * 14,
            ["12月1日", "调经膏", "腾讯-拼多多", 210, 0, 2, 105, 210, 105, 1, 1, 1, 35, 0.5, 1],
            ["12月2日", "调经膏", "腾讯-拼多多", 220, 0, 2, 110, 220, 110, 1, 1, 1, 35, 0.5, 1],
            ["12月数据汇总"] + [None] * 14,
        ]
        december = [["调经膏"], list(HEADERS)]
        zero = _metrics("调经膏", 0)
        for day_number in range(1, 32):
            december.append(cid_sync._tiaojing_daily_row(2 + day_number, date(2026, 12, day_number), zero))
        december.append(["12月数据汇总"] + [None] * 14)
        sheets = {"nov": november, "dec": december}
        _fake_sheet_api(self, sheets)
        report = {
            "daily_results": [
                {"date": "2026-12-01", "reports": [_metrics("调经膏", 210)]},
                {"date": "2026-12-02", "reports": [_metrics("调经膏", 220)]},
            ]
        }

        with (
            patch.object(cid_sync, "CID_TARGETS", ((self.doc, ("调经膏",), ""),)),
            patch.object(cid_sync, "_ensure_tiaojing_sheet", return_value="dec"),
            patch.object(
                cid_sync,
                "find_sheet_by_title",
                side_effect=lambda _doc, title: {"sheet_id": "nov", "title": "11月"} if title == "11月" else None,
            ),
            patch.object(cid_sync, "_style_cid_daily_row"),
            patch.object(cid_sync, "_style_cid_summary_row"),
        ):
            result = cid_sync.sync_cid_report_to_feishu(report, run_date=date(2026, 12, 2))

        nov_dec1 = cid_sync._find_row(sheets["nov"], "调经膏", date(2026, 12, 1))
        self.assertIsNotNone(nov_dec1)
        self.assertIsNone(cid_sync._find_row(sheets["nov"], "调经膏", date(2026, 12, 2)))
        self.assertEqual(sheets["nov"][nov_dec1][0], "12月数据汇总")
        self.assertIsNotNone(cid_sync._find_row(sheets["dec"], "调经膏", date(2026, 12, 1)))
        self.assertIsNotNone(cid_sync._find_row(sheets["dec"], "调经膏", date(2026, 12, 2)))
        self.assertEqual(result["targets"][0]["sheet_id"], "dec")

