from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandParser
from django.core.serializers.json import DjangoJSONEncoder

from collectors.services.tencent_ads_reports import (
    build_daily_report,
    parse_tags,
)
from collectors.services.tag_config import configured_report_tags


class Command(BaseCommand):
    help = "使用当前 pytest Chrome 登录态拉取腾讯广告账号日报。"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--tag",
            action="append",
            dest="tags",
            help="只查询指定标签，可重复传入。默认使用 Dashboard 原始标签集合。",
        )
        parser.add_argument(
            "--today-only",
            action="store_true",
            help="只查询今天，不同时查询昨天。",
        )

    def handle(self, *args, **options):
        tags = options.get("tags") or configured_report_tags()
        tags = parse_tags("\n".join(tags))
        report = build_daily_report(
            tags,
            include_yesterday=not options.get("today_only", False),
        )
        self.stdout.write(
            json.dumps(report, ensure_ascii=False, indent=2, cls=DjangoJSONEncoder)
        )
