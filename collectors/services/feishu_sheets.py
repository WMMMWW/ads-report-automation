from __future__ import annotations

import json
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path
from dataclasses import dataclass
from typing import Any

from django.conf import settings


FEISHU_CONFIG_PATH = Path(settings.BASE_DIR) / "feishu_local.json"
FEISHU_TOKEN_PATH = Path(settings.BASE_DIR) / "feishu_user_token.json"
FEISHU_REDIRECT_URI = "http://127.0.0.1:8010/feishu/oauth/callback/"
FEISHU_OAUTH_SCOPES = "sheets:spreadsheet drive:export:readonly docs:document:export wiki:node:read offline_access"
AUTH_URL = "https://accounts.feishu.cn/open-apis/authen/v1/authorize"
TOKEN_URL = "https://accounts.feishu.cn/oauth/v3/token"
TENANT_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
SHEETS_API_BASE = "https://open.feishu.cn/open-apis/sheets/v2/spreadsheets"
SHEETS_V3_API_BASE = "https://open.feishu.cn/open-apis/sheets/v3/spreadsheets"
DRIVE_API_BASE = "https://open.feishu.cn/open-apis/drive/v1"
WIKI_API_BASE = "https://open.feishu.cn/open-apis/wiki/v2/spaces"


class FeishuError(RuntimeError):
    pass


@dataclass(frozen=True)
class FeishuDoc:
    name: str
    spreadsheet_token: str
    sheet_id: str


FEISHU_DOCS = {
    "瑞隆安": FeishuDoc("瑞隆安", "IHOEwuFABiRGNdkygilcftPOncb", "7ocLAK"),
    "曹清华": FeishuDoc("曹清华", "OjXjw3uDdib293k4Qx2czaE7n9K", "Xf6CAx"),
    "荣发": FeishuDoc("荣发", "DBzMwX65bi99QFkW7iZczlLSnpb", "8OoG7C"),
    "百年尚氏": FeishuDoc("百年尚氏", "Xm2IwDb2DiPrBQkYFXGcTpE8n2U", "5OXvEt"),
    "珍疏服-聚好麦2贴-": FeishuDoc("珍疏服-聚好麦2贴-", "P8H0wi5Gpixz0fkKUO7cqcRgnbg", "7qwCOZ"),
    "巨量": FeishuDoc("巨量", "SO99w705wiuJdfkd5P4cxRjdnph", "vpEDVE"),
    "巨量起起": FeishuDoc("巨量起起", "Nam1ww7txikBqTkaaFRcRHlGnJg", "2xKop3"),
    "乌鸡白凤丸": FeishuDoc("乌鸡白凤丸", "OREvwhi7xicNPakwkU3c6LjWnBh", "f789ce"),
    "新曲线": FeishuDoc("新曲线", "MsNfwxH3IiD3Xqk4ldAcoDLZnKf", "G4RmDS"),
    # The November CID daily table is the hidden "11月腾讯" sheet, not the
    # similarly named time-period sheet in the same spreadsheet.
    "肠胃宁咽炎片": FeishuDoc("肠胃宁咽炎片", "Nam1ww7txikBqTkaaFRcRHlGnJg", "7hHl0i"),
    "调经膏": FeishuDoc("调经膏", "EOJ3w3YsqiZvsokdryocIGZMnmf", "99191d"),
}


