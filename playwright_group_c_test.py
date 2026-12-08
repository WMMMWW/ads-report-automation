"""兼容旧命令的入口。

推荐新命令：
    py manage.py collect_login_states --keep-open
"""

from __future__ import annotations

import os
import sys


def main() -> None:
    os.environ["DJANGO_SETTINGS_MODULE"] = "site_automation.settings"

    from django.core.management import execute_from_command_line

    execute_from_command_line(
        [
            sys.argv[0],
            "collect_login_states",
            "--keep-open",
            *sys.argv[1:],
        ]
    )


if __name__ == "__main__":
    main()
