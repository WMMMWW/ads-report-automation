from __future__ import annotations

from django.core.management.base import BaseCommand, CommandParser

from collectors.services.collector import collect_login_states


class Command(BaseCommand):
    help = "启动或连接 Chrome CDP，按站点采集登录态摘要。"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--site",
            action="append",
            dest="sites",
            help="只采集指定站点 key，可重复传入。默认采集全部站点。",
        )
        parser.add_argument(
            "--keep-open",
            action="store_true",
            help="采集完成后等待回车，便于人工检查浏览器页面。",
        )

    def handle(self, *args, **options):
        results = collect_login_states(
            site_keys=options.get("sites"),
            keep_open=options.get("keep_open", False),
        )
        self.stdout.write(
            self.style.SUCCESS(f"已完成 {len(results)} 个站点的登录态采集。")
        )
