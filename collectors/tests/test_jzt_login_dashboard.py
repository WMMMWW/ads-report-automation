from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.test import Client, SimpleTestCase
from django.utils import timezone

from collectors.services.jzt_orders import ACCOUNTS, XINQUXIAN_LOGIN_URL


class JingzhuntongLoginDashboardTests(SimpleTestCase):
    def setUp(self):
        self.client = Client()
        self.url = "/reports/tencent-ads/"

    def test_dashboard_shows_separate_jzt_login_actions_and_hides_retired_actions(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertContains(response, "重新登录京准通（新曲线JDS）")
        self.assertContains(response, "重新登录京准通（荣发_养血3JDS）")
        self.assertContains(response, "重新登录京准通（荣发_养血1）")
        self.assertContains(response, "查询并同步荣发数据")
        self.assertContains(response, "查询荣发京准通订单")
        self.assertContains(response, "查询并同步荣发金额数据")
        self.assertContains(response, "查询新曲线数据")
        self.assertNotContains(response, "发送机器人")
        self.assertNotContains(response, "导出荣发 XLSX")
        self.assertNotContains(response, "新曲线归因订单 CSV")
        self.assertNotContains(response, "选择文件")

    def test_xinquxian_jzt_account_uses_cid_data_login_return_url(self):
        self.assertEqual(ACCOUNTS["xinquxian"].login_url, XINQUXIAN_LOGIN_URL)
        self.assertIn("%23%2Fcid-data", ACCOUNTS["xinquxian"].login_url)

    def test_new_curve_jzt_button_refreshes_only_its_session(self):
        with patch(
            "collectors.views.login_jzt_account",
            return_value={"status": "已确认并保存"},
        ) as login:
            response = self.client.post(
                self.url, {"action": "relogin_jzt_xinquxian"}
            )

        self.assertEqual(response.status_code, 200)
        login.assert_called_once_with("xinquxian")
        self.assertContains(response, "京准通（新曲线 JDS）登录态已确认并保存")

    def test_rongfa_jzt_button_refreshes_only_its_session(self):
        with patch(
            "collectors.views.login_jzt_account",
            return_value={"status": "已确认并保存"},
        ) as login:
            response = self.client.post(
                self.url, {"action": "relogin_jzt_rongfa"}
            )

        self.assertEqual(response.status_code, 200)
        login.assert_called_once_with("rongfa")
        self.assertContains(response, "京准通（荣发_养血3JDS）登录态已确认并保存")

    def test_rongfa_finance_jzt_button_refreshes_only_its_session(self):
        with patch(
            "collectors.views.login_jzt_account",
            return_value={"status": "已确认并保存"},
        ) as login:
            response = self.client.post(
                self.url, {"action": "relogin_jzt_rongfa_finance"}
            )

        self.assertEqual(response.status_code, 200)
        login.assert_called_once_with("rongfa_finance")
        self.assertContains(response, "京准通（荣发_养血1）登录态已确认并保存")

    def test_skipped_rongfa_query_exposes_matching_sync_action(self):
        report = {
            "daily_results": [],
            "api_state": {"user_id": "test", "source": "test"},
        }
        with (
            patch("collectors.views._build_split_tencent_report", return_value=report),
            patch("collectors.views._apply_rongfa_jzt_when_selected") as apply_jzt,
        ):
            response = self.client.post(
                self.url,
                {"action": "query_tencent_skip_rongfa", "tags": "荣发"},
            )

        self.assertEqual(response.status_code, 200)
        apply_jzt.assert_called_once()
        self.assertContains(response, 'value="sync_feishu_skip_rongfa"')
        self.assertContains(response, "同步到飞书（跳过荣发）")

    def test_skipped_rongfa_sync_bypasses_both_rongfa_imports(self):
        from collectors.services.feishu_tencent_sync import FEISHU_DAILY_SYNC_TAGS
        from collectors.views import _run_tencent_feishu_sync_unlocked

        report = {"daily_results": [], "api_state": {"user_id": "test"}}
        with (
            patch("collectors.views._build_split_tencent_report", return_value=report) as build,
            patch("collectors.views.apply_rongfa_jzt_metrics") as apply_jzt,
            patch("collectors.views.apply_rongfa_finance_metrics") as apply_finance,
            patch("collectors.views.sync_tencent_report_to_feishu", return_value={"ok": True}),
            patch("collectors.views.sync_cid_report_to_feishu", return_value={"ok": True}),
        ):
            _run_tencent_feishu_sync_unlocked(skip_rongfa_jds=True)

        build.assert_called_once_with(
            FEISHU_DAILY_SYNC_TAGS,
            include_yesterday=True,
            skip_juhuomai_tags={"荣发"},
        )
        apply_jzt.assert_not_called()
        apply_finance.assert_not_called()

    def test_default_tencent_sync_keeps_rongfa_but_skips_jzt_order_export(self):
        from collectors.views import _run_tencent_feishu_sync_unlocked

        run_date = timezone.localdate()
        report = {"daily_results": [], "api_state": {"user_id": "test"}}
        with (
            patch("collectors.views._build_split_tencent_report", return_value=report),
            patch("collectors.views.apply_rongfa_jzt_metrics") as apply_jzt,
            patch("collectors.views.apply_rongfa_finance_metrics") as apply_finance,
            patch("collectors.views.sync_tencent_report_to_feishu", return_value={"ok": True}) as sync_regular,
            patch("collectors.views.sync_cid_report_to_feishu", return_value={"ok": True}),
        ):
            _run_tencent_feishu_sync_unlocked()

        days = [run_date - timedelta(days=1), run_date]
        apply_jzt.assert_called_once_with(report, days, include_orders=False)
        apply_finance.assert_called_once_with(report, days)
        sync_regular.assert_called_once_with(report, run_date=run_date, skip_reports=None)

    def test_regular_rongfa_query_uses_pivot_without_jzt_order_export(self):
        run_date = timezone.localdate()
        report = {
            "daily_results": [],
            "api_state": {"user_id": "test", "source": "test"},
        }
        with (
            patch("collectors.views._build_split_tencent_report", return_value=report),
            patch("collectors.views.apply_rongfa_jzt_metrics") as apply_jzt,
        ):
            response = self.client.post(
                self.url,
                {"action": "query_tencent", "tags": "荣发"},
            )

        self.assertEqual(response.status_code, 200)
        apply_jzt.assert_called_once_with(
            report,
            [run_date - timedelta(days=1), run_date],
            include_orders=False,
        )

    def test_skip_rongfa_sync_button_runs_skip_mode(self):
        report = {
            "daily_results": [],
            "api_state": {"user_id": "test", "source": "test"},
        }
        sync_result = {"regular": {"ok": True}, "cid": {"ok": True}}
        with patch(
            "collectors.views._run_tencent_feishu_sync",
            return_value=(report, sync_result),
        ) as sync:
            response = self.client.post(
                self.url,
                {"action": "sync_feishu_skip_rongfa", "tags": "荣发"},
            )

        self.assertEqual(response.status_code, 200)
        sync.assert_called_once_with(skip_rongfa_jds=True)
        self.assertContains(response, "本次跳过荣发日报、JDS 和财务数据")

    def test_rongfa_button_queries_jzt_orders_and_syncs_only_rongfa(self):
        from django.utils import timezone

        run_date = timezone.localdate()
        report = {
            "daily_results": [
                {"date": run_date.isoformat(), "reports": []},
                {"date": (run_date - timedelta(days=1)).isoformat(), "reports": []},
            ],
            "api_state": {"user_id": "test", "source": "test"},
        }
        sync_result = {
            "ok": True,
            "mode": "daily_rows",
            "results": [{"doc": "荣发", "rows": [run_date.day, run_date.day - 1]}],
        }
        with (
            patch("collectors.views._build_split_tencent_report", return_value=report) as build,
            patch("collectors.views.apply_rongfa_jzt_metrics", return_value={"source_file": "test.xlsx"}) as apply_jzt,
            patch("collectors.views.apply_rongfa_finance_metrics", return_value={"applied": []}) as apply_finance,
            patch("collectors.views.sync_rongfa_report_to_feishu", return_value=sync_result) as sync_rongfa,
            patch("collectors.views._run_tencent_feishu_sync") as full_sync,
        ):
            response = self.client.post(self.url, {"action": "query_sync_rongfa"})

        self.assertEqual(response.status_code, 200)
        build.assert_called_once_with(
            ["荣发"],
            include_yesterday=True,
            skip_juhuomai_tags={"荣发"},
        )
        apply_jzt.assert_called_once_with(
            report,
            [run_date - timedelta(days=1), run_date],
            include_orders=True,
        )
        apply_finance.assert_called_once_with(
            report,
            [run_date - timedelta(days=1), run_date],
        )
        sync_rongfa.assert_called_once_with(report, run_date=run_date)
        full_sync.assert_not_called()
        self.assertContains(response, "荣发今天和昨天的数据已查询并同步到荣发飞书表")

    def test_rongfa_jzt_orders_button_queries_without_syncing_feishu(self):
        from django.utils import timezone

        result = {
            "source_file": "orders.xlsx",
            "source_rows": 12,
            "applied": [{
                "date": timezone.localdate().isoformat(),
                "orders": 8,
                "paid_gmv": "456.00",
                "refund_count": 2,
                "refund_gmv": "99.00",
            }],
        }
        with (
            patch("collectors.views._run_rongfa_jzt_orders_query", return_value=result) as query,
            patch("collectors.views.sync_rongfa_report_to_feishu") as sync,
        ):
            response = self.client.post(
                self.url,
                {"action": "query_rongfa_jzt_orders"},
            )

        self.assertEqual(response.status_code, 200)
        query.assert_called_once_with()
        sync.assert_not_called()
        self.assertContains(response, "荣发京准通订单核对")
        self.assertContains(response, "退款次数")
        self.assertContains(response, "456.00")

    def test_rongfa_finance_button_queries_and_syncs_finance_only(self):
        from django.utils import timezone

        finance_result = {
            "account": "荣发_养血1",
            "applied": [
                {"date": (timezone.localdate() - timedelta(days=1)).isoformat(), "recharge": "0.00", "grant_compensation": "0.00"},
                {"date": timezone.localdate().isoformat(), "recharge": "0.00", "grant_compensation": "0.00"},
            ],
        }
        sync_result = {
            "ok": True,
            "mode": "finance_only",
            "results": [{"doc": "荣发", "rows": [7, 8]}],
            "rongfa_finance": finance_result,
        }
        with (
            patch("collectors.views._run_rongfa_finance_query_and_sync", return_value=(finance_result, sync_result)) as query_sync,
            patch("collectors.views._run_rongfa_query_and_sync") as full_sync,
        ):
            response = self.client.post(self.url, {"action": "query_sync_rongfa_finance"})

        self.assertEqual(response.status_code, 200)
        query_sync.assert_called_once_with()
        full_sync.assert_not_called()
        self.assertContains(response, "仅更新 N、P 列")