def _load_config() -> dict[str, str]:
    if FEISHU_CONFIG_PATH.exists():
        data = json.loads(FEISHU_CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        data = {}
    app_id = data.get("app_id") or getattr(settings, "FEISHU_APP_ID", "")
    app_secret = data.get("app_secret") or getattr(settings, "FEISHU_APP_SECRET", "")
    if not app_id or not app_secret:
        raise FeishuError("缺少飞书 app_id/app_secret，请配置 feishu_local.json。")
    return {"app_id": app_id, "app_secret": app_secret}


def _request_json(
    method: str,
    url: str,
    *,
    token: str = "",
    body: dict[str, Any] | None = None,
    form: bool = False,
) -> dict[str, Any]:
    if body is None:
        data = None
    elif form:
        data = urllib.parse.urlencode(body).encode("utf-8")
    else:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/x-www-form-urlencoded" if form else "application/json; charset=utf-8",
        # Avoid reusing a connection that the Feishu edge may have already closed.
        "Connection": "close",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    transient_errors = (urllib.error.URLError, TimeoutError, ConnectionResetError, ssl.SSLError)
    for attempt in range(4):
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
                payload["_http_status"] = response.status
                return payload
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"raw": raw[:500]}
            payload["_http_status"] = exc.code
            raise FeishuError(f"飞书接口 HTTP {exc.code}：{payload.get('msg') or payload.get('message') or payload}") from exc
        except transient_errors:
            if attempt >= 3:
                raise
            time.sleep(0.8 * (2**attempt))


def auth_url(state: str = "") -> str:
    config = _load_config()
    params = {
        "client_id": config["app_id"],
        "redirect_uri": FEISHU_REDIRECT_URI,
        "scope": FEISHU_OAUTH_SCOPES,
    }
    if state:
        params["state"] = state
    return f"{AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_user_access_token(code: str) -> dict[str, Any]:
    config = _load_config()
    payload = _request_json(
        "POST",
        TOKEN_URL,
        body={
            "grant_type": "authorization_code",
            "client_id": config["app_id"],
            "client_secret": config["app_secret"],
            "code": code,
            "redirect_uri": FEISHU_REDIRECT_URI,
        },
        form=True,
    )
    if payload.get("code") not in (0, None):
        raise FeishuError(payload.get("msg") or "飞书授权码换 token 失败。")
    data = payload.get("data") or payload
    access_token = data.get("user_access_token") or data.get("access_token")
    if not access_token:
        raise FeishuError(f"飞书 token 响应缺少 access_token：{payload}")
    saved = _save_user_token(data)
    return {"ok": True, "expires_at": saved["expires_at"], "has_refresh_token": bool(saved["refresh_token"])}


def _save_user_token(data: dict[str, Any]) -> dict[str, Any]:
    access_token = data.get("user_access_token") or data.get("access_token")
    if not access_token:
        raise FeishuError("飞书 token 响应缺少 access_token。")
    now = int(time.time())
    expires_in = int(data.get("expires_in") or data.get("expire") or 7200)
    refresh_expires_in = int(data.get("refresh_expires_in") or data.get("refresh_token_expires_in") or 0)
    saved = {
        "access_token": access_token,
        "refresh_token": data.get("refresh_token", ""),
        "expires_at": now + expires_in - 60,
        "token_type": data.get("token_type", "Bearer"),
    }
    if refresh_expires_in:
        saved["refresh_expires_at"] = now + refresh_expires_in - 60
    FEISHU_TOKEN_PATH.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    return saved


def refresh_user_access_token() -> dict[str, Any]:
    if not FEISHU_TOKEN_PATH.exists():
        raise FeishuError("尚未获取飞书 user_access_token，请先打开 /feishu/oauth/start/ 授权。")
    current = json.loads(FEISHU_TOKEN_PATH.read_text(encoding="utf-8"))
    refresh_token = current.get("refresh_token") or ""
    if not refresh_token:
        raise FeishuError("飞书 token 缺少 refresh_token，请重新授权一次。")
    if int(current.get("refresh_expires_at") or 0) and int(current["refresh_expires_at"]) <= int(time.time()):
        raise FeishuError("飞书 refresh_token 已过期，请重新授权。")

    config = _load_config()
    payload = _request_json(
        "POST",
        TOKEN_URL,
        body={
            "grant_type": "refresh_token",
            "client_id": config["app_id"],
            "client_secret": config["app_secret"],
            "refresh_token": refresh_token,
        },
        form=True,
    )
    if payload.get("code") not in (0, None):
        raise FeishuError(payload.get("msg") or "刷新飞书 user_access_token 失败。")
    data = payload.get("data") or payload
    saved = _save_user_token(data)
    return {"ok": True, "expires_at": saved["expires_at"], "has_refresh_token": bool(saved["refresh_token"])}


