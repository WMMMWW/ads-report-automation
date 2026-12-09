from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services.jzt_orders import apply_rongfa_jzt_metrics


class RongfaJingzhuntongSkipTests(SimpleTestCase):
    def test_spend_uses_pivot_without_creating_jzt_order_export(self):
        selected_day = date(2026, 12, 8)
        report = {
            "daily_results": [{
                "date": selected_day.isoformat(),
                "reports": [{
                    "name": "荣发",
                    "cost": Decimal("10"),
                    "orders": Decimal("3"),
                    "gmv": Decimal("299"),
                    "refund_count": Decimal("1"),
                    "refund_gmv": Decimal("99"),
                }],
            }]
        }

        with (
            patch("collectors.services.jzt_orders.export_jzt_order_file") as export,
            patch(
                "collectors.services.xinquxian_jds.fetch_jds_spend",
                return_value=Decimal("123.45"),
            ) as fetch_spend,
        ):
            result = apply_rongfa_jzt_metrics(
                report,
                [selected_day],
                include_orders=False,
            )

        export.assert_not_called()
        fetch_spend.assert_called_once_with(
            selected_day,
            product="养血荣发",
            media_channel="",
            media_channel_exclude="京准通-JDS-巨量",
        )
        self.assertEqual(report["daily_results"][0]["reports"][0]["cost"], Decimal("123.45"))
        self.assertEqual(report["daily_results"][0]["reports"][0]["orders"], Decimal("3"))
        self.assertEqual(report["daily_results"][0]["reports"][0]["gmv"], Decimal("299"))
        self.assertEqual(report["daily_results"][0]["reports"][0]["refund_count"], Decimal("1"))
        self.assertEqual(report["daily_results"][0]["reports"][0]["refund_gmv"], Decimal("99"))
        self.assertTrue(result["order_export_skipped"])
