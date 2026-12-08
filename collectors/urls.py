from __future__ import annotations

from django.urls import path

from . import views


urlpatterns = [
    path("sites/", views.sites_view),
    path("report-tags/", views.report_tags_api_view),
    path("report-tags/<int:tag_id>/", views.report_tag_detail_api_view),
    path("login-states/", views.login_states_view),
    path("login-states/collect/", views.collect_login_states_view),
    path("tencent-ads/report/", views.tencent_ads_report_view),
    path("tencent-ads/feishu-sync/", views.tencent_ads_feishu_sync_view),
    path("oceanengine/report/", views.oceanengine_report_view),
    path("sites/<str:site_key>/request/", views.site_request_view),
    path(
        "sites/<str:site_key>/actions/<str:action_key>/",
        views.site_action_view,
    ),
]
