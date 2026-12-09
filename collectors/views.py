from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from threading import Lock
from urllib.parse import urlencode

from django.db import IntegrityError
from django.http import (
    FileResponse,
    Http404,
    HttpRequest,
    HttpResponseBadRequest,
    JsonResponse,
)
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import get_object_or_404, redirect
from django.shortcuts import render
from django.core.serializers.json import DjangoJSONEncoder
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from .models import ReportTag
from .services.collector import (
    collect_login_states,
    invoke_site_action,
    request_with_site_session,
)
from .services.douyin_mall_files import (
    DEFAULT_STORES as DOUYIN_MALL_STORES,
    fill_download_otp_and_confirm,
    open_order_export,
    open_order_list,
    otp_bridge_public_url,
    otp_bridge_url,
    register_otp_wait,
)
from .services.douyin_order_parser import (
    DouyinOrderParserError,
    PARSER_STORES,
    PRODUCT_CONFIG_PATH,
    compare_and_sync_douyin_orders,
    config_from_post,
    load_product_config,
    save_product_config,
)
from .services.feishu_sheets import (
    FeishuError,
    auth_url as feishu_auth_url,
    exchange_user_access_token,
)
from .services.feishu_tencent_sync import (
    FEISHU_DAILY_SYNC_TAGS,
    sync_rongfa_finance_to_feishu,
    sync_rongfa_report_to_feishu,
    sync_tencent_report_to_feishu,
)
from .services.feishu_cid_sync import sync_cid_report_to_feishu
from .services.feishu_tencent_images import send_tencent_feishu_images_to_bot
from .services.feishu_xinquxian_sync import (
    compare_xinquxian_costs,
    sync_xinquxian_juhuomai_orders,
)
from .services.feishu_oceanengine_sync import sync_oceanengine_report_to_feishu
from .services.feishu_workbook_export import export_rongfa_to_desktop
from .services.jzt_orders import (
    apply_rongfa_finance_metrics,
    apply_rongfa_jzt_metrics,
    export_jzt_order_file,
    login_jzt_account,
    query_rongfa_jzt_order_metrics,
)
from .services.juhuomai_xinquxian import (
    export_and_parse_xinquxian_orders,
    raw_extracted_file_path,
)
from .services.xinquxian_jds import (
    compare_xinquxian_jds,
)
from .services.login_state import read_login_state_files
from .services.oceanengine_reports import (
    OceanEngineError,
    build_oceanengine_daily_report,
    oceanengine_labels_text,
    parse_oceanengine_labels,
    save_oceanengine_qiqi_curl,
)
from .services.tencent_ads_reports import (
    TencentAdsError,
    build_daily_report,
    build_daily_report_by_accounts,
    parse_tags,
)
from .services.tag_config import (
    CID_PRODUCT_TAGS,
    METRIC_FIELD_MAP,
    configured_report_tags,
    configured_report_tag_options,
    default_metric_options_for,
)
from .site_registry import get_site_registry


# 聚好麦账号共用同一个浏览器会话，两个账号流程必须串行执行。
_YIXIKEJI_FLOW_LOCK = Lock()


def _json_body(request: HttpRequest) -> dict:
    if not request.body:
        return {}

    try:
        body = json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式错误：{exc}") from exc

    if not isinstance(body, dict):
        raise ValueError("请求体必须是 JSON 对象。")

    return body