def user_access_token() -> str:
    if not FEISHU_TOKEN_PATH.exists():
        raise FeishuError("尚未获取飞书 user_access_token，请先打开 /feishu/oauth/start/ 授权。")
    data = json.loads(FEISHU_TOKEN_PATH.read_text(encoding="utf-8"))
    if int(data.get("expires_at") or 0) <= int(time.time()):
        if data.get("refresh_token"):
            refresh_user_access_token()
            data = json.loads(FEISHU_TOKEN_PATH.read_text(encoding="utf-8"))
        else:
            raise FeishuError("飞书 user_access_token 已过期，请重新授权。")
    return data["access_token"]


def tenant_access_token() -> str:
    config = _load_config()
    payload = _request_json("POST", TENANT_TOKEN_URL, body={"app_id": config["app_id"], "app_secret": config["app_secret"]})
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "获取 tenant_access_token 失败。")
    return payload["tenant_access_token"]


def get_values(doc: FeishuDoc, range_ref: str, *, use_user_token: bool = True) -> list[list[Any]]:
    token = user_access_token() if use_user_token else tenant_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    encoded_range = urllib.parse.quote(range_ref, safe="")
    payload = _request_json(
        "GET",
        f"https://open.feishu.cn/open-apis/sheets/v2/spreadsheets/{encoded_token}/values/{encoded_range}",
        token=token,
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "读取飞书表格失败。")
    value_range = (payload.get("data") or {}).get("valueRange") or {}
    return value_range.get("values") or []


def get_values_payload(
    doc: FeishuDoc,
    range_ref: str,
    *,
    value_render_option: str = "",
    datetime_render_option: str = "",
    use_user_token: bool = True,
) -> dict[str, Any]:
    token = user_access_token() if use_user_token else tenant_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    encoded_range = urllib.parse.quote(range_ref, safe="")
    query = {}
    if value_render_option:
        query["valueRenderOption"] = value_render_option
    if datetime_render_option:
        query["dateTimeRenderOption"] = datetime_render_option
    suffix = f"?{urllib.parse.urlencode(query)}" if query else ""
    payload = _request_json(
        "GET",
        f"{SHEETS_API_BASE}/{encoded_token}/values/{encoded_range}{suffix}",
        token=token,
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "读取飞书表格失败。")
    return payload


def put_values(doc: FeishuDoc, range_ref: str, values: list[list[Any]]) -> dict[str, Any]:
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json(
        "PUT",
        f"{SHEETS_API_BASE}/{encoded_token}/values",
        token=token,
        body={"valueRange": {"range": range_ref, "values": values}},
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "写入飞书表格失败。")
    return payload


def formula(text: str) -> dict[str, str]:
    return {"type": "formula", "text": text if text.startswith("=") else f"={text}"}


def sheet_metadata(doc: FeishuDoc, *, use_user_token: bool = True) -> list[dict[str, Any]]:
    token = user_access_token() if use_user_token else tenant_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json("GET", f"{SHEETS_V3_API_BASE}/{encoded_token}/sheets/query", token=token)
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "读取飞书工作表列表失败。")
    return (payload.get("data") or {}).get("sheets") or []


def find_sheet_by_title(doc: FeishuDoc, title: str, *, use_user_token: bool = True) -> dict[str, Any] | None:
    for sheet in sheet_metadata(doc, use_user_token=use_user_token):
        if sheet.get("title") == title:
            return sheet
    return None


def sheet_id(sheet: dict[str, Any]) -> str:
    return str(sheet.get("sheet_id") or sheet.get("sheetId") or "")


