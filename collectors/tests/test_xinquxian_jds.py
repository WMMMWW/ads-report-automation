from __future__ import annotations

import csv
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services.xinquxian_jds import compare_xinquxian_jds, parse_attribution_csv


class XinquxianJdsCsvTests(SimpleTestCase):
    def test_parse_tencent_orders_and_refunds_by_order_date(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "归因订单明细.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["订单状态", "付款金额（元）", "下单时间", "广告平台"],
                )
                writer.writeheader()
                writer.writerows(
                    [
                        {"订单状态": "支付", "付款金额（元）": "100.00", "下单时间": "2026-10-22 09:00:00", "广告平台": "腾讯"},
                        {"订单状态": "退款", "付款金额（元）": "200.00", "下单时间": "2026-10-22 10:00:00", "广告平台": "腾讯"},
                        {"订单状态": "支付", "付款金额（元）": "300.00", "下单时间": "2026-10-22 11:00:00", "广告平台": "其他"},
                        {"订单状态": "支付", "付款金额（元）": "", "下单时间": "2026-10-22 12:00:00", "广告平台": "腾讯"},
                    ]
                )
            result = parse_attribution_csv(path, [date(2026, 10, 22)])
            stats = result["stats"][0]
            self.assertEqual(stats["source_rows"], 3)
            self.assertEqual(stats["total_orders"], 2)
            self.assertEqual(stats["paid_orders"], 2)
            self.assertEqual(stats["paid_gmv"], 300)
            self.assertEqual(stats["refund_orders"], 1)
            self.assertEqual(stats["refund_gmv"], 200)

    def test_compare_uses_agency_finance_for_yesterday_and_dynamic_jds_for_today(self):
        yesterday = date(2026, 12, 8)
        today = date(2026, 12, 9)
        parsed = {
            "path": "orders.csv",
            "source_rows": 0,
            "stats": [
                {
                    "date": yesterday.isoformat(),
                    "total_orders": 0,
                    "paid_orders": 0,
                    "paid_gmv": Decimal("0"),
                    "refund_orders": 0,
                    "refund_gmv": Decimal("0"),
                },
                {
                    "date": today.isoformat(),
                    "total_orders": 0,
                    "paid_orders": 0,
                    "paid_gmv": Decimal("0"),
                    "refund_orders": 0,
                    "refund_gmv": Decimal("0"),
                },
            ],
        }
        with (
            patch("collectors.services.xinquxian_jds.parse_attribution_file", return_value=parsed),
            patch(
                "collectors.services.xinquxian_jds.fetch_agency_daily_cost",
                return_value=Decimal("123.45"),
            ) as agency_cost,
            patch(
                "collectors.services.xinquxian_jds.fetch_integrated_jds_spend",
                return_value=Decimal("67.89"),
            ) as integrated_cost,
            patch("collectors.services.xinquxian_jds.ensure_xinquxian_day_row", return_value=None),
        ):
            result = compare_xinquxian_jds(
                "orders.csv",
                yesterday=yesterday,
                today=today,
            )

        agency_cost.assert_called_once_with(yesterday, account="xinquxian")
        integrated_cost.assert_called_once_with(today, account="xinquxian")
        self.assertEqual(
            [item["spend_source"] for item in result["comparisons"]],
            ["腾讯代理商财务（管佳康）", "腾讯 JDS 多账户（广东储牌药业）"],
        )
        self.assertEqual(
            [item["pivot_spend"] for item in result["comparisons"]],
            ["123.45", "67.89"],
        )
