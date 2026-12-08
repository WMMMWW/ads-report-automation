from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from collectors.site_registry import get_site_registry


class Command(BaseCommand):
    help = "列出已配置的自动化站点。"

    def handle(self, *args, **options):
        sites = [
            config.public_dict()
            for config in get_site_registry().values()
        ]
        self.stdout.write(json.dumps(sites, ensure_ascii=False, indent=2))
