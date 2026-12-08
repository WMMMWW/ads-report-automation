from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from collectors.services.feishu_sheets import FeishuError
from collectors.services.feishu_workbook_export import export_rongfa_to_desktop


class Command(BaseCommand):
    help = "导出荣发飞书电子表格为 XLSX，并处理成 WPS 使用格式。"

    def handle(self, *args, **options):
        try:
            results = export_rongfa_to_desktop()
        except FeishuError as exc:
            self.stderr.write(str(exc))
            return
        self.stdout.write(json.dumps({"ok": True, "results": results}, ensure_ascii=False, indent=2))