def copy_sheet(doc: FeishuDoc, source_sheet_id: str, title: str) -> str:
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json(
        "POST",
        f"{SHEETS_API_BASE}/{encoded_token}/sheets_batch_update",
        token=token,
        body={
            "requests": [{
                "copySheet": {
                    "source": {"sheetId": source_sheet_id},
                    "destination": {"title": title},
                }
            }]
        },
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"复制飞书工作表 {title} 失败。")
    replies = (payload.get("data") or {}).get("replies") or []
    properties = ((replies[0] or {}).get("copySheet") or {}).get("properties") if replies else {}
    copied_sheet_id = str((properties or {}).get("sheetId") or "")
    if not copied_sheet_id:
        raise FeishuError(f"复制飞书工作表 {title} 后未返回 sheetId。")
    return copied_sheet_id


def rename_sheet(doc: FeishuDoc, target_sheet_id: str, title: str) -> dict[str, Any]:
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json(
        "POST",
        f"{SHEETS_API_BASE}/{encoded_token}/sheets_batch_update",
        token=token,
        body={
            "requests": [{
                "updateSheet": {
                    "properties": {"sheetId": target_sheet_id, "title": title},
                    "fields": "title",
                }
            }]
        },
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"重命名飞书工作表为 {title} 失败。")
    return payload


def delete_dimension_rows(doc: FeishuDoc, target_sheet_id: str, start_row: int, end_row: int) -> dict[str, Any]:
    if end_row < start_row:
        return {"code": 0, "skipped": True, "reason": "empty row range"}
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json(
        "DELETE",
        f"{SHEETS_API_BASE}/{encoded_token}/dimension_range",
        token=token,
        body={
            "dimension": {
                "sheetId": target_sheet_id,
                "majorDimension": "ROWS",
                "startIndex": start_row,
                "endIndex": end_row,
            }
        },
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "删除飞书行失败。")
    return payload


def insert_dimension_rows(
    doc: FeishuDoc,
    target_sheet_id: str,
    start_index: int,
    end_index: int,
    *,
    inherit_style: str = "",
) -> dict[str, Any]:
    if end_index < start_index:
        return {"code": 0, "skipped": True, "reason": "empty row range"}
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    body = {
        "dimension": {
            "sheetId": target_sheet_id,
            "majorDimension": "ROWS",
            "startIndex": start_index,
            "endIndex": end_index,
        }
    }
    if inherit_style:
        body["inheritStyle"] = inherit_style
    payload = _request_json(
        "POST",
        f"{SHEETS_API_BASE}/{encoded_token}/insert_dimension_range",
        token=token,
        body=body,
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "插入飞书行失败。")
    return payload


def set_rows_visible(
    doc: FeishuDoc,
    target_sheet_id: str,
    start_row: int,
    end_row: int,
    visible: bool,
) -> dict[str, Any]:
    if end_row < start_row:
        return {"code": 0, "skipped": True, "reason": "empty row range"}
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json(
        "PUT",
        f"{SHEETS_API_BASE}/{encoded_token}/dimension_range",
        token=token,
        body={
            "dimension": {
                "sheetId": target_sheet_id,
                "majorDimension": "ROWS",
                "startIndex": start_row,
                "endIndex": end_row,
            },
            "dimensionProperties": {"visible": visible},
        },
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "更新飞书行可见性失败。")
    return payload


def merge_cells(doc: FeishuDoc, range_ref: str) -> dict[str, Any]:
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json(
        "POST",
        f"{SHEETS_API_BASE}/{encoded_token}/merge_cells",
        token=token,
        body={"range": range_ref, "mergeType": "MERGE_ALL"},
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "合并飞书单元格失败。")
    return payload


def unmerge_cells(doc: FeishuDoc, range_ref: str) -> dict[str, Any]:
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json(
        "POST",
        f"{SHEETS_API_BASE}/{encoded_token}/unmerge_cells",
        token=token,
        body={"range": range_ref},
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "拆分飞书单元格失败。")
    return payload


def append_style(doc: FeishuDoc, range_ref: str, style: dict[str, Any]) -> dict[str, Any]:
    token = user_access_token()
    encoded_token = urllib.parse.quote(doc.spreadsheet_token, safe="")
    payload = _request_json(
        "PUT",
        f"{SHEETS_API_BASE}/{encoded_token}/style",
        token=token,
        body={"appendStyle": {"range": range_ref, "style": style}},
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or "设置飞书单元格样式失败。")
    return payload