def sites_view(_request: HttpRequest) -> JsonResponse:
    registry = get_site_registry()
    return JsonResponse(
        {
            "sites": [
                config.public_dict()
                for config in registry.values()
            ]
        },
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


def login_states_view(_request: HttpRequest) -> JsonResponse:
    return JsonResponse(
        {"states": read_login_state_files()},
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


def _tag_dict(tag: ReportTag) -> dict:
    return {
        "id": tag.id,
        "name": tag.name,
        "enabled": tag.enabled,
        "metrics": {
            key: bool(getattr(tag, field))
            for key, field in METRIC_FIELD_MAP.items()
        },
        "note": tag.note,
        "created_at": tag.created_at.isoformat() if tag.created_at else None,
        "updated_at": tag.updated_at.isoformat() if tag.updated_at else None,
    }


def _collect_login_message(site_key: str) -> str:
    results = collect_login_states(site_keys=[site_key], keep_open=False)
    if not results:
        return "未返回登录态采集结果。"

    state = results[0]
    site_name = state.get("site_name") or site_key
    logged_in = "成功" if state.get("logged_in") else "未确认"
    return f"{site_name} 登录态采集{logged_in}。"


def _is_feishu_auth_error(exc: Exception) -> bool:
    if not isinstance(exc, FeishuError):
        return False
    text = str(exc).lower()
    return any(
        marker in text
        for marker in (
            "user_access_token",
            "重新授权",
            "access token",
            "99991661",
            "99991663",
            "99991668",
            "99991679",
            "unauthorized",
            "permission",
            "用户授权",
        )
    )


def _feishu_resume_url(request: HttpRequest, action: str = "sync") -> str:
    if action == "sync_skip_rongfa":
        return request.build_absolute_uri(
            "/reports/tencent-ads/?resume_feishu_sync_skip_rongfa=1"
        )
    if action == "rongfa_sync":
        return request.build_absolute_uri("/reports/tencent-ads/?resume_feishu_rongfa_sync=1")
    if action == "rongfa_finance_sync":
        return request.build_absolute_uri("/reports/tencent-ads/?resume_feishu_rongfa_finance_sync=1")
    if action == "export_xlsx":
        return request.build_absolute_uri("/reports/tencent-ads/?resume_feishu_export=1")
    if action == "send_bot":
        return request.build_absolute_uri("/reports/tencent-ads/?resume_feishu_bot=1")
    if action == "ocean_sync":
        return request.build_absolute_uri("/reports/oceanengine/?resume_feishu_ocean_sync=1")
    return request.build_absolute_uri("/reports/tencent-ads/?resume_feishu_sync=1")


def _redirect_to_feishu_auth(request: HttpRequest, action: str = "sync"):
    return redirect(feishu_auth_url(state=_feishu_resume_url(request, action)))


def _run_tencent_feishu_sync(*, skip_rongfa_jds: bool = False) -> tuple[dict, dict]:
    with _YIXIKEJI_FLOW_LOCK:
        return _run_tencent_feishu_sync_unlocked(skip_rongfa_jds=skip_rongfa_jds)


def _run_tencent_feishu_sync_unlocked(
    *, skip_rongfa_jds: bool = False
) -> tuple[dict, dict]:
    """同步普通腾讯日报和 CID 拼多多全店订单数据。"""
    result = _build_split_tencent_report(
        FEISHU_DAILY_SYNC_TAGS,
        include_yesterday=True,
        skip_juhuomai_tags={"荣发"},
    )
    finance_result = None
    if not skip_rongfa_jds:
        days = [timezone.localdate() - timedelta(days=1), timezone.localdate()]
        apply_rongfa_jzt_metrics(result, days, include_orders=False)
        finance_result = apply_rongfa_finance_metrics(result, days)
    regular_sync = sync_tencent_report_to_feishu(
        result,
        run_date=timezone.localdate(),
        skip_reports={"荣发"} if skip_rongfa_jds else None,
    )
    cid_sync = sync_cid_report_to_feishu(result, run_date=timezone.localdate())
    return result, {"regular": regular_sync, "cid": cid_sync, "rongfa_finance": finance_result}


def _run_rongfa_query_and_sync() -> tuple[dict, dict, dict]:
    """Query and write Rongfa only, using its dedicated JDS order account."""
    with _YIXIKEJI_FLOW_LOCK:
        run_date = timezone.localdate()
        result = _build_split_tencent_report(
            ["荣发"],
            include_yesterday=True,
            skip_juhuomai_tags={"荣发"},
        )
        jzt_result = apply_rongfa_jzt_metrics(
            result,
            [run_date - timedelta(days=1), run_date],
            include_orders=True,
        )
        jzt_result["finance"] = apply_rongfa_finance_metrics(
            result,
            [run_date - timedelta(days=1), run_date],
        )
        sync_result = sync_rongfa_report_to_feishu(result, run_date=run_date)
    return result, sync_result, jzt_result


def _run_rongfa_jzt_orders_query() -> dict:
    with _YIXIKEJI_FLOW_LOCK:
        run_date = timezone.localdate()
        return query_rongfa_jzt_order_metrics(
            [run_date - timedelta(days=1), run_date]
        )


def _run_rongfa_finance_query_and_sync() -> tuple[dict, dict]:
    """Query yesterday/today finance ledgers and update only N/P in Feishu."""
    with _YIXIKEJI_FLOW_LOCK:
        run_date = timezone.localdate()
        days = [run_date - timedelta(days=1), run_date]
        report = {
            "daily_results": [
                {"date": day.isoformat(), "reports": []}
                for day in days
            ]
        }
        finance_result = apply_rongfa_finance_metrics(report, days)
        sync_result = sync_rongfa_finance_to_feishu(finance_result, run_date=run_date)
        sync_result["rongfa_finance"] = finance_result
    return finance_result, sync_result


def _apply_rongfa_jzt_when_selected(
    report: dict,
    tags: list[str],
    *,
    skip_rongfa: bool = False,
) -> dict:
    if "荣发" in tags and not skip_rongfa:
        return apply_rongfa_jzt_metrics(
            report,
            [timezone.localdate() - timedelta(days=1), timezone.localdate()],
            include_orders=False,
        )
    return {"skipped": True, "reason": "本次未查询荣发京准通数据。"}


def _run_xinquxian_juhuomai_sync() -> dict:
    with _YIXIKEJI_FLOW_LOCK:
        return _run_xinquxian_juhuomai_sync_unlocked()


def _run_xinquxian_juhuomai_sync_unlocked(report: dict | None = None) -> dict:
    """Sync New Curve Juhomai orders for yesterday and today.

    The browser session is reused for both exports.  Each date is parsed and
    written independently so a delayed or failed export does not discard the
    other date's completed result.
    """
    report = report or _build_split_tencent_report(
        ["新曲线", "-通"],
        include_yesterday=True,
    )
    as_of = timezone.localdate()
    comparisons: list[dict] = []
    daily_results: list[dict] = []
    errors: list[dict] = []
    source_rows = 0
    unique_rows = 0
    output_paths: list[str] = []
    raw_extracted_files: list[str] = []

    for target_day in (as_of - timedelta(days=1), as_of):
        try:
            juhuomai_result = export_and_parse_xinquxian_orders(target_day)
            synced = sync_xinquxian_juhuomai_orders(
                report,
                juhuomai_result,
                write_orders=True,
            )
            comparisons.extend(synced.get("comparisons", []))
            source_rows += int(synced.get("source_rows", 0) or 0)
            unique_rows += int(synced.get("unique_rows", 0) or 0)
            if synced.get("output_path"):
                output_paths.append(str(synced["output_path"]))
            raw_files = [str(item) for item in juhuomai_result.get("raw_extracted_files", [])]
            raw_extracted_files.extend(raw_files)
            daily_results.append({
                "date": target_day.isoformat(),
                "ok": True,
                "archive": juhuomai_result.get("exported_archive", ""),
                "comparisons": synced.get("comparisons", []),
                "raw_extracted_files": raw_files,
            })
        except Exception as exc:
            errors.append({"date": target_day.isoformat(), "error": str(exc)})
            daily_results.append({
                "date": target_day.isoformat(),
                "ok": False,
                "error": str(exc),
                "comparisons": [],
            })

    result = {
        "mode": "write_orders_batch",
        "write_scope": "聚好麦写入昨天和今天的 F/G/K/O/P；不修改公式列",
        "target_days": [
            (as_of - timedelta(days=1)).isoformat(),
            as_of.isoformat(),
        ],
        "source_rows": source_rows,
        "unique_rows": unique_rows,
        "output_path": "\n".join(output_paths),
        "raw_extracted_files": raw_extracted_files,
        "comparisons": comparisons,
        "daily_results": daily_results,
    }
    if errors:
        result["error"] = "；".join(f"{item['date']}：{item['error']}" for item in errors)
    return result


def _add_xinquxian_raw_file_links(result: dict | None) -> dict | None:
    if not result:
        return result
    links = []
    for relative_path in result.get("raw_extracted_files", []):
        relative_path = str(relative_path)
        links.append({
            "date": Path(relative_path).parts[0] if Path(relative_path).parts else "",
            "name": Path(relative_path).name,
            "url": "/reports/xinquxian/raw-file/?" + urlencode({"path": relative_path}),
        })
    result["raw_file_links"] = links
    return result


def xinquxian_raw_file_view(request: HttpRequest):
    if request.method != "GET":
        raise Http404
    relative_path = request.GET.get("path", "")
    try:
        target = raw_extracted_file_path(relative_path)
    except (FileNotFoundError, ValueError):
        raise Http404("原始解压文件不存在。")
    return FileResponse(
        target.open("rb"),
        as_attachment=True,
        filename=target.name,
    )


def _run_xinquxian_all_sync() -> dict:
    """Run the complete New Curve flow in one serialized operation."""
    with _YIXIKEJI_FLOW_LOCK:
        report = build_daily_report_by_accounts(
            [("xinquxian", ["新曲线", "-通"])],
            include_yesterday=True,
        )
        # 普通新曲线两个分段的账户消耗来自腾讯接口；聚好麦只负责
        # 覆盖订单、支付 GMV 和取消数据，不能漏写普通分段的 D 列。
        cost_result = compare_xinquxian_costs(report, write_cost=True)
        jds_result = _run_xinquxian_jds(write=True)
        juhuomai_result = _run_xinquxian_juhuomai_sync_unlocked(report)
    return {
        "report": report,
        "costs": cost_result,
        "jds": jds_result,
        "juhuomai": juhuomai_result,
    }


XINQUXIAN_ACCOUNT_TAGS = {"新曲线", "-通"}


def _build_split_tencent_report(
    tags: list[str],
    *,
    include_yesterday: bool = True,
    skip_juhuomai_tags: set[str] | None = None,
) -> dict:
    """Route the two Juhomai accounts independently, then merge dated rows."""
    account_groups: list[tuple[str, list[str]]] = []
    regular_tags = [tag for tag in tags if tag not in XINQUXIAN_ACCOUNT_TAGS]
    xinquxian_tags = [tag for tag in tags if tag in XINQUXIAN_ACCOUNT_TAGS]
    if regular_tags:
        account_groups.append(("rongfa", regular_tags))
    if xinquxian_tags:
        account_groups.append(("xinquxian", xinquxian_tags))
    if not account_groups:
        account_groups.append(("rongfa", tags))
    return build_daily_report_by_accounts(
        account_groups,
        include_yesterday=include_yesterday,
        skip_juhuomai_tags=skip_juhuomai_tags,
    )


def _normal_tencent_tags(tags: list[str]) -> list[str]:
    """Keep the ordinary query isolated from New Curve and include CID products."""
    result = [tag for tag in tags if tag not in XINQUXIAN_ACCOUNT_TAGS]
    for tag in CID_PRODUCT_TAGS:
        if tag not in result:
            result.append(tag)
    return result


def _run_tencent_feishu_bot_send() -> list[dict]:
    return [
        result.__dict__
        for result in send_tencent_feishu_images_to_bot(run_date=timezone.localdate())
    ]


def _run_oceanengine_feishu_sync(labels_text: str) -> tuple[dict, dict]:
    result = build_oceanengine_daily_report(parse_oceanengine_labels(labels_text), include_yesterday=True)
    sync_result = sync_oceanengine_report_to_feishu(result, run_date=timezone.localdate())
    return result, sync_result


def _run_xinquxian_jds(*, write: bool = False) -> dict:
    today = timezone.localdate()
    export = export_jzt_order_file("xinquxian", today - timedelta(days=1), today)
    result = compare_xinquxian_jds(
        export["path"],
        yesterday=today - timedelta(days=1),
        today=today,
        write=write,
        require_tencent_platform=False,
    )
    result["task_pk"] = export["task_pk"]
    result["account"] = export["account"]
    result["source_file"] = export["path"]
    return result


DOUYIN_MALL_ALL_STORE = "全部"


def _douyin_mall_select_options() -> list[str]:
    return [DOUYIN_MALL_ALL_STORE, *DOUYIN_MALL_STORES]


def _douyin_mall_target_stores(selected_store: str) -> list[str]:
    if selected_store == DOUYIN_MALL_ALL_STORE:
        return list(DOUYIN_MALL_STORES)
    return [selected_store]


@csrf_exempt
def report_tags_api_view(request: HttpRequest):
    if request.method == "GET":
        tags = ReportTag.objects.order_by("id")
        return JsonResponse(
            {"ok": True, "tags": [_tag_dict(tag) for tag in tags]},
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )

    if request.method != "POST":
        return HttpResponseBadRequest("请使用 GET 或 POST。")

    try:
        body = _json_body(request)
        metrics = body.get("metrics") or default_metric_options_for(str(body["name"]).strip())
        tag = ReportTag.objects.create(
            name=str(body["name"]).strip(),
            enabled=bool(body.get("enabled", True)),
            note=str(body.get("note", "")).strip(),
            **{
                field: bool(metrics.get(key, False))
                for key, field in METRIC_FIELD_MAP.items()
            },
        )
    except KeyError:
        return JsonResponse({"ok": False, "error": "缺少 name。"}, status=400)
    except (ValueError, IntegrityError) as exc:
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            json_dumps_params={"ensure_ascii": False},
        )

    return JsonResponse(
        {"ok": True, "tag": _tag_dict(tag)},
        status=201,
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


@csrf_exempt
def report_tag_detail_api_view(request: HttpRequest, tag_id: int):
    tag = get_object_or_404(ReportTag, id=tag_id)

    if request.method == "GET":
        return JsonResponse(
            {"ok": True, "tag": _tag_dict(tag)},
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )

    if request.method == "DELETE":
        tag.delete()
        return JsonResponse({"ok": True})

    if request.method not in {"POST", "PUT", "PATCH"}:
        return HttpResponseBadRequest("请使用 GET、POST、PUT、PATCH 或 DELETE。")

    try:
        body = _json_body(request)
        if "name" in body:
            tag.name = str(body["name"]).strip()
        if "enabled" in body:
            tag.enabled = bool(body["enabled"])
        if "note" in body:
            tag.note = str(body["note"]).strip()
        if "metrics" in body:
            metrics = body["metrics"] or {}
            for key, field in METRIC_FIELD_MAP.items():
                if key in metrics:
                    setattr(tag, field, bool(metrics[key]))
        tag.save()
    except (ValueError, IntegrityError) as exc:
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            json_dumps_params={"ensure_ascii": False},
        )

    return JsonResponse(
        {"ok": True, "tag": _tag_dict(tag)},
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


@csrf_exempt
def tencent_ads_report_view(request: HttpRequest):
    if request.method != "POST":
        return HttpResponseBadRequest("请使用 POST。")

    try:
        body = _json_body(request)
        tags = parse_tags(body.get("tags")) if body.get("tags") else configured_report_tags()
        result = _build_split_tencent_report(
            tags,
            include_yesterday=not bool(body.get("today_only", False)),
        )
        _apply_rongfa_jzt_when_selected(result, tags)
    except Exception as exc:
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            encoder=DjangoJSONEncoder,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )

    return JsonResponse(
        {"ok": True, "result": result},
        encoder=DjangoJSONEncoder,
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


@csrf_exempt
def tencent_ads_feishu_sync_view(request: HttpRequest):
    if request.method != "POST":
        return HttpResponseBadRequest("请使用 POST。")

    try:
        report, sync_result = _run_tencent_feishu_sync()
    except Exception as exc:
        if _is_feishu_auth_error(exc):
            return JsonResponse(
                {
                    "ok": False,
                    "needs_feishu_auth": True,
                    "auth_url": feishu_auth_url(state=_feishu_resume_url(request)),
                    "error": "飞书授权已过期，请重新登录。",
                },
                status=401,
                encoder=DjangoJSONEncoder,
                json_dumps_params={"ensure_ascii": False, "indent": 2},
            )
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            encoder=DjangoJSONEncoder,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )

    return JsonResponse(
        {"ok": True, "sync": sync_result},
        encoder=DjangoJSONEncoder,
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


@csrf_exempt
def oceanengine_report_view(request: HttpRequest):
    if request.method != "POST":
        return HttpResponseBadRequest("请使用 POST。")

    try:
        body = _json_body(request)
        labels = parse_oceanengine_labels(body.get("labels_text"))
        result = build_oceanengine_daily_report(
            labels,
            include_yesterday=not bool(body.get("today_only", False)),
        )
    except Exception as exc:
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            encoder=DjangoJSONEncoder,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )

    return JsonResponse(
        {"ok": True, "result": result},
        encoder=DjangoJSONEncoder,
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


@csrf_exempt
@never_cache
def tencent_ads_dashboard_view(request: HttpRequest):
    tags_text = request.POST.get("tags", "\n".join(configured_report_tags()))
    action = request.POST.get("action", "query")
    context = {
        "tags_text": tags_text,
        "daily_results": None,
        "api_state": None,
        "error": None,
        "login_message": None,
        "sync_message": None,
        "sync_result": None,
        "export_message": None,
        "export_results": None,
        "bot_message": None,
        "bot_results": None,
        "xinquxian_message": None,
        "xinquxian_report": None,
        "xinquxian_result": None,
        "xinquxian_jds_message": None,
        "xinquxian_jds_result": None,
        "query_note": None,
        "skip_rongfa_jds": False,
        "rongfa_jzt_result": None,
        "rongfa_jzt_order_result": None,
        "rongfa_jzt_order_message": None,
    }
    if request.method == "GET" and request.GET.get("resume_feishu_sync") == "1":
        try:
            result, sync_result = _run_tencent_feishu_sync()
            context["daily_results"] = result["daily_results"]
            context["api_state"] = result["api_state"]
            context["sync_result"] = sync_result
            context["xinquxian_result"] = sync_result.get("xinquxian")
            context["sync_message"] = "飞书授权已更新，已继续同步腾讯广告账号日报。"
        except Exception as exc:
            if _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request)
            context["error"] = str(exc)
    elif request.method == "GET" and request.GET.get("resume_feishu_sync_skip_rongfa") == "1":
        context["skip_rongfa_jds"] = True
        try:
            result, sync_result = _run_tencent_feishu_sync(skip_rongfa_jds=True)
            context["daily_results"] = result["daily_results"]
            context["api_state"] = result["api_state"]
            context["sync_result"] = sync_result
            context["xinquxian_result"] = sync_result.get("xinquxian")
            context["sync_message"] = "飞书授权已更新，已继续同步腾讯日报；本次跳过荣发日报、JDS 和财务数据。"
        except Exception as exc:
            if _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "sync_skip_rongfa")
            context["error"] = str(exc)
    elif request.method == "GET" and request.GET.get("resume_feishu_rongfa_sync") == "1":
        try:
            result, sync_result, jzt_result = _run_rongfa_query_and_sync()
            context["daily_results"] = result["daily_results"]
            context["api_state"] = result["api_state"]
            context["sync_result"] = sync_result
            context["rongfa_jzt_result"] = jzt_result
            context["sync_message"] = "飞书授权已更新，荣发今天和昨天的数据已重新查询并仅同步到荣发飞书表。"
        except Exception as exc:
            if _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "rongfa_sync")
            context["error"] = str(exc)
    elif request.method == "GET" and request.GET.get("resume_feishu_rongfa_finance_sync") == "1":
        try:
            _finance_result, sync_result = _run_rongfa_finance_query_and_sync()
            context["sync_result"] = sync_result
            context["sync_message"] = "飞书授权已更新，荣发昨天和今天的充值与赠款赔付已同步（仅更新 N、P 列）。"
        except Exception as exc:
            if _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "rongfa_finance_sync")
            context["error"] = str(exc)
    elif request.method == "GET" and request.GET.get("resume_feishu_export") == "1":
        try:
            context["export_results"] = export_rongfa_to_desktop()
            context["export_message"] = "飞书授权已更新，已继续导出荣发 XLSX 到桌面。"
        except Exception as exc:
            if _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "export_xlsx")
            context["error"] = str(exc)
    elif request.method == "GET" and request.GET.get("resume_feishu_bot") == "1":
        try:
            context["bot_results"] = _run_tencent_feishu_bot_send()
            context["bot_message"] = "飞书授权已更新，已继续发送腾讯日报图片到机器人。"
        except Exception as exc:
            if _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "send_bot")
            context["error"] = str(exc)
    elif request.method == "POST":
        try:
            if action == "relogin_tencent_ads":
                context["login_message"] = _collect_login_message("tencent_ads")
            elif action == "relogin_yixikeji_xinquxian":
                context["login_message"] = _collect_login_message("yixikeji_xinquxian")
            elif action == "relogin_jzt_xinquxian":
                login = login_jzt_account("xinquxian")
                context["login_message"] = (
                    f"京准通（新曲线 JDS）登录态{login['status']}，已保存独立会话。"
                )
            elif action == "relogin_jzt_rongfa":
                login = login_jzt_account("rongfa")
                context["login_message"] = (
                    f"京准通（荣发_养血3JDS）登录态{login['status']}，已保存独立会话。"
                )
            elif action == "relogin_jzt_rongfa_finance":
                login = login_jzt_account("rongfa_finance")
                context["login_message"] = (
                    f"京准通（荣发_养血1）登录态{login['status']}，已保存独立会话。"
                )
            elif action == "sync_feishu":
                result, sync_result = _run_tencent_feishu_sync()
                context["daily_results"] = result["daily_results"]
                context["api_state"] = result["api_state"]
                context["sync_result"] = sync_result
                context["xinquxian_result"] = sync_result.get("xinquxian")
                context["sync_message"] = "已将腾讯广告账号日报同步到飞书文档。"
            elif action == "sync_feishu_skip_rongfa":
                context["skip_rongfa_jds"] = True
                result, sync_result = _run_tencent_feishu_sync(skip_rongfa_jds=True)
                context["daily_results"] = result["daily_results"]
                context["api_state"] = result["api_state"]
                context["sync_result"] = sync_result
                context["xinquxian_result"] = sync_result.get("xinquxian")
                context["sync_message"] = "腾讯日报已同步到飞书；本次跳过荣发日报、JDS 和财务数据。"
            elif action == "query_sync_rongfa":
                result, sync_result, jzt_result = _run_rongfa_query_and_sync()
                context["daily_results"] = result["daily_results"]
                context["api_state"] = result["api_state"]
                context["sync_result"] = sync_result
                context["rongfa_jzt_result"] = jzt_result
                context["sync_message"] = "荣发今天和昨天的数据已查询并同步到荣发飞书表；订单和退款指标来自京准通导出解析。"
            elif action == "query_rongfa_jzt_orders":
                context["rongfa_jzt_order_result"] = _run_rongfa_jzt_orders_query()
                context["rongfa_jzt_order_message"] = "已自动导出并解析荣发京准通订单文件；本次仅查询，未写入飞书。"
            elif action == "query_sync_rongfa_finance":
                _finance_result, sync_result = _run_rongfa_finance_query_and_sync()
                context["sync_result"] = sync_result
                context["sync_message"] = "荣发昨天和今天的充值与赠款赔付已查询并同步（仅更新 N、P 列）。"
            elif action == "export_feishu_xlsx":
                context["export_results"] = export_rongfa_to_desktop()
                context["export_message"] = "已导出荣发 XLSX 到桌面。"
            elif action == "send_feishu_bot":
                context["bot_results"] = _run_tencent_feishu_bot_send()
                context["bot_message"] = "已将腾讯日报图片发送到飞书机器人。"
            elif action == "query_xinquxian":
                combined = _run_xinquxian_all_sync()
                context["xinquxian_report"] = combined["report"]["daily_results"]
                context["xinquxian_jds_result"] = combined["jds"]
                cost_result = combined["costs"]
                juhuomai_result = combined["juhuomai"]
                _add_xinquxian_raw_file_links(juhuomai_result)
                context["xinquxian_result"] = {
                    "comparisons": cost_result.get("comparisons", []),
                    "juhuomai": juhuomai_result,
                }
                if juhuomai_result.get("error"):
                    context["error"] = (
                        "新曲线聚好麦未完成写入，订单和 GVM 未视为有效："
                        f"{juhuomai_result['error']}"
                    )
                    context["xinquxian_message"] = (
                        "腾讯花费/JDS流程已完成，但聚好麦部分失败；请先处理下方错误后再确认飞书。"
                    )
                else:
                    context["xinquxian_message"] = (
                        "新曲线数据已完成：账户消耗以腾讯接口为准，JDS 订单由京准通自动导出解析，"
                        "聚好麦订单、支付 GVM、取消订单和取消金额已分别处理；"
                        "已写入昨天和今天的飞书对应行。"
                    )
            elif action == "query_tencent_skip_rongfa":
                context["skip_rongfa_jds"] = True
                result = _build_split_tencent_report(
                    _normal_tencent_tags(parse_tags(tags_text)),
                    include_yesterday=True,
                    skip_juhuomai_tags={"荣发"},
                )
                _apply_rongfa_jzt_when_selected(result, _normal_tencent_tags(parse_tags(tags_text)), skip_rongfa=True)
                context["daily_results"] = result["daily_results"]
                context["api_state"] = result["api_state"]
                context["query_note"] = "已查询腾讯数据；本次跳过荣发京准通订单补充，退货 GMV 按 0 处理；同步按钮也会跳过荣发表。"
            elif action == "sync_xinquxian_juhuomai":
                juhuomai_result = _run_xinquxian_juhuomai_sync()
                _add_xinquxian_raw_file_links(juhuomai_result)
                context["xinquxian_result"] = {"juhuomai": juhuomai_result}
                if juhuomai_result.get("error"):
                    context["error"] = (
                        "新曲线聚好麦未完成写入，订单和 GVM 未视为有效："
                        f"{juhuomai_result['error']}"
                    )
                    context["xinquxian_message"] = "聚好麦处理失败，请先处理下方错误后再确认飞书。"
                else:
                    context["xinquxian_message"] = (
                        "已使用当前聚好麦登录态处理昨天和今天；订单、支付 GVM、取消订单和取消金额以聚好麦为主，"
                        "并已写入飞书。"
                    )
            elif action == "query_xinquxian_jds":
                context["xinquxian_jds_result"] = _run_xinquxian_jds(write=False)
                context["xinquxian_jds_message"] = "已自动导出京准通订单文件；昨日消耗来自腾讯代理商财务（管佳康），今日消耗按账户名动态核验后来自腾讯 JDS 多账户汇总，并核对昨天和今天的新曲线 JDS 数据；当前只读。"
            elif action == "sync_xinquxian_jds":
                context["xinquxian_jds_result"] = _run_xinquxian_jds(write=True)
                context["xinquxian_jds_message"] = "已将新曲线 JDS 昨日代理商消耗、今日腾讯多账户消耗，以及今天和昨天的总订单、支付订单、支付GMV、取消订单和取消金额写入飞书；今天行已恢复显示。"
            elif action in {"query", "query_tencent"}:
                result = _build_split_tencent_report(
                    _normal_tencent_tags(parse_tags(tags_text)),
                    include_yesterday=True,
                )
                _apply_rongfa_jzt_when_selected(
                    result,
                    _normal_tencent_tags(parse_tags(tags_text)),
                )
                context["daily_results"] = result["daily_results"]
                context["api_state"] = result["api_state"]
            else:
                result = _build_split_tencent_report(parse_tags(tags_text))
                _apply_rongfa_jzt_when_selected(result, parse_tags(tags_text))
                context["daily_results"] = result["daily_results"]
                context["api_state"] = result["api_state"]
        except Exception as exc:
            if action in {"sync_feishu", "sync_feishu_skip_rongfa"} and _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(
                    request,
                    "sync_skip_rongfa" if action == "sync_feishu_skip_rongfa" else "sync",
                )
            if action == "export_feishu_xlsx" and _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "export_xlsx")
            if action == "send_feishu_bot" and _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "send_bot")
            if action == "sync_xinquxian_jds" and _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request)
            if action == "query_sync_rongfa" and _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "rongfa_sync")
            if action == "query_sync_rongfa_finance" and _is_feishu_auth_error(exc):
                return _redirect_to_feishu_auth(request, "rongfa_finance_sync")
            context["error"] = str(exc)
    return render(request, "collectors/tencent_ads_dashboard.html", context)


