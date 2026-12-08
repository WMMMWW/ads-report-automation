from __future__ import annotations

import json
from datetime import date, datetime

from django.core.management.base import BaseCommand, CommandParser
from django.core.serializers.json import DjangoJSONEncoder

from collectors.services.feishu_tencent_sync import (
    BAINIAN_SHANGSHI_CONFIG,
    CAO_QINGHUA_CONFIG,
    RONGFA_CONFIG,
    RUILONGAN_CONFIG,
    ZHENSHUFU_CONFIG,
    run_balance_rollover_from_tencent_report,
    run_cash_account_rollover_from_tencent_report,
    run_disease_rollover_from_tencent_report,
    run_multi_channel_rollover_from_tencent_report,
    run_rollover_from_tencent_report,
)
from collectors.services.tencent_ads_reports import build_daily_report


class Command(BaseCommand):
    help = "每月 1 号将腾讯日报跨月同步到飞书表格。"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--as-of",
            help="按指定日期执行跨月逻辑，例如 2026-09-01。默认使用今天。",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="即使不是每月 1 号也执行，调试用。",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="只拉取并输出将要写入的数据，不写飞书。",
        )
        parser.add_argument(
            "--brand",
            choices=("ruilongan", "caoqinghua", "rongfa", "bainianshangshi", "zhenshufu", "all"),
            default="ruilongan",
            help="选择要同步的飞书表。默认只同步瑞隆安。",
        )

    def handle(self, *args, **options):
        run_date = self._parse_date(options.get("as_of"))
        brand = options.get("brand")
        tags = self._tags_for_brand(brand)
        report = build_daily_report(tags, include_yesterday=True)
        if options.get("dry_run"):
            payload = {
                "ok": True,
                "dry_run": True,
                "run_date": run_date.isoformat(),
                "brand": brand,
                "tags": tags,
                "daily_results": report.get("daily_results", []),
            }
        else:
            payload = self._run_sync(brand, report, run_date, options.get("force", False))
        self.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2, cls=DjangoJSONEncoder))

    @staticmethod
    def _parse_date(value: str | None) -> date:
        if not value:
            return datetime.now().date()
        return date.fromisoformat(value)

    @staticmethod
    def _tags_for_brand(brand: str) -> list[str]:
        if brand == "caoqinghua":
            return [CAO_QINGHUA_CONFIG.channels[0].report_name]
        if brand == "rongfa":
            return [RONGFA_CONFIG.report_name]
        if brand == "bainianshangshi":
            return [BAINIAN_SHANGSHI_CONFIG.report_name]
        if brand == "zhenshufu":
            return [ZHENSHUFU_CONFIG.report_name]
        if brand == "all":
            return [
                RUILONGAN_CONFIG.report_name,
                CAO_QINGHUA_CONFIG.channels[0].report_name,
                RONGFA_CONFIG.report_name,
                BAINIAN_SHANGSHI_CONFIG.report_name,
                ZHENSHUFU_CONFIG.report_name,
            ]
        return [RUILONGAN_CONFIG.report_name]

    @staticmethod
    def _run_sync(brand: str, report: dict, run_date: date, force: bool):
        if brand == "caoqinghua":
            return run_multi_channel_rollover_from_tencent_report(
                report,
                run_date=run_date,
                config=CAO_QINGHUA_CONFIG,
                force=force,
            )
        if brand == "rongfa":
            return run_balance_rollover_from_tencent_report(
                report,
                run_date=run_date,
                config=RONGFA_CONFIG,
                force=force,
            )
        if brand == "bainianshangshi":
            return run_cash_account_rollover_from_tencent_report(
                report,
                run_date=run_date,
                config=BAINIAN_SHANGSHI_CONFIG,
                force=force,
            )
        if brand == "zhenshufu":
            return run_disease_rollover_from_tencent_report(
                report,
                run_date=run_date,
                config=ZHENSHUFU_CONFIG,
                force=force,
            )
        if brand == "all":
            return {
                "ok": True,
                "results": [
                    run_rollover_from_tencent_report(
                        report,
                        run_date=run_date,
                        config=RUILONGAN_CONFIG,
                        force=force,
                    ),
                    run_multi_channel_rollover_from_tencent_report(
                        report,
                        run_date=run_date,
                        config=CAO_QINGHUA_CONFIG,
                        force=force,
                    ),
                    run_balance_rollover_from_tencent_report(
                        report,
                        run_date=run_date,
                        config=RONGFA_CONFIG,
                        force=force,
                    ),
                    run_cash_account_rollover_from_tencent_report(
                        report,
                        run_date=run_date,
                        config=BAINIAN_SHANGSHI_CONFIG,
                        force=force,
                    ),
                    run_disease_rollover_from_tencent_report(
                        report,
                        run_date=run_date,
                        config=ZHENSHUFU_CONFIG,
                        force=force,
                    ),
                ],
            }
        return run_rollover_from_tencent_report(
            report,
            run_date=run_date,
            config=RUILONGAN_CONFIG,
            force=force,
        )
