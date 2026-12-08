from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from django.core.management.base import BaseCommand, CommandParser
from django.core.serializers.json import DjangoJSONEncoder

from collectors.services.feishu_tencent_images import (
    desktop_output_dir,
    send_tencent_feishu_images_to_bot,
)


class Command(BaseCommand):
    help = "生成腾讯广告飞书日报图片并发送到应用机器人。"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--as-of", help="按指定日期生成图片，例如 2026-08-11。默认使用今天。")
        parser.add_argument("--output-dir", help="图片输出目录。默认输出到桌面“腾讯广告飞书图片”。")

    def handle(self, *args, **options):
        run_date = self._parse_date(options.get("as_of"))
        output_dir = Path(options["output_dir"]) if options.get("output_dir") else desktop_output_dir()
        results = send_tencent_feishu_images_to_bot(
            run_date=run_date,
            output_dir=output_dir,
        )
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
