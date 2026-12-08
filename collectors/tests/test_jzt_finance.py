from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from collectors.services.jzt_orders import (
    JingzhuntongError,
    _finance_page_records,
    _json_response,
    apply_rongfa_finance_metrics,
)
from collectors.services.feishu_tencent_sync import (
    RONGFA_CONFIG,
    DailyMetrics,
    _rongfa_daily_values,
    sync_rongfa_finance_to_feishu,
)


def epoch_ms(day: date, hour: int = 12) -> int:
    return int(datetime(day.year, day.month, day.day, hour, tzinfo=ZoneInfo("Asia/Shanghai")).timestamp() * 1000)


class JztFinanceTests(SimpleTestCase):
    def test_accepts_finance_api_success_code_one_message(self):
        response = SimpleNamespace(json=lambda: {"code": 1, "msg": "成功", "data": {"data": []}})

        self.assertEqual(
            _json_response(response, "cash", allow_code_one_success=True)["msg"],
            "成功",
        )
        with self.assertRaises(JingzhuntongError):
            _json_response(response, "cash")

    def test_accepts_jzt_task_success_code_one_with_payload_and_no_message(self):
        response = SimpleNamespace(json=lambda: {"code": 1, "data": {"pk": 8129612}})

        self.assertEqual(
            _json_response(
                response,
                "创建导出任务",
                allow_code_one_success=True,
            )["data"]["pk"],
            8129612,
        )

    def test_rejects_code_one_without_message_or_payload(self):
        response = SimpleNamespace(json=lambda: {"code": 1})

        with self.assertRaisesRegex(JingzhuntongError, "接口未提供错误说明（code=1）"):
            _json_response(response, "创建导出任务", allow_code_one_success=True)

    def test_export_errors_include_alternate_message_and_code_fields(self):
        response = SimpleNamespace(json=lambda: {"code": 4601, "retMsg": "账号无权限"})

        with self.assertRaisesRegex(JingzhuntongError, "账号无权限（code=4601）"):
            _json_response(response, "创建导出任务")

    def test_export_errors_without_message_show_response_keys_not_none(self):
        response = SimpleNamespace(json=lambda: {"code": 4602, "data": {"ok": False}})

        with self.assertRaisesRegex(JingzhuntongError, "接口未提供错误说明（code=4602）"):
            _json_response(response, "创建导出任务")

    def test_extracts_paginated_rows_and_total(self):
        rows, total = _finance_page_records({
            "code": 1,
            "msg": "成功",
            "data": {"data": [{"amount": "12.50"}], "paginator": {"total": 7}},
        })

        self.assertEqual(rows, [{"amount": "12.50"}])
        self.assertEqual(total, 7)

    def test_rongfa_daily_layout_places_recharge_and_grant_without_changing_balance_formula(self):
        values, grant = _rongfa_daily_values(
            8,
            DailyMetrics(
                day=date(2026, 12, 7),
                cost=Decimal("100"),
                orders=Decimal("2"),
                gmv=Decimal("200"),
                refund_count=Decimal("1"),
                refund_gmv=Decimal("39.90"),
                recharge=Decimal("500"),
                grant_compensation=Decimal("12.34"),
            ),
            RONGFA_CONFIG,
        )

        self.assertEqual(values[10], 1)
        self.assertEqual(values[11], 39.9)
        self.assertEqual(values[13], 500)
        self.assertEqual(grant, 12.34)

    @patch("collectors.services.feishu_tencent_sync.put_values")
    @patch("collectors.services.feishu_tencent_sync._find_rongfa_daily_row", side_effect=[7, 8])
    @patch("collectors.services.feishu_tencent_sync._rongfa_header_row")
    @patch("collectors.services.feishu_tencent_sync._month_sheet_id", return_value="bku78t")
    @patch("collectors.services.feishu_tencent_sync._doc_for_config")
    def test_finance_only_sync_writes_n_and_p_without_touching_balance_column(
        self, doc_for_config, month_sheet, check_header, find_row, put
    ):
        run_date = date(2026, 12, 8)
        doc_for_config.return_value = SimpleNamespace(name="荣发")
        result = sync_rongfa_finance_to_feishu(
            {
                "account": "荣发_养血1",
                "applied": [
                    {"date": "2026-12-07", "recharge": "10.50", "grant_compensation": "2.00"},
                    {"date": "2026-12-08", "recharge": "0.00", "grant_compensation": "0.00"},
                ],
            },
            run_date=run_date,
        )

        self.assertEqual(result["mode"], "finance_only")
        self.assertEqual(
            [call.args[1] for call in put.call_args_list],
            ["bku78t!N7:N7", "bku78t!P7:P7", "bku78t!N8:N8", "bku78t!P8:P8"],
        )
        self.assertNotIn("O7", str(put.call_args_list))
        self.assertNotIn("O8", str(put.call_args_list))

    @patch("collectors.services.jzt_orders.fetch_jzt_finance_assignments")
    def test_aggregates_recharge_by_merchant_source_and_grant_by_creation_date(self, fetch):
        yesterday = date(2026, 12, 6)
        today = date(2026, 12, 7)
        fetch.return_value = {
            "cash": {
                "total": 2,
                "records": [
                    {
                        "createTime": epoch_ms(yesterday),
                        "assignPinVo": {"nickname": "商家账户"},
                        "amount": "50500.00",
                    },
                    {
                        "createTime": epoch_ms(today),
                        "assignPinVo": {"nickname": "其他账户"},
                        "amount": "900.00",
                    },
                ],
            },
            "award": {
                "total": 1,
                "records": [{"createTime": epoch_ms(today), "amount": "10.20"}],
            },
            "commission": {
                "total": 1,
                "records": [{"createTime": epoch_ms(yesterday), "amount": "3.40"}],
            },
        }
        report = {
            "daily_results": [
                {"date": today.isoformat(), "reports": [{"name": "荣发"}]},
                {"date": yesterday.isoformat(), "reports": [{"name": "荣发"}]},
            ]
        }

        result = apply_rongfa_finance_metrics(report, [yesterday, today])

        yesterday_item = report["daily_results"][1]["reports"][0]
        today_item = report["daily_results"][0]["reports"][0]
        self.assertEqual(yesterday_item["recharge"], Decimal("50500.00"))
        self.assertEqual(yesterday_item["grant_compensation"], Decimal("3.40"))
        self.assertEqual(today_item["recharge"], 0)
        self.assertEqual(today_item["grant_compensation"], Decimal("10.20"))
        self.assertEqual(result["applied"][0]["recharge"], "50500.00")

