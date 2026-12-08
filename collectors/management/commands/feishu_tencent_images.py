from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandParser
from django.core.serializers.json import DjangoJSONEncoder

from collectors.services.feishu_tencent_images import (
    build_tencent_feishu_images,
    desktop_output_dir,
)


class Command(BaseCommand):
    help = "读取腾讯广告飞书日报表格，将非隐藏行渲染为本地 PNG 图片。"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--as-of", help="按指定日期生成图片，例如 2026-08-11。默认使用今天。")
        parser.add_argument("--output-dir", help="图片输出目录。默认输出到桌面“腾讯广告飞书图片”。")

    def handle(self, *args, **options):
        run_date = self._parse_date(options.get("as_of"))
        output_dir = Path(options["output_dir"]) if options.get("output_dir") else desktop_output_dir()
        results = build_tencent_feishu_images(run_date=run_date, output_dir=output_dir)
        payload = {
            "ok": True,
            "run_date": run_date.isoformat(),
            "output_dir": str(output_dir),
            "results": [result.__dict__ for result in results],
        }
        self.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2, cls=DjangoJSONEncoder))

    @staticmethod
    def _parse_date(value: str | None) -> date:
        if not value:
            return datetime.now().date()
        return date.fromisoformat(value)
