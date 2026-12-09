from __future__ import annotations

from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase

from collectors.services.jzt_orders import apply_rongfa_jzt_metrics, query_rongfa_jzt_order_metrics


class RongfaJingzhuntongSkipTests(SimpleTestCase):
    def test_query_rongfa_orders_returns_jzt_counts_and_refunds(self):
        selected_day = date(2026, 12, 8)
        with (
            patch(
                "collectors.services.jzt_orders._export_and_parse_rongfa_jzt_orders",
                return_value=(
                    {"path": "orders.xlsx", "task_pk": "42"},
                    {
                        "source_rows": 9,
                        "stats": [{
                            "date": selected_day.isoformat(),
                            "total_orders": 7,
                            "paid_gmv": Decimal("456.00"),
                            "refund_orders": 2,
                            "refund_gmv": Decimal("99.00"),
                        }],
                    },
                ),
            ) as export_parse,
        ):
            result = query_rongfa_jzt_order_metrics([selected_day])

        export_parse.assert_called_once_with([selected_day])
        self.assertEqual(result["source_file"], "orders.xlsx")
        self.assertEqual(result["source_rows"], 9)
        self.assertEqual(result["applied"], [{
            "date": selected_day.isoformat(),
            "orders": 7,
            "paid_gmv": "456.00",
            "refund_count": 2,
            "refund_gmv": "99.00",
        }])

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
            ) as fetch_spend,
            patch(
                "collectors.services.jzt_orders.django_timezone.localdate",
                return_value=date(2026, 12, 9),
            ),
            patch(
                "collectors.services.tencent_agency_finance.fetch_agency_daily_cost",
                return_value=Decimal("123.45"),
            ) as fetch_agency_spend,
        ):
            result = apply_rongfa_jzt_metrics(
                report,
                [selected_day],
                include_orders=False,
            )

        export.assert_not_called()
        fetch_spend.assert_not_called()
        fetch_agency_spend.assert_called_once_with(selected_day, account="rongfa")
        self.assertEqual(report["daily_results"][0]["reports"][0]["cost"], Decimal("123.45"))
        self.assertEqual(report["daily_results"][0]["reports"][0]["orders"], Decimal("3"))
        self.assertEqual(report["daily_results"][0]["reports"][0]["gmv"], Decimal("299"))
        self.assertEqual(report["daily_results"][0]["reports"][0]["refund_count"], Decimal("1"))
        self.assertEqual(report["daily_results"][0]["reports"][0]["refund_gmv"], Decimal("99"))
        self.assertTrue(result["order_export_skipped"])

    def test_today_spend_uses_dynamic_integrated_jds_accounts(self):
        selected_day = date(2026, 12, 9)
        report = {
            "daily_results": [{
                "date": selected_day.isoformat(),
                "reports": [{"name": "荣发", "cost": Decimal("10")}],
            }]
        }
        with (
            patch("collectors.services.jzt_orders.export_jzt_order_file") as export,
            patch("collectors.services.xinquxian_jds.fetch_jds_spend") as pivot_spend,
            patch("collectors.services.jzt_orders.django_timezone.localdate", return_value=selected_day),
            patch(
                "collectors.services.tencent_jds_spend.fetch_integrated_jds_spend",
                return_value=Decimal("345.67"),
            ) as integrated_spend,
            patch("collectors.services.tencent_agency_finance.fetch_agency_daily_cost") as agency_spend,
        ):
            result = apply_rongfa_jzt_metrics(report, [selected_day], include_orders=False)

        export.assert_not_called()
        pivot_spend.assert_not_called()
        agency_spend.assert_not_called()
        integrated_spend.assert_called_once_with(selected_day, account="rongfa")
        self.assertEqual(report["daily_results"][0]["reports"][0]["cost"], Decimal("345.67"))
        self.assertEqual(result["applied"][0]["cost_source"], "腾讯 JDS 多账户（上海盟耀信息科技有限公司）")
