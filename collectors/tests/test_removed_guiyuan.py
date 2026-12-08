from django.test import TestCase

from collectors.models import ReportTag
from collectors.services.feishu_sheets import FEISHU_DOCS
from collectors.services.tencent_ads_reports import DEFAULT_TAGS


class RemovedGuiyuanTests(TestCase):
    def test_guiyuan_is_not_a_default_tencent_tag_or_feishu_document(self):
        self.assertNotIn("桂圆", DEFAULT_TAGS)
        self.assertNotIn("桂圆", FEISHU_DOCS)

    def test_legacy_guiyuan_report_tags_are_removed(self):
        self.assertFalse(
            ReportTag.objects.filter(name__in=("桂圆", "桂圆-聚好麦-169")).exists()
        )
