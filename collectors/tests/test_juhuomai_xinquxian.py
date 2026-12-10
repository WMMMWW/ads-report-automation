from __future__ import annotations

import io
import json
import tempfile
import zipfile
from datetime import date
from pathlib import Path

from django.test import SimpleTestCase
from openpyxl import Workbook

from collectors.services import juhuomai_xinquxian as parser


class JuhuomaiXinquxianParserTests(SimpleTestCase):
    def test_address_change_notice_is_made_click_through(self):
        state = {"script": ""}

        class Page:
            def evaluate(self, script):
                state["script"] = script

        parser._allow_address_notice_clickthrough(Page())

        self.assertIn(".address-change-notice", state["script"])
        self.assertIn('pointerEvents = "none"', state["script"])

    def test_download_center_station_message_modal_is_dismissed(self):
        state = {
            "visible": True,
            "seconds_left": 5,
            "scrolled_to_end": False,
            "confirm_clicks": 0,
        }

        class MissingCloseButton:
            def count(self):
                return 0

        class ConfirmButton:
            def count(self):
                return 1

            @property
            def first(self):
                return self

            def is_visible(self):
                return state["visible"]

            def is_enabled(self):
                return state["seconds_left"] <= 0 and state["scrolled_to_end"]

            def evaluate(self, _script):
                state["confirm_clicks"] += 1
                state["visible"] = False

        class Content:
            def count(self):
                return 1

            @property
            def first(self):
                return self

            def evaluate(self, _script):
                state["scrolled_to_end"] = True

        class Modal:
            @property
            def first(self):
                return self

            def count(self):
                return int(state["visible"])

            def locator(self, _selector):
                if _selector == ".detail-content.common_scroll_y":
                    return Content()
                return MissingCloseButton()

            def get_by_role(self, _role, name=None):
                return ConfirmButton()

        class Page:
            keyboard = type("Keyboard", (), {"press": lambda *_args: None})()

            def locator(self, _selector):
                return Modal()

            def wait_for_timeout(self, timeout):
                state["seconds_left"] -= timeout / 1000

        parser._dismiss_station_message_modal(Page())

        self.assertFalse(state["visible"])
        self.assertEqual(state["confirm_clicks"], 1)

    def test_duplicate_exports_are_deduplicated_and_split_by_nonvideo(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "数据"
        sheet.append(["订单编号", "支付时间", "实付金额", "订单状态", "所属项目", "投放人"])
        sheet.append(["A", "2026-10-21 10:00:00", 100, "已支付", "视频号项目", "甲"])
        sheet.append(["B", "2026-10-21 11:00:00", 200, "已关闭", "非视频号项目", "乙"])
        sheet.append(["C", None, 50, "待支付", "非视频号项目", "丙"])
        content = io.BytesIO()
        workbook.save(content)

        with self.subTest("same export repeated"), tempfile.TemporaryDirectory(
            prefix="jhm-xinquxian-test-"
        ) as temp_dir:
            original_incoming = parser.DEFAULT_INCOMING_DIR
            original_result = parser.DEFAULT_RESULT_DIR
            try:
                parser.DEFAULT_INCOMING_DIR = Path(temp_dir)
                parser.DEFAULT_RESULT_DIR = parser.DEFAULT_INCOMING_DIR / "result"
                for suffix in ("one", "two"):
                    with zipfile.ZipFile(
                        parser.DEFAULT_INCOMING_DIR / f"orderList_20261021_{suffix}.zip",
                        "w",
                    ) as archive:
                        archive.writestr(f"{suffix}.xlsx", content.getvalue())

                result = parser.parse_xinquxian_orders(date(2026, 10, 21))
                self.assertEqual(result["source_rows"], 6)
                self.assertEqual(result["unique_rows"], 3)
                self.assertEqual(result["total"]["paid_orders"], 2)
                self.assertEqual(result["total"]["paid_gmv"], "300.00")
                self.assertEqual(result["total"]["refund_orders"], 1)
                self.assertEqual(result["nonvideo"]["total_orders"], 2)
                self.assertEqual(result["nonvideo"]["paid_gmv"], "200.00")
                self.assertTrue(Path(result["output_path"]).exists())
            finally:
                parser.DEFAULT_INCOMING_DIR = original_incoming
                parser.DEFAULT_RESULT_DIR = original_result

    def test_stats_keep_filter_order_and_require_nonempty_project(self):
        records = [
            {"所属项目": "视频号项目", "实付金额": 100, "支付时间": "2026-10-22", "订单状态": "已支付"},
            {"所属项目": "非视频号项目A", "实付金额": 200, "支付时间": "2026-10-22", "订单状态": "已关闭"},
            {"所属项目": "非视频号项目B", "实付金额": 50, "支付时间": None, "订单状态": "已关闭"},
            {"所属项目": "", "实付金额": 80, "支付时间": "2026-10-22", "订单状态": "已关闭"},
        ]

        total = parser._stats(records)
        nonvideo = parser._stats(
            [record for record in records if parser._text(record["所属项目"]).startswith("非视频号")]
        )

        self.assertEqual(total["total_orders"], 3)
        self.assertEqual(total["paid_orders"], 2)
        self.assertEqual(total["paid_gmv"], 300)
        self.assertEqual(total["refund_orders"], 1)
        self.assertEqual(total["refund_gmv"], 200)
        self.assertEqual(nonvideo["total_orders"], 2)
        self.assertEqual(nonvideo["paid_orders"], 1)
        self.assertEqual(nonvideo["paid_gmv"], 200)
        self.assertEqual(nonvideo["refund_orders"], 1)
        self.assertEqual(nonvideo["refund_gmv"], 200)

    def test_export_flow_uses_new_record_and_bridge_password(self):
        class Response:
            def __init__(self, body, payload=b"zip"):
                self.status = 200
                self.ok = True
                self._body = body
                self._payload = payload

            def json(self):
                return self._body

            def body(self):
                return self._payload

        class Request:
            def __init__(self):
                self.list_calls = 0

            def fetch(self, url, **kwargs):
                if url.endswith("/list"):
                    self.list_calls += 1
                    item = {
                        "file_name": "orderList_20261022_new.zip",
                        "file_path": "https://download.example/new.zip",
                        "params": '{"created_at":"2026-10-21 00:00:00_2026-10-21 23:59:59"}',
                    }
                    items = [] if self.list_calls == 1 else [item]
                    return Response({"code": 0, "data": {"list": items}})
                if url.endswith("/create"):
                    payload = json.loads(kwargs["data"])
                    self.create_payload = payload
                    return Response({"code": 0, "data": {}})
                return Response({"code": 0}, payload=b"new zip")

        class Context:
            def __init__(self):
                self.request = Request()

        from collectors.services import douyin_mall_files as otp
        from collectors.services import tencent_ads_reports as tencent

        with tempfile.TemporaryDirectory(prefix="jhm-export-test-") as temp_dir:
            incoming = Path(temp_dir)
            original_capture = tencent.capture_yixi_api_headers
            original_register = otp.register_otp_wait
            original_wait = otp.wait_consume_otp
            original_save = parser._save_bridge_password
            original_sleep = parser.time.sleep
            try:
                tencent.capture_yixi_api_headers = lambda context, account_key: {
                    "authorization": "Bearer test",
                    "code": "test-code",
                }
                otp.register_otp_wait = lambda **kwargs: type("Task", (), {"request_id": "req"})()
                otp.wait_consume_otp = lambda *args, **kwargs: "mock-password"
                parser._save_bridge_password = lambda value: incoming / "password.txt"
                parser.time.sleep = lambda *_args: None
                result = parser._export_and_download_with_context(
                    Context(), date(2026, 10, 21), incoming
                )
                self.assertEqual(result.name, "orderList_20261022_new.zip")
                self.assertTrue(result.exists())
            finally:
                tencent.capture_yixi_api_headers = original_capture
                otp.register_otp_wait = original_register
                otp.wait_consume_otp = original_wait
                parser._save_bridge_password = original_save
                parser.time.sleep = original_sleep
