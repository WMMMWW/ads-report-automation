from __future__ import annotations

from django.urls import include, path
from django.http import JsonResponse

from collectors.views import (
    douyin_mall_files_view,
    douyin_mall_parser_view,
    feishu_oauth_callback_view,
    feishu_oauth_start_view,
    oceanengine_dashboard_view,
    report_tags_config_view,
    tencent_ads_dashboard_view,
    xinquxian_raw_file_view,
)


def health(_request):
    return JsonResponse({"ok": True})


urlpatterns = [
    path("health/", health),
    path("api/", include("collectors.urls")),
    path("reports/tencent-ads/", tencent_ads_dashboard_view),
    path("reports/xinquxian/raw-file/", xinquxian_raw_file_view, name="xinquxian_raw_file"),
    path("reports/oceanengine/", oceanengine_dashboard_view),
    path("reports/douyin-mall-files/", douyin_mall_files_view),
    path("reports/douyin-mall-parser/", douyin_mall_parser_view),
    path("config/report-tags/", report_tags_config_view),
    path("feishu/oauth/start/", feishu_oauth_start_view),
    path("feishu/oauth/callback/", feishu_oauth_callback_view),
]
