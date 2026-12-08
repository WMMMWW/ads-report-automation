from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from django.core.management.base import BaseCommand, CommandParser

from collectors.services.feishu_xinquxian_sync import (
    sync_xinquxian_juhuomai_orders,
    write_xinquxian_juhuomai_orders,
)
from collectors.services.juhuomai_xinquxian import export_and_parse_xinquxian_orders
from collectors.services.tencent_ads_reports import build_daily_report_by_accounts


class Command(BaseCommand):
    help = "分别导出并解析新曲线聚好麦昨天和今天的订单，再写入对应日期行。"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--as-of",
            help="以指定日期作为今天，例如 2026-10-23；默认使用本机今天。",
        )

    def handle(self, *args, **options):
        as_of = date.fromisoformat(options["as_of"]) if options.get("as_of") else datetime.now().date()
        report = None
        report_error = ""
        try:
            report = build_daily_report_by_accounts(
                [("xinquxian", ["新曲线", "-通"])],
                include_yesterday=True,
            )
        except Exception as exc:
            # 聚好麦订单写入不应被过期的腾讯登录态阻断。
            report_error = str(exc)
        results = []
        for target_day in (as_of - timedelta(days=1), as_of):
            self.stdout.write(f"开始处理 {target_day.isoformat()} 的聚好麦订单导出…", ending="\n")
            parsed = export_and_parse_xinquxian_orders(target_day)
            if report is not None:
                synced = sync_xinquxian_juhuomai_orders(
                    report,
                    parsed,
                    write_orders=True,
                )
            else:
                synced = write_xinquxian_juhuomai_orders(parsed)
            results.append(
                {
                    "date": target_day.isoformat(),
                    "archive": parsed.get("exported_archive", ""),
                    "source_rows": parsed.get("source_rows", 0),
                    "unique_rows": parsed.get("unique_rows", 0),
                    "comparisons": synced.get("comparisons", []),
                }
            )
            self.stdout.write(f"已完成 {target_day.isoformat()}：写入对应日期行。", ending="\n")

        self.stdout.write(
            json.dumps(
                {"ok": True, "tencent_report_error": report_error, "results": results},
                ensure_ascii=False,
                indent=2,
            )
        )