def wiki_node_info(doc: FeishuDoc) -> dict[str, Any]:
    token = user_access_token()
    query = urllib.parse.urlencode({"token": doc.spreadsheet_token})
    payload = _request_json("GET", f"{WIKI_API_BASE}/get_node?{query}", token=token)
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"读取飞书 wiki 节点失败：{doc.name}")
    data = payload.get("data") or {}
    return data.get("node") or data


def export_object_token(doc: FeishuDoc) -> tuple[str, str]:
    node = wiki_node_info(doc)
    obj_token = str(node.get("obj_token") or node.get("objToken") or "")
    obj_type = str(node.get("obj_type") or node.get("objType") or "sheet")
    if not obj_token:
        raise FeishuError(f"飞书 wiki 节点缺少真实表格 token：{doc.name}")
    export_type = "sheet" if obj_type in {"sheet", "spreadsheet"} else obj_type
    return obj_token, export_type


def create_export_task(doc: FeishuDoc, *, file_extension: str = "xlsx") -> tuple[str, str]:
    token = user_access_token()
    object_token, object_type = export_object_token(doc)
    payload = _request_json(
        "POST",
        f"{DRIVE_API_BASE}/export_tasks",
        token=token,
        body={
            "file_extension": file_extension,
            "token": object_token,
            "type": object_type,
        },
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"创建飞书导出任务失败：{doc.name}")
    ticket = str(((payload.get("data") or {}).get("ticket") or ""))
    if not ticket:
        raise FeishuError(f"创建飞书导出任务后未返回 ticket：{doc.name}")
    return ticket, object_token


def export_task_result(doc: FeishuDoc, ticket: str, object_token: str) -> dict[str, Any]:
    token = user_access_token()
    encoded_ticket = urllib.parse.quote(ticket, safe="")
    query = urllib.parse.urlencode({"token": object_token})
    payload = _request_json(
        "GET",
        f"{DRIVE_API_BASE}/export_tasks/{encoded_ticket}?{query}",
        token=token,
    )
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"查询飞书导出任务失败：{doc.name}")
    return (payload.get("data") or {}).get("result") or {}


def wait_export_file_token(
    doc: FeishuDoc,
    ticket: str,
    object_token: str,
    *,
    timeout_seconds: int = 120,
    poll_seconds: float = 2.0,
) -> str:
    deadline = time.time() + timeout_seconds
    last_result: dict[str, Any] = {}
    while time.time() < deadline:
        result = export_task_result(doc, ticket, object_token)
        last_result = result
        job_status = int(result.get("job_status") or 0)
        file_token = str(result.get("file_token") or "")
        if job_status == 0 and file_token:
            return file_token
        if job_status not in {1, 2}:
            raise FeishuError(f"飞书导出任务失败：{doc.name}，状态 {job_status}")
        time.sleep(poll_seconds)
    raise FeishuError(f"等待飞书导出任务超时：{doc.name}，最后状态 {last_result}")


def download_exported_file(file_token: str, output_path: Path) -> Path:
    token = user_access_token()
    encoded_file_token = urllib.parse.quote(file_token, safe="")
    request = urllib.request.Request(
        f"{DRIVE_API_BASE}/export_tasks/file/{encoded_file_token}/download",
        headers={"Authorization": f"Bearer {token}"},
        method="GET",
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            output_path.write_bytes(response.read())
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        raise FeishuError(f"下载飞书导出文件失败 HTTP {exc.code}：{raw[:300]}") from exc
    if output_path.stat().st_size <= 0:
        raise FeishuError(f"下载飞书导出文件为空：{output_path}")
    return output_path


def export_spreadsheet_xlsx(doc: FeishuDoc, output_path: Path) -> Path:
    ticket, object_token = create_export_task(doc, file_extension="xlsx")
    file_token = wait_export_file_token(doc, ticket, object_token)
    return download_exported_file(file_token, output_path)
