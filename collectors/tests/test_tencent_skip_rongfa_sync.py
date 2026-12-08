from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services import feishu_tencent_sync as sync


class TencentSkipRongfaSyncTests(SimpleTestCase):
    def test_daily_sync_can_skip_rongfa_sheet(self):
        report = {"daily_results": []}
        with (
            patch.object(sync, "ensure_blocking_validations_passed"),
            patch.object(sync, "_doc_for_config", return_value=SimpleNamespace(name="瑞隆安")) as get_doc,
            patch.object(sync, "_month_sheet_id", return_value="sheet"),
            patch.object(sync, "metrics_from_tencent_report", return_value=object()),
            patch.object(sync, "_sync_single_daily_rows", return_value={"doc": "瑞隆安"}),
            patch.object(sync, "sync_cash_account_previous_day_from_tencent_report", return_value={"doc": "百年尚氏"}) as sync_bainian,
            patch.object(sync, "_sync_balance_daily_rows") as sync_rongfa,
        ):
            result = sync.sync_tencent_report_to_feishu(
                report,
                run_date=date(2026, 12, 8),
                skip_reports={"荣发"},
            )

        get_doc.assert_called_once_with(sync.RUILONGAN_CONFIG)
        sync_bainian.assert_called_once()
        sync_rongfa.assert_not_called()
        self.assertEqual(len(result["results"]), 2)

    def test_month_start_rollover_can_skip_rongfa_sheet(self):
        report = {"daily_results": []}
        with (
            patch.object(sync, "ensure_blocking_validations_passed"),
            patch.object(sync, "run_rollover_from_tencent_report", return_value={"doc": "瑞隆安"}) as rollover,
            patch.object(sync, "run_balance_rollover_from_tencent_report") as rongfa_rollover,
            patch.object(sync, "sync_cash_account_previous_day_from_tencent_report", return_value={"doc": "百年尚氏"}) as sync_bainian,
        ):
            result = sync.sync_tencent_report_to_feishu(
                report,
                run_date=date(2026, 12, 1),
                skip_reports={"荣发"},
            )

        rollover.assert_called_once()
        rongfa_rollover.assert_not_called()
        sync_bainian.assert_called_once()
        self.assertEqual(len(result["results"]), 2)