@csrf_exempt
def oceanengine_dashboard_view(request: HttpRequest):
    labels_text = request.POST.get("labels", oceanengine_labels_text())
    action = request.POST.get("action", "query")
    context = {
        "labels_text": labels_text,
        "qiqi_curl_text": "",
        "daily_results": None,
        "error": None,
        "login_message": None,
        "sync_message": None,
        "sync_result": None,
    }
    try:
        if request.method == "GET" and request.GET.get("resume_feishu_ocean_sync") == "1":
            result, sync_result = _run_oceanengine_feishu_sync(labels_text)
            context["daily_results"] = result["daily_results"]
            context["sync_result"] = sync_result
            context["sync_message"] = "飞书授权已更新，已继续同步巨量引擎日报。"
        elif request.method == "POST" and action == "relogin_tencent_ads":
            context["login_message"] = _collect_login_message("tencent_ads")
        elif request.method == "POST" and action == "relogin_yixikeji":
            context["login_message"] = _collect_login_message("yixikeji")
        elif request.method == "POST" and action == "relogin_oceanengine":
            context["login_message"] = _collect_login_message("oceanengine")
        elif request.method == "POST" and action == "relogin_oceanengine_qiqi":
            context["login_message"] = _collect_login_message("oceanengine_qiqi")
        elif request.method == "POST" and action == "save_oceanengine_qiqi_curl":
            saved = save_oceanengine_qiqi_curl(request.POST.get("qiqi_curl", ""))
            context["login_message"] = (
                f"已保存巨量引擎-肠胃宁 curl 登录态：{saved['path']}。"
                f"识别字段数 {saved['field_count']}。"
            )
        elif request.method == "POST" and action == "sync_feishu":
            result, sync_result = _run_oceanengine_feishu_sync(labels_text)
            context["daily_results"] = result["daily_results"]
            context["sync_result"] = sync_result
            context["sync_message"] = "已将巨量引擎日报同步到飞书文档。"
        else:
            result = build_oceanengine_daily_report(parse_oceanengine_labels(labels_text))
            context["daily_results"] = result["daily_results"]
    except Exception as exc:
        if action == "sync_feishu" and _is_feishu_auth_error(exc):
            return _redirect_to_feishu_auth(request, "ocean_sync")
        if request.method == "GET" and request.GET.get("resume_feishu_ocean_sync") == "1" and _is_feishu_auth_error(exc):
            return _redirect_to_feishu_auth(request, "ocean_sync")
        context["error"] = str(exc)
    return render(request, "collectors/oceanengine_dashboard.html", context)


