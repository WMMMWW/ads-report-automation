from __future__ import annotations

from datetime import date
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services import feishu_xinquxian_sync as sync


class XinquxianSheetSyncTests(SimpleTestCase):
    def test_writing_existing_current_day_row_makes_it_visible(self):
        day = date(2026, 12, 8)
        title = "新曲线-腾讯汇总"
        with (
            patch.object(sync, "find_sheet_by_title", return_value={"sheet_id": "dec"}),
            patch.object(sync, "sheet_id", return_value="dec"),
            patch.object(sync, "_sheet_values", return_value=[]),
            patch.object(sync, "_section_start_rows", return_value={title: 1}),
            patch.object(sync, "_summary_row", return_value=6),
            patch.object(sync, "_date_row_before_summary", return_value=5),
            patch.object(sync, "timezone") as timezone,
            patch.object(sync, "set_rows_visible") as set_visible,
        ):
            timezone.localdate.return_value = day

            result = sync.ensure_xinquxian_day_row(day, title, write=True)

        self.assertEqual(result["row"], 5)
        set_visible.assert_called_once_with(sync.XINQUXIAN_DOC, "dec", 4, 5, True)
