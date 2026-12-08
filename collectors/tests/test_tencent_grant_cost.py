from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services import tencent_ads_reports as reports
from collectors.services.tencent_session import TencentApiState


class TencentGrantCostTests(SimpleTestCase):
    def test_calcium_gluconate_uses_tencent_label_alias(self):
        state = TencentApiState("tk", "trace", "trans", 42, "test")
        body = {"code": 0, "data": {"list": [], "page_info": {"total_page": 1}}}
        with (
            patch.object(reports, "_fetch_json", return_value=body) as fetch,
            patch.object(reports, "_tencent_headers", return_value={}),
        ):
            reports.account_rows(object(), state, "葡萄糖酸钙", date(2026, 12, 4))

        self.assertEqual(fetch.call_args.kwargs["payload"]["comments"], ["葡萄糖"])

    def test_filters_compensation_accounts_and_sums_all_pages(self):
        state = TencentApiState("tk", "trace", "trans", 42, "test")
        bodies = [
            {
                "code": 0,
                "data": {
                    "list": [
                        {"account_type_name": "补偿虚拟金账户", "acct_out_pay": "12.30", "out_sum": "9999.99"},
                        {"account_type_name": "现金账户", "acct_out_pay": "900.00", "out_sum": "19999.99"},
                    ],
                    "page_info": {"total_page": 2},
                },
            },
            {
                "code": 0,
                "data": {
                    "list": [
                        {"account_type_name": "补偿虚拟金账户", "acct_out_pay": "4.56", "out_sum": "20000.00"},
                    ],
                    "page_info": {"total_page": 2},
                },
            },
        ]
        with (
            patch.object(reports, "_fetch_json", side_effect=bodies) as fetch,
            patch.object(reports, "_tencent_headers", return_value={}),
        ):
            result = reports.grant_cost_for_business_units(
                object(), state, [91314884, "91314884"], date(2026, 11, 10)
            )

        self.assertEqual(result, reports.Decimal("16.86"))
        self.assertEqual(fetch.call_count, 2)
        first_payload = fetch.call_args_list[0].kwargs["payload"]
        self.assertEqual(first_payload["business_id"], 91314884)
        self.assertEqual(first_payload["start_day"], "2026-11-10")
        self.assertEqual(first_payload["end_day"], "2026-11-10")
        self.assertEqual(first_payload["page_size"], 20)
        self.assertIn("acct_out_pay", first_payload["require_field_list"])
        self.assertEqual(fetch.call_args_list[0].kwargs["params"]["business_type"], "6")

    def test_uses_cache_for_repeated_business_unit_and_day(self):
        state = TencentApiState("tk", "trace", "trans", 42, "test")
        cache = {("2026-11-10", "91314884"): reports.Decimal("7.25")}
        with patch.object(reports, "_fetch_json") as fetch:
            result = reports.grant_cost_for_business_units(
                object(), state, [91314884], date(2026, 11, 10), cache
            )

        self.assertEqual(result, reports.Decimal("7.25"))
        fetch.assert_not_called()

    def test_missing_business_unit_is_an_error(self):
        with self.assertRaisesRegex(reports.TencentAdsError, "业务单元 ID"):
            reports.grant_cost_for_business_units(
                object(),
                TencentApiState("tk", "trace", "trans", 42, "test"),
                [],
                date(2026, 11, 10),
            )


class TencentTagSearchCaliberTests(SimpleTestCase):
    def test_tag_search_uses_account_list_conversion_callback_value(self):
        state = TencentApiState("tk", "trace", "trans", 42, "test")
        body = {"code": 0, "data": {"list": [], "page_info": {"total_page": 1}}}
        with (
            patch.object(reports, "_fetch_json", return_value=body) as fetch,
            patch.object(reports, "_tencent_headers", return_value={}),
        ):
            reports.account_rows(
                object(), state, "调经膏", date(2026, 11, 30), filter_empty_data=0
            )

        payload = fetch.call_args.kwargs["payload"]
        self.assertEqual(payload["time_line"], "REPORT_TIME")
        self.assertEqual(payload["comments"], ["京万红"])

    def test_jds_insights_keeps_its_public_reporting_time_enum(self):
        state = TencentApiState("tk", "trace", "trans", 42, "test")
        body = {"code": 0, "data": {"list": []}}
        with (
            patch.object(reports, "jds_account_ids", return_value=[123]),
            patch.object(reports, "_fetch_json", return_value=body) as fetch,
            patch.object(reports, "_tencent_headers", return_value={}),
        ):
            reports.jds_report(object(), state, date(2026, 11, 30))

        payload = fetch.call_args.kwargs["payload"]
        self.assertEqual(payload["time_line"], "REPORTING_TIME")


class TencentGrantLagTests(SimpleTestCase):
    @staticmethod
    def _report_for_day(selected_day: date, today: date):
        context = object()
        state = TencentApiState("tk", "trace", "trans", 42, "test")
        cid_metrics = SimpleNamespace(
            total_order_count=0,
            payment_order_count=0,
            payment_gmv=reports.Decimal("0"),
            refund_order_count=0,
            refund_amount=reports.Decimal("0"),
            source="test",
        )
        with (
            patch.object(reports, "account_rows", return_value=[]),
            patch.object(reports, "grant_cost_for_tag", return_value=reports.Decimal("17.25")) as grant,
            patch.object(reports, "fetch_cid_metrics", return_value=cid_metrics),
        ):
            items, _ = reports.report_for_tags(
                context, state, ["肠胃宁"], selected_day, today, {}
            )
        return items[0], grant

    def test_today_skips_unavailable_grant_query(self):
        today = date(2026, 12, 3)
        item, grant = self._report_for_day(today, today)

        self.assertIsNone(item["grant_cost"])
        grant.assert_not_called()

    def test_yesterday_queries_and_returns_grant_cost(self):
        today = date(2026, 12, 3)
        yesterday = date(2026, 12, 2)
        item, grant = self._report_for_day(yesterday, today)

        self.assertEqual(item["grant_cost"], reports.Decimal("17.25"))
        grant.assert_called_once()
        self.assertEqual(grant.call_args.args[4], yesterday)


class TencentGrantDayGuardTests(SimpleTestCase):
    @staticmethod
    def _today() -> date:
        return reports.datetime.now(reports.ZoneInfo("Asia/Shanghai")).date()

    def test_business_unit_query_does_not_call_finance_api_for_today(self):
        today = self._today()
        with patch.object(reports, "_fetch_json") as fetch:
            result = reports.grant_cost_for_business_units(
                object(),
                TencentApiState("tk", "trace", "trans", 42, "test"),
                [91314884],
                today,
            )

        self.assertIsNone(result)
        fetch.assert_not_called()

    def test_future_as_of_cannot_bypass_actual_today_guard(self):
        today = self._today()
        with patch.object(reports, "_fetch_json") as fetch:
            result = reports.grant_cost_for_business_units(
                object(),
                TencentApiState("tk", "trace", "trans", 42, "test"),
                [91314884],
                today,
                today=today + timedelta(days=1),
            )

        self.assertIsNone(result)
        fetch.assert_not_called()

    def test_tag_query_skips_today_before_fallback_account_search(self):
        today = self._today()
        with (
            patch.object(reports, "account_rows") as account_search,
            patch.object(reports, "_fetch_json") as fetch,
        ):
            result = reports.grant_cost_for_tag(
                object(),
                TencentApiState("tk", "trace", "trans", 42, "test"),
                "肠胃宁",
                [],
                today,
            )

        self.assertIsNone(result)
        account_search.assert_not_called()
        fetch.assert_not_called()