@csrf_exempt
def douyin_mall_files_view(request: HttpRequest):
    selected_store = request.POST.get("store") or DOUYIN_MALL_ALL_STORE
    request_id = request.POST.get("request_id", "")
    context = {
        "stores": _douyin_mall_select_options(),
        "selected_store": selected_store,
        "otp_bridge_url": otp_bridge_url(),
        "otp_bridge_public_url": otp_bridge_public_url(),
        "request_id": request_id,
        "message": "",
        "error": "",
        "action_result": None,
        "unzip_password": "",
        "unzip_password_masked": "",
        "unzip_passwords": [],
    }
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "open_order_list":
                stores = _douyin_mall_target_stores(selected_store)
                results = [open_order_list(store) for store in stores]
                context["action_result"] = results if len(results) > 1 else results[0]
                context["message"] = (
                    f"已打开订单列表：{selected_store}"
                    if len(results) == 1
                    else f"已依次打开 {len(results)} 个店铺的订单列表。"
                )
            elif action == "open_order_export":
                stores = _douyin_mall_target_stores(selected_store)
                results = [open_order_export(store) for store in stores]
                context["action_result"] = results if len(results) > 1 else results[0]
                context["message"] = (
                    f"已按昨天下单时间查询并发起导出：{selected_store}"
                    if len(results) == 1
                    else f"已按昨天下单时间依次发起 {len(results)} 个店铺导出。"
                )
            elif action == "register_otp":
                if selected_store == DOUYIN_MALL_ALL_STORE:
                    raise ValueError("验证码等待需要对应具体店铺，请先选择单个店铺。")
                task = register_otp_wait()
                context["request_id"] = task.request_id
                context["message"] = (
                    f"已登记抖店验证码等待任务：{task.request_id}，"
                    f"有效到 {task.expires_at}。"
                )
            elif action == "fill_otp":
                if selected_store == DOUYIN_MALL_ALL_STORE:
                    results = []
                    passwords = []
                    for store in DOUYIN_MALL_STORES:
                        task = register_otp_wait()
                        result = fill_download_otp_and_confirm(task.request_id, store)
                        if result.get("unzip_password"):
                            passwords.append(
                                {
                                    "store": store,
                                    "password": result["unzip_password"],
                                    "masked": result.get("unzip_password_masked", ""),
                                }
                            )
                        safe_result = dict(result)
                        safe_result.pop("unzip_password", None)
                        results.append({"store": store, "otp_request_id": task.request_id, "result": safe_result})
                    context["action_result"] = results
                    context["unzip_passwords"] = passwords
                    context["request_id"] = ""
                    context["message"] = f"已依次处理 {len(results)} 个店铺的下载验证码并确认下载。"
                    return render(request, "collectors/douyin_mall_files.html", context)
                if not request_id:
                    raise ValueError("缺少 request_id，请先登记验证码等待任务。")
                result = fill_download_otp_and_confirm(request_id, selected_store)
                context["unzip_password"] = result.get("unzip_password", "")
                context["unzip_password_masked"] = result.get("unzip_password_masked", "")
                safe_result = dict(result)
                safe_result.pop("unzip_password", None)
                context["action_result"] = safe_result
                context["request_id"] = ""
                password_note = "，已获取解压码" if context["unzip_password"] else "，暂未获取到解压码"
                context["message"] = (
                    f"已尝试填写验证码 {result['code_masked']} 并确认下载{password_note}。"
                )
            elif action:
                raise ValueError(f"未知操作：{action}")
        except Exception as exc:
            context["error"] = str(exc)

    return render(request, "collectors/douyin_mall_files.html", context)


