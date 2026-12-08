from __future__ import annotations

from django.test import SimpleTestCase

from collectors.services.oceanengine_reports import (
    OceanEngineError,
    _extract_account_names,
    _validate_north_accounts,
)


class OceanEngineAccountValidationTests(SimpleTestCase):
    def test_extracts_names_from_roi2_dimensions(self):
        payload = {
            "list": [
                {"dimensions": {"advertiser_name": "zy北国熊宝-1"}},
                {"Dimensions": {"advertiserName": {"ValueStr": "zy北国熊宝-2"}}},
            ]
        }
        self.assertEqual(
            _extract_account_names(payload),
            ["zy北国熊宝-1", "zy北国熊宝-2"],
        )

    def test_rejects_a_non_zy_north_account(self):
        with self.assertRaisesRegex(OceanEngineError, "非 zy 开头账户"):
            _validate_north_accounts(
                keyword="北国",
                account_names=["zy北国熊宝", "其他账户"],
                account_count=2,
            )

    def test_allows_zy_north_accounts(self):
        _validate_north_accounts(
            keyword="北国",
            account_names=["zy北国熊宝", "ZY北国熊宝-备用"],
            account_count=2,
        )
