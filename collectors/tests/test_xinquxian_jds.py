from __future__ import annotations

import csv
import tempfile
from datetime import date
from pathlib import Path

from django.test import SimpleTestCase

from collectors.services.xinquxian_jds import parse_attribution_csv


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