def douyin_mall_parser_view(request: HttpRequest):
    config = load_product_config()
    products = [
        {
            "name": name,
            "ids_text": "\n".join(item.get("product_ids", [])),
            "owners_text": "\n".join(
                f"{product_id}={item.get('owner_by_id', {}).get(product_id, '')}"
                for product_id in item.get("product_ids", [])
                if item.get("owner_by_id", {}).get(product_id, "")
            ),
        }
        for name, item in config.items()
    ]
    context = {
        "products": products,
        "config_path": str(PRODUCT_CONFIG_PATH),
        "skip_store_options": list(PARSER_STORES),
        "skip_stores": [],
        "target_day": (date.today() - timedelta(days=1)).isoformat(),
        "message": "",
        "error": "",
        "result": None,
    }
    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "save_product_ids":
                path = save_product_config(config_from_post(request.POST))
                config = load_product_config()
                context["products"] = [
                    {
                        "name": name,
                        "ids_text": "\n".join(item.get("product_ids", [])),
                        "owners_text": "\n".join(
                            f"{product_id}={item.get('owner_by_id', {}).get(product_id, '')}"
                            for product_id in item.get("product_ids", [])
                            if item.get("owner_by_id", {}).get(product_id, "")
                        ),
                    }
                    for name, item in config.items()
                ]
                context["message"] = f"商品 ID 配置已保存：{path}"
            elif action in {"parse_preview", "parse_sync"}:
                raw_day = (request.POST.get("target_day") or context["target_day"]).strip()
                target_day = date.fromisoformat(raw_day)
                context["target_day"] = raw_day
                skip_stores = {
                    value.strip()
                    for value in request.POST.getlist("skip_stores")
                    if value.strip() in PARSER_STORES
                }
                context["skip_stores"] = sorted(skip_stores)
                context["result"] = compare_and_sync_douyin_orders(
                    target_day,
                    write_to_feishu=action == "parse_sync",
                    skip_stores=skip_stores,
                )
                skipped = context["result"].get("skipped_stores") or []
                skipped_text = "；".join(
                    f"{item['store']}（{item['reason']}）" for item in skipped
                )
                base_message = (
                    "已解析全部有当天源文件的店铺、完成巨量对比并写入飞书。"
                    if action == "parse_sync"
                    else "已解析全部有当天源文件的店铺并完成巨量对比预览，未写入飞书。"
                )
                context["message"] = (
                    f"{base_message} 特殊跳过：{skipped_text}。"
                    if skipped_text
                    else base_message
                )
        except (ValueError, DouyinOrderParserError, FeishuError) as exc:
            context["error"] = str(exc)
    return render(request, "collectors/douyin_mall_parser.html", context)


