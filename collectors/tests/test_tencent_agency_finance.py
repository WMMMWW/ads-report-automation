from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

from django.test import SimpleTestCase

from collectors.services.tencent_agency_finance import (
    AGENCY_COST_GROUPS,
    RONGFA_AGENCY_UID,
    XINQUXIAN_AGENCY_UID,
    _check_response,
    _form_fields,
    fetch_agency_daily_cost,
    TencentAgencyFinanceError,
)


class _FakeRequest:
    def __init__(self, url, post_data):
        self.url = url
        self.post_data = post_data


class _FakePage:
    def __init__(self, responses):
        self.url = "about:blank"
        self.responses = iter(responses)
        self.evaluate_args = []
        self.listeners = {}
        self.closed = False

    def on(self, event, callback):
        self.listeners.setdefault(event, []).append(callback)

    def remove_listener(self, event, callback):
        self.listeners[event].remove(callback)

    def goto(self, url, **_kwargs):
        self.url = url
        request = _FakeRequest(
            "https://e.qq.com/agp/report/get_cost_rpt_list?g_tk=e-runtime-token",
            urlencode([
                ("agency_uid", "69092276"),
                ("begin_date", "2026-12-09"),
                ("end_date", "2026-12-09"),
            ]),
        )
        for callback in self.listeners.get("request", []):
            callback(request)

    def wait_for_timeout(self, _milliseconds):
        return None

    def evaluate(self, _script, args):
        self.evaluate_args.append(args)
        return next(self.responses)

    def close(self):
        self.closed = True


class _FakeContext:
    def __init__(self, page, *, agency_uid="68044314", cookies=None):
        self.pages = []
        self.page = page
        self.cookie_values = cookies if cookies is not None else [
            {"name": "agency_uid", "value": agency_uid}
        ]

    def new_page(self):
        self.pages.append(self.page)
        return self.page

    def cookies(self, _urls):
        return self.cookie_values


class TencentAgencyFinanceTests(SimpleTestCase):
    def test_rongfa_request_is_scoped_to_its_single_agency_uid(self):
        day = date(2026, 12, 9)
        fields = _form_fields(day, "rongfa", 1, RONGFA_AGENCY_UID)

        self.assertIn(("bm_id", "65889080"), fields)
        self.assertIn(("agency_uid", RONGFA_AGENCY_UID), fields)
        self.assertIn(("group_by[]", "agency_uid"), fields)
        self.assertEqual(
            [value for key, value in fields if key == "agency_uid_list[]"],
            [RONGFA_AGENCY_UID],
        )
        self.assertNotIn(("group_name", "陕西藏德康"), fields)
        self.assertEqual(dict((key, value) for key, value in fields if key != "agency_uid_list[]")["begin_date"], "2026-12-09")

    def test_xinquxian_keeps_its_existing_group_filter(self):
        fields = _form_fields(date(2026, 12, 9), "xinquxian", 2, "68044314")

        self.assertIn(("group_name", "管佳康"), fields)
        self.assertIn(("group_by[]", "uid"), fields)
        self.assertEqual(
            [value for key, value in fields if key == "agency_uid_list[]"],
            ["68044314", "69092276", "77593774"],
        )
        self.assertEqual(
            next(value for key, value in fields if key == "agency_uid"),
            XINQUXIAN_AGENCY_UID,
        )
        self.assertEqual(AGENCY_COST_GROUPS["xinquxian"], "管佳康")

    def test_xinquxian_uses_its_agency_uid_even_if_browser_cookie_is_rongfa(self):
        day = date(2026, 12, 9)
        page = _FakePage([{
            "status": 200,
            "payload": {"code": 0, "data": {
                "list": [],
                "summary": {"cost": "33581.17"},
            }},
        }])
        context = _FakeContext(page, agency_uid=RONGFA_AGENCY_UID)

        with (
            patch("collectors.services.tencent_agency_finance.with_tencent_context", side_effect=lambda callback: callback(context)),
            patch("collectors.services.tencent_agency_finance.wait_for_tencent_request"),
        ):
            result = fetch_agency_daily_cost(day, account="xinquxian")

        self.assertEqual(result, Decimal("33581.17"))
        query_fields = page.evaluate_args[0]["fields"]
        self.assertIn(("agency_uid", XINQUXIAN_AGENCY_UID), query_fields)
        self.assertIn(("group_name", "管佳康"), query_fields)
        self.assertEqual(
            [value for key, value in query_fields if key == "agency_uid_list[]"],
            ["68044314", "69092276", "77593774"],
        )
        self.assertTrue(page.closed)

    def test_fetch_uses_g_tk_captured_from_e_qq_and_sums_pages(self):
        day = date(2026, 12, 9)
        page = _FakePage([
            {
                "status": 200,
                "payload": {"code": 0, "data": {
                    "list": [{"agency_uid": "69092276", "cost": "12.30"}],
                    "total_page": 2,
                }},
            },
            {
                "status": 200,
                "payload": {"code": 0, "data": {
                    "list": [{"agency_uid": "69092276", "cost": "7.70"}],
                    "total_page": 2,
                }},
            },
        ])
        context = _FakeContext(page, agency_uid=RONGFA_AGENCY_UID)

        with (
            patch("collectors.services.tencent_agency_finance.with_tencent_context", side_effect=lambda callback: callback(context)),
            patch("collectors.services.tencent_agency_finance.wait_for_tencent_request"),
        ):
            result = fetch_agency_daily_cost(day, account="rongfa")

        self.assertEqual(result, Decimal("20.00"))
        self.assertEqual(len(page.evaluate_args), 2)
        self.assertEqual(page.evaluate_args[0]["gTk"], "e-runtime-token")
        first_fields = page.evaluate_args[0]["fields"]
        self.assertIn(("group_by[]", "agency_uid"), first_fields)
        self.assertEqual(
            [value for key, value in first_fields if key == "agency_uid_list[]"],
            [RONGFA_AGENCY_UID],
        )
        self.assertTrue(page.closed)

    def test_rongfa_requires_matching_current_browser_account(self):
        context = _FakeContext(_FakePage([]), agency_uid="68044314")

        with patch(
            "collectors.services.tencent_agency_finance.with_tencent_context",
            side_effect=lambda callback: callback(context),
        ):
            with self.assertRaisesRegex(TencentAgencyFinanceError, "预期 agency_uid=69092276"):
                fetch_agency_daily_cost(date(2026, 12, 9), account="rongfa")

        self.assertEqual(context.pages, [])

    def test_missing_agency_uid_is_not_silently_queried(self):
        context = _FakeContext(_FakePage([]), cookies=[])

        with patch(
            "collectors.services.tencent_agency_finance.with_tencent_context",
            side_effect=lambda callback: callback(context),
        ):
            with self.assertRaisesRegex(TencentAgencyFinanceError, "agency_uid"):
                fetch_agency_daily_cost(date(2026, 12, 9), account="rongfa")

        self.assertEqual(context.pages, [])

    def test_risk_and_expired_token_responses_are_errors_not_zero(self):
        with self.assertRaisesRegex(TencentAgencyFinanceError, "110018"):
            _check_response({"code": 110018, "msg": "网络环境可能有安全风险"}, 200)
        with self.assertRaisesRegex(TencentAgencyFinanceError, "120009"):
            _check_response({"code": 120009, "msg": "Ticket/Token is expired"}, 200)

    def test_unknown_account_is_rejected(self):
        with self.assertRaisesRegex(TencentAgencyFinanceError, "未知"):
            fetch_agency_daily_cost(date(2026, 12, 9), account="other")
