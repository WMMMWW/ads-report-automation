from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services.tencent_agency_finance import (
    AGENCY_COST_GROUPS,
    _check_response,
    _form_fields,
    fetch_agency_daily_cost,
    TencentAgencyFinanceError,
)


class _FakePage:
    def __init__(self, responses):
        self.url = "about:blank"
        self.responses = iter(responses)
        self.evaluate_args = []
        self.closed = False

    def goto(self, url, **_kwargs):
        self.url = url

    def wait_for_timeout(self, _milliseconds):
        return None

    def evaluate(self, _script, args):
        self.evaluate_args.append(args)
        return next(self.responses)

    def close(self):
        self.closed = True


class _FakeContext:
    def __init__(self, page, *, cookies=None):
        self.pages = []
        self.page = page
        self.cookie_values = (
            [{"name": "agency_uid", "value": "68044314"}]
            if cookies is None
            else cookies
        )

    def new_page(self):
        self.pages.append(self.page)
        return self.page

    def cookies(self, _urls):
        return self.cookie_values


class TencentAgencyFinanceTests(SimpleTestCase):
    def test_form_targets_selected_group_and_day_with_repeated_agency_filters(self):
        day = date(2026, 12, 8)
        fields = _form_fields(day, AGENCY_COST_GROUPS["rongfa"], 2, "68044314")

        self.assertIn(("begin_date", "2026-12-08"), fields)
        self.assertIn(("end_date", "2026-12-08"), fields)
        self.assertIn(("group_name", "陕西藏德康"), fields)
        self.assertIn(("agency_uid", "68044314"), fields)
        self.assertIn(("page", "2"), fields)
        self.assertEqual(
            [value for key, value in fields if key == "agency_uid_list[]"],
            ["68044314", "69092276", "77593774"],
        )
        self.assertEqual(AGENCY_COST_GROUPS["xinquxian"], "管佳康")

    def test_fetch_sums_all_pages_in_browser_session_and_uses_configured_group(self):
        day = date(2026, 12, 8)
        page = _FakePage([
            {
                "status": 200,
                "payload": {"code": 0, "data": {
                    "list": [{"uid": "a", "cost": "12.30"}],
                    "total_page": 2,
                }},
            },
            {
                "status": 200,
                "payload": {"code": 0, "data": {
                    "list": [{"uid": "b", "cost": "7.70"}],
                    "total_page": 2,
                }},
            },
        ])
        context = _FakeContext(page)

        with (
            patch("collectors.services.tencent_agency_finance.with_tencent_context", side_effect=lambda callback: callback(context)),
            patch("collectors.services.tencent_agency_finance.resolve_tencent_api_state", return_value=SimpleNamespace(g_tk="runtime-token")),
            patch("collectors.services.tencent_agency_finance.wait_for_tencent_request"),
        ):
            result = fetch_agency_daily_cost(day, account="xinquxian")

        self.assertEqual(result, Decimal("20.00"))
        self.assertEqual(len(page.evaluate_args), 2)
        first_form = page.evaluate_args[0]["fields"]
        self.assertIn(("group_name", "管佳康"), first_form)
        self.assertIn(("begin_date", "2026-12-08"), first_form)
        self.assertIn(("agency_uid", "68044314"), first_form)
        self.assertEqual(page.evaluate_args[0]["gTk"], "runtime-token")
        self.assertTrue(page.closed)

    def test_fetch_uses_summary_cost_when_detail_list_is_empty(self):
        day = date(2026, 12, 8)
        page = _FakePage([{
            "status": 200,
            "payload": {"code": 0, "data": {
                "list": [],
                "summary": {"cost": "3036.67", "gift_cost": "0"},
                "conf": {"page": 1, "page_size": 10, "total_num": 0, "total_page": 0},
            }},
        }])
        context = _FakeContext(page)

        with (
            patch("collectors.services.tencent_agency_finance.with_tencent_context", side_effect=lambda callback: callback(context)),
            patch("collectors.services.tencent_agency_finance.resolve_tencent_api_state", return_value=SimpleNamespace(g_tk="runtime-token")),
            patch("collectors.services.tencent_agency_finance.wait_for_tencent_request"),
        ):
            result = fetch_agency_daily_cost(day, account="rongfa")

        self.assertEqual(result, Decimal("3036.67"))
        self.assertEqual(len(page.evaluate_args), 1)
        self.assertTrue(page.closed)

    def test_missing_agency_uid_is_not_silently_queried(self):
        day = date(2026, 12, 8)
        context = _FakeContext(_FakePage([]), cookies=[])

        with (
            patch("collectors.services.tencent_agency_finance.with_tencent_context", side_effect=lambda callback: callback(context)),
            patch("collectors.services.tencent_agency_finance.resolve_tencent_api_state") as resolve_state,
        ):
            with self.assertRaisesRegex(TencentAgencyFinanceError, "agency_uid"):
                fetch_agency_daily_cost(day, account="rongfa")

        resolve_state.assert_not_called()

    def test_risk_response_requests_manual_relogin_instead_of_returning_zero(self):
        with self.assertRaisesRegex(TencentAgencyFinanceError, "110018"):
            _check_response(
                {"code": 110018, "msg": "您的网络环境可能有安全风险，请重新登录"},
                200,
            )

    def test_unknown_account_is_rejected(self):
        with self.assertRaisesRegex(TencentAgencyFinanceError, "未知"):
            fetch_agency_daily_cost(date(2026, 12, 8), account="other")