def feishu_oauth_start_view(request: HttpRequest):
    return redirect(feishu_auth_url(state=request.GET.get("next", "")))


def feishu_oauth_callback_view(request: HttpRequest):
    code = request.GET.get("code", "")
    if not code:
        return JsonResponse(
            {"ok": False, "error": request.GET.get("error_description") or "缺少授权 code。"},
            status=400,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )
    try:
        result = exchange_user_access_token(code)
    except Exception as exc:
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )
    state = request.GET.get("state", "")
    if state and url_has_allowed_host_and_scheme(
        state,
        allowed_hosts={request.get_host()},
        require_https=False,
    ):
        return redirect(state)
    return JsonResponse(
        {"ok": True, "message": "飞书 user_access_token 已保存到本机。", **result},
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


@csrf_exempt
def report_tags_config_view(request: HttpRequest):
    error = ""

    if request.method == "POST":
        action = request.POST.get("action", "")
        try:
            if action == "create":
                name = request.POST.get("name", "").strip()
                if not name:
                    raise ValueError("标签名称不能为空。")
                ReportTag.objects.create(
                    name=name,
                    enabled=request.POST.get("enabled") == "on",
                    note=request.POST.get("note", "").strip(),
                    **{
                        field: request.POST.get(field) == "on"
                        for field in METRIC_FIELD_MAP.values()
                    },
                )
            elif action == "update":
                tag = get_object_or_404(ReportTag, id=int(request.POST["id"]))
                name = request.POST.get("name", "").strip()
                if not name:
                    raise ValueError("标签名称不能为空。")
                tag.name = name
                tag.enabled = request.POST.get("enabled") == "on"
                tag.note = request.POST.get("note", "").strip()
                for field in METRIC_FIELD_MAP.values():
                    setattr(tag, field, request.POST.get(field) == "on")
                tag.save()
            elif action == "delete":
                tag = get_object_or_404(ReportTag, id=int(request.POST["id"]))
                tag.delete()
            else:
                raise ValueError("未知操作。")
            return redirect("/config/report-tags/")
        except (ValueError, IntegrityError) as exc:
            error = str(exc)

    return render(
        request,
        "collectors/report_tags_config.html",
        {
            "tags": ReportTag.objects.order_by("id"),
            "active_tags": configured_report_tags(),
            "metric_options": configured_report_tag_options(enabled_only=False),
            "error": error,
        },
    )


@csrf_exempt
def collect_login_states_view(request: HttpRequest):
    if request.method != "POST":
        return HttpResponseBadRequest("请使用 POST。")

    try:
        body = _json_body(request)
        site_keys = body.get("sites")
        keep_open = bool(body.get("keep_open", False))
        results = collect_login_states(site_keys=site_keys, keep_open=keep_open)
    except Exception as exc:
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )

    return JsonResponse(
        {"ok": True, "results": results},
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


@csrf_exempt
def site_action_view(
    request: HttpRequest,
    site_key: str,
    action_key: str,
):
    if request.method != "POST":
        return HttpResponseBadRequest("请使用 POST。")

    try:
        result = invoke_site_action(site_key, action_key)
    except Exception as exc:
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )

    return JsonResponse(
        {"ok": True, "result": result},
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )


@csrf_exempt
def site_request_view(request: HttpRequest, site_key: str):
    if request.method != "POST":
        return HttpResponseBadRequest("请使用 POST。")

    try:
        body = _json_body(request)
        result = request_with_site_session(
            site_key,
            method=body.get("method", "GET"),
            url=body["url"],
            headers=body.get("headers"),
            params=body.get("params"),
            data=body.get("data"),
            json_body=body.get("json"),
            timeout=int(body.get("timeout", 30_000)),
            max_body_chars=int(body.get("max_body_chars", 20_000)),
        )
    except KeyError as exc:
        return JsonResponse(
            {"ok": False, "error": f"缺少参数：{exc}"},
            status=400,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )
    except Exception as exc:
        return JsonResponse(
            {"ok": False, "error": str(exc)},
            status=400,
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )

    return JsonResponse(
        {"ok": True, "result": result},
        json_dumps_params={"ensure_ascii": False, "indent": 2},
    )
