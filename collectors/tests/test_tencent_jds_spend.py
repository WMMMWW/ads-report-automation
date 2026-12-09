from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services.tencent_jds_spend import (
    OPERATION_STATUSES,
    TencentJdsSpendError,
    fetch_integrated_jds_spend,
)


class _FakeContext:
    def cookies(self, _urls):
        return []


class TencentJdsSpendTests(SimpleTestCase):
    def test_searches_all_pages_deduplicates_accounts_and_uses_all_statuses(self):
        day = date(2026, 12, 9)
        account_name = "广东储牌药业有限公司"
        responses = [
            {"code": 0, "data": {
                "list": [
                    {"account_name": account_name, "account_id": 11},
                    {"account_name": account_name, "account_id": 12},
                ],
                "conf": {"total_page": 2},
            }},
            {"code": 0, "data": {
                "list": [
                    {"account_name": account_name, "account_id": 12},
                    {"account_name": account_name, "account_id": 13},
                ],
                "conf": {"total_page": 2},
            }},
            {"code": 0, "data": {"list": [{"report": {"cost": "1,234.56"}}]}},
        ]
        context = _FakeContext()
        with (
            patch("collectors.services.tencent_jds_spend.with_tencent_context", side_effect=lambda cb: cb(context)),
            patch("collectors.services.tencent_jds_spend.resolve_tencent_api_state", return_value=SimpleNamespace(
                g_tk="runtime-token", trace_id="trace", trans_id="trans"
            )),
            patch("collectors.services.tencent_jds_spend._fetch_json", side_effect=responses) as fetch,
        ):
            result = fetch_integrated_jds_spend(day, account="xinquxian")

        self.assertEqual(result, Decimal("1234.56"))
        self.assertEqual(fetch.call_count, 3)
        report_call = fetch.call_args_list[-1]
        self.assertEqual(report_call.kwargs["payload"]["account_id_list"], [11, 12, 13])
        self.assertEqual(report_call.kwargs["payload"]["date_range"], {
            "start_date": "2026-12-09", "end_date": "2026-12-09"
        })
        self.assertEqual(report_call.kwargs["payload"]["time_line"], "REQUEST_TIME")
        self.assertEqual(
            report_call.kwargs["payload"]["filtering"][0]["values"],
            list(OPERATION_STATUSES),
        )
        self.assertEqual(
            report_call.kwargs["payload"]["filtering"][0]["operator"], "IN"
        )

    def test_account_name_mismatch_warns_and_stops_before_spend_query(self):
        context = _FakeContext()
        with (
            patch("collectors.services.tencent_jds_spend.with_tencent_context", side_effect=lambda cb: cb(context)),
            patch("collectors.services.tencent_jds_spend.resolve_tencent_api_state", return_value=SimpleNamespace(
                g_tk="runtime-token", trace_id="trace", trans_id="trans"
            )),
            patch("collectors.services.tencent_jds_spend._fetch_json", return_value={"code": 0, "data": {
                "list": [{"account_name": "意外账户", "account_id": 11}], "conf": {"total_page": 1}
            }}) as fetch,
        ):
            with self.assertRaisesRegex(TencentJdsSpendError, "账户名校验警告"):
                fetch_integrated_jds_spend(date(2026, 12, 9), account="xinquxian")

        fetch.assert_called_once()

    def test_empty_report_is_not_silently_treated_as_zero(self):
        context = _FakeContext()
        responses = [
            {"code": 0, "data": {"list": [{"account_name": "上海盟耀信息科技有限公司", "account_id": 21}], "conf": {"total_page": 1}}},
            {"code": 0, "data": {"list": [], "warning_message": "no result"}},
        ]
        with (
            patch("collectors.services.tencent_jds_spend.with_tencent_context", side_effect=lambda cb: cb(context)),
            patch("collectors.services.tencent_jds_spend.resolve_tencent_api_state", return_value=SimpleNamespace(
                g_tk="runtime-token", trace_id="trace", trans_id="trans"
            )),
            patch("collectors.services.tencent_jds_spend._fetch_json", side_effect=responses),
        ):
            with self.assertRaisesRegex(TencentJdsSpendError, "不可确认"):
                fetch_integrated_jds_spend(date(2026, 12, 9), account="rongfa")
