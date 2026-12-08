from __future__ import annotations

import html
import json
import mimetypes
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .browser import find_chrome
from .feishu_sheets import (
    FEISHU_DOCS,
    FeishuDoc,
    FeishuError,
    find_sheet_by_title,
    get_values_payload,
    sheet_id,
    tenant_access_token,
)
from .feishu_tencent_sync import (
    BAINIAN_SHANGSHI_CONFIG,
    RONGFA_CONFIG,
    RUILONGAN_CONFIG,
    ZHENSHUFU_CONFIG,
    days_in_month,
    disease_block_start_row,
    disease_month_summary_row,
    month_summary_title,
    month_title,
    multi_day_start_row,
    multi_day_summary_row,
    multi_month_summary_row,
    summary_row_for_month,
    suffixed_month_title,
    parse_month_day_label,
    rich_cell_text,
)


DEFAULT_TENCENT_IMAGE_BOT_CHAT_NAME = "腾讯日报表"


@dataclass(frozen=True)
class ImageBuildResult:
    name: str
    sheet_title: str
    output_path: str
    rows: int
    columns: int
    bytes: int


@dataclass(frozen=True)
class ImageSendResult:
    name: str
    output_path: str
    image_key: str
    webhook_status: int
    bytes: int
    message_type: str = "image"
    file_key: str = ""
    note: str = ""


@dataclass(frozen=True)
class SheetImageSpec:
    name: str
    doc: FeishuDoc
    sheet_title: str
    column_count: int
    ranges: tuple[tuple[int, int], ...]
    layout: str = "single"


def desktop_output_dir() -> Path:
    return Path.home() / "Desktop" / "腾讯广告飞书图片"


def build_tencent_feishu_images(
    *,
    run_date: date | None = None,
    output_dir: Path | None = None,
) -> list[ImageBuildResult]:
    run_date = run_date or date.today()
    output_dir = output_dir or desktop_output_dir()
    output_dir.mkdir(parents=True, exist_ok=True)

    # Verify tenant token up front; the token itself is intentionally never logged.
    tenant_access_token()

    specs = tencent_image_specs(run_date)
    results: list[ImageBuildResult] = []
    for spec in specs:
        rows = read_spec_rows(spec)
        if not rows:
            raise FeishuError(f"{spec.name} 没有读到可渲染数据。")
        output_path = output_dir / f"{safe_filename(spec.name)}.png"
        render_table_png(rows, output_path, title=f"{spec.name} · {spec.sheet_title}", layout=spec.layout)
        results.append(
            ImageBuildResult(
                name=spec.name,
                sheet_title=spec.sheet_title,
                output_path=str(output_path),
                rows=len(rows),
                columns=spec.column_count,
                bytes=output_path.stat().st_size,
            )
        )
    return results


def send_tencent_feishu_images_to_bot(
    *,
    run_date: date | None = None,
    output_dir: Path | None = None,
    include_images: bool = True,
) -> list[ImageSendResult]:
    results = build_tencent_feishu_images(run_date=run_date, output_dir=output_dir) if include_images else []
    token = tenant_access_token()
    chat = resolve_feishu_app_bot_chat(token=token)
    sent: list[ImageSendResult] = []
    for result in results:
        image_path = Path(result.output_path)
        image_key = upload_feishu_image(image_path, token=token)
        status = send_app_bot_image(chat["chat_id"], image_key, token=token)
        sent.append(
            ImageSendResult(
                name=result.name,
                output_path=result.output_path,
                image_key=image_key,
                webhook_status=status,
                bytes=result.bytes,
                note=f"应用机器人已发送到群：{chat['name']}。",
            )
        )
    return sent


def upload_feishu_image(image_path: Path, *, token: str) -> str:
    if not image_path.exists() or image_path.stat().st_size <= 0:
        raise FeishuError(f"图片文件不存在或为空：{image_path}")

    boundary = f"----codex-feishu-{uuid.uuid4().hex}"
    body = multipart_form_data(
        boundary,
        fields={"image_type": "message"},
        files={"image": image_path},
    )
    request = Request(
        "https://open.feishu.cn/open-apis/im/v1/images",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    payload = read_json_response(request, "上传飞书图片失败")
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"上传飞书图片失败：{payload}")
    image_key = ((payload.get("data") or {}).get("image_key") or "").strip()
    if not image_key:
        raise FeishuError(f"上传飞书图片后未返回 image_key：{payload}")
    return image_key


def upload_feishu_file(file_path: Path, *, token: str, file_type: str) -> str:
    if not file_path.exists() or file_path.stat().st_size <= 0:
        raise FeishuError(f"文件不存在或为空：{file_path}")

    boundary = f"----codex-feishu-{uuid.uuid4().hex}"
    body = multipart_form_data(
        boundary,
        fields={"file_type": file_type, "file_name": file_path.name},
        files={"file": file_path},
    )
    request = Request(
        "https://open.feishu.cn/open-apis/im/v1/files",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    payload = read_json_response(request, "上传飞书文件失败")
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"上传飞书文件失败：{payload}")
    file_key = ((payload.get("data") or {}).get("file_key") or "").strip()
    if not file_key:
        raise FeishuError(f"上传飞书文件后未返回 file_key：{payload}")
    return file_key


def list_feishu_app_bot_chats(*, token: str | None = None) -> list[dict[str, str]]:
    token = token or tenant_access_token()
    chats: list[dict[str, str]] = []
    page_token = ""
    while True:
        query = {"page_size": "100"}
        if page_token:
            query["page_token"] = page_token
        request = Request(
            f"https://open.feishu.cn/open-apis/im/v1/chats?{urlencode(query)}",
            headers={"Authorization": f"Bearer {token}"},
            method="GET",
        )
        payload = read_json_response(request, "获取飞书应用机器人群列表失败")
        if payload.get("code") != 0:
            raise FeishuError(payload.get("msg") or f"获取飞书应用机器人群列表失败：{payload}")
        data = payload.get("data") or {}
        for item in data.get("items") or []:
            chat_id = (item.get("chat_id") or item.get("open_chat_id") or "").strip()
            name = (item.get("name") or item.get("chat_name") or "").strip()
            if chat_id:
                chats.append({"chat_id": chat_id, "name": name or chat_id})
        if not data.get("has_more"):
            return chats
        page_token = (data.get("page_token") or "").strip()
        if not page_token:
            return chats


def resolve_feishu_app_bot_chat(
    *,
    token: str | None = None,
    chat_id: str | None = None,
    chat_name: str = DEFAULT_TENCENT_IMAGE_BOT_CHAT_NAME,
) -> dict[str, str]:
    if chat_id:
        return {"chat_id": chat_id, "name": chat_name or chat_id}

    chats = list_feishu_app_bot_chats(token=token)
    if not chats:
        raise FeishuError("飞书应用机器人未加入任何群，无法发送文件。")

    if chat_name:
        for chat in chats:
            if chat["name"] == chat_name:
                return chat

    if len(chats) == 1:
        return chats[0]

    names = "、".join(chat["name"] for chat in chats)
    raise FeishuError(f"飞书应用机器人加入了多个群，请配置目标群；当前群：{names}")


def send_app_bot_file(chat_id: str, file_key: str, *, token: str) -> int:
    body = json.dumps(
        {
            "receive_id": chat_id,
            "msg_type": "file",
            "content": json.dumps({"file_key": file_key}, ensure_ascii=False),
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(
        "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
        method="POST",
    )
    payload = read_json_response(request, "发送飞书应用机器人文件失败")
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"发送飞书应用机器人文件失败：{payload}")
    return int(payload.get("_http_status") or 200)


def send_app_bot_image(chat_id: str, image_key: str, *, token: str) -> int:
    body = json.dumps(
        {
            "receive_id": chat_id,
            "msg_type": "image",
            "content": json.dumps({"image_key": image_key}, ensure_ascii=False),
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(
        "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
        method="POST",
    )
    payload = read_json_response(request, "发送飞书应用机器人图片失败")
    if payload.get("code") != 0:
        raise FeishuError(payload.get("msg") or f"发送飞书应用机器人图片失败：{payload}")
    return int(payload.get("_http_status") or 200)


def send_bot_image(webhook_url: str, image_key: str) -> int:
    body = json.dumps(
        {"msg_type": "image", "content": {"image_key": image_key}},
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    payload = read_json_response(request, "发送飞书机器人图片失败")
    if payload.get("StatusCode") not in (None, 0) or payload.get("code") not in (None, 0):
        raise FeishuError(payload.get("msg") or payload.get("StatusMessage") or f"发送飞书机器人图片失败：{payload}")
    return int(payload.get("_http_status") or 200)


def send_bot_file(webhook_url: str, file_key: str) -> int:
    body = json.dumps(
        {"msg_type": "file", "content": {"file_key": file_key}},
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    payload = read_json_response(request, "发送飞书机器人文件失败")
    if payload.get("StatusCode") not in (None, 0) or payload.get("code") not in (None, 0):
        raise FeishuError(payload.get("msg") or payload.get("StatusMessage") or f"发送飞书机器人文件失败：{payload}")
    return int(payload.get("_http_status") or 200)


def send_bot_text(webhook_url: str, text: str) -> int:
    body = json.dumps(
        {"msg_type": "text", "content": {"text": text}},
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    payload = read_json_response(request, "发送飞书机器人文本失败")
    if payload.get("StatusCode") not in (None, 0) or payload.get("code") not in (None, 0):
        raise FeishuError(payload.get("msg") or payload.get("StatusMessage") or f"发送飞书机器人文本失败：{payload}")
    return int(payload.get("_http_status") or 200)


def multipart_form_data(boundary: str, *, fields: dict[str, str], files: dict[str, Path]) -> bytes:
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"),
                value.encode("utf-8"),
                b"\r\n",
            ]
        )
    for name, path in files.items():
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        chunks.extend(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                (
                    f'Content-Disposition: form-data; name="{name}"; '
                    f'filename="{path.name}"\r\n'
                ).encode("utf-8"),
                f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
                path.read_bytes(),
                b"\r\n",
            ]
        )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks)


def read_json_response(request: Request, context: str) -> dict[str, Any]:
    try:
        with urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8", errors="replace")
            payload = json.loads(raw)
            payload["_http_status"] = response.status
            return payload
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"raw": raw[:500]}
        raise FeishuError(f"{context} HTTP {exc.code}：{payload.get('msg') or payload.get('message') or payload}") from exc
    except URLError as exc:
        raise FeishuError(f"{context}：{exc}") from exc
    except json.JSONDecodeError as exc:
        raise FeishuError(f"{context}：响应不是 JSON") from exc


def tencent_image_specs(run_date: date) -> list[SheetImageSpec]:
    if run_date.day == 1:
        return rollover_tail_specs(run_date)
    return current_month_specs(run_date)


def current_month_specs(run_date: date) -> list[SheetImageSpec]:
    summary_row = summary_row_for_month(run_date)
    single_ranges = ((1, run_date.day + 1), (summary_row, summary_row))
    yesterday = run_date - timedelta(days=1)
    if yesterday.month == run_date.month:
        bainian_ranges = ((1, yesterday.day + 1), (summary_row, summary_row))
    else:
        bainian_ranges = single_ranges

    disease_count = len(ZHENSHUFU_CONFIG.diseases)
    disease_summary = disease_month_summary_row(run_date, disease_count)
    disease_end = disease_block_start_row(run_date.day, disease_count) + disease_count - 1
    disease_ranges = ((1, disease_end), (disease_summary, disease_summary))
    return [
        SheetImageSpec("瑞隆安", FEISHU_DOCS[RUILONGAN_CONFIG.doc_key], month_title(run_date), 10, single_ranges),
        SheetImageSpec("荣发", FEISHU_DOCS[RONGFA_CONFIG.doc_key], month_title(run_date), 14, single_ranges),
        SheetImageSpec("百年尚氏", FEISHU_DOCS[BAINIAN_SHANGSHI_CONFIG.doc_key], month_title(run_date), 15, bainian_ranges),
        SheetImageSpec(
            "珍疏服-聚好麦2贴-",
            FEISHU_DOCS[ZHENSHUFU_CONFIG.doc_key],
            suffixed_month_title(run_date, ZHENSHUFU_CONFIG.sheet_title_suffix),
            14,
            disease_ranges,
            "disease",
        ),
    ]


def rollover_tail_specs(run_date: date) -> list[SheetImageSpec]:
    previous_day = run_date - timedelta(days=1)
    previous_summary = summary_row_for_month(previous_day)
    single_tail = ((1, previous_summary + 2),)
    bainian_tail = ((1, previous_summary),)

    disease_count = len(ZHENSHUFU_CONFIG.diseases)
    previous_disease_summary = disease_month_summary_row(previous_day, disease_count)
    disease_tail_end = previous_disease_summary + disease_count + 1
    disease_tail = ((1, disease_tail_end),)

    previous_title = month_title(previous_day)
    return [
        SheetImageSpec("瑞隆安", FEISHU_DOCS[RUILONGAN_CONFIG.doc_key], previous_title, 10, single_tail),
        SheetImageSpec("荣发", FEISHU_DOCS[RONGFA_CONFIG.doc_key], previous_title, 14, single_tail),
        SheetImageSpec("百年尚氏", FEISHU_DOCS[BAINIAN_SHANGSHI_CONFIG.doc_key], previous_title, 15, bainian_tail),
        SheetImageSpec(
            "珍疏服-聚好麦2贴-",
            FEISHU_DOCS[ZHENSHUFU_CONFIG.doc_key],
            suffixed_month_title(previous_day, ZHENSHUFU_CONFIG.sheet_title_suffix),
            14,
            disease_tail,
            "disease",
        ),
    ]


def date_near_run_date(label: str, run_date: date) -> date | None:
    match = parse_month_day_label(label, run_date.year)
    if not match:
        return None
    if match.month > run_date.month:
        return match.replace(year=run_date.year - 1)
    return match


def read_spec_rows(spec: SheetImageSpec) -> list[list[str]]:
    target_sheet_id = find_target_sheet_id(spec.doc, spec.sheet_title)
    rows: list[list[str]] = []
    for start_row, end_row in spec.ranges:
        fetched = formatted_values(spec.doc, target_sheet_id, start_row, end_row, spec.column_count)
        rows.extend(fetched)
    return trim_empty_rows(rows)


def find_target_sheet_id(doc: FeishuDoc, title: str) -> str:
    sheet = find_sheet_by_title(doc, title, use_user_token=False)
    if not sheet:
        raise FeishuError(f"{doc.name} 未找到工作表：{title}")
    return sheet_id(sheet)


def formatted_values(
    doc: FeishuDoc,
    target_sheet_id: str,
    start_row: int,
    end_row: int,
    column_count: int,
) -> list[list[str]]:
    end_column = column_name(column_count)
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A{start_row}:{end_column}{end_row}",
        value_render_option="FormattedValue",
        datetime_render_option="FormattedString",
        use_user_token=False,
    )
    values = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    normalized: list[list[str]] = []
    for row in values:
        normalized.append(normalize_row(row, column_count))
    return normalized


def normalize_row(row: list[Any], column_count: int) -> list[str]:
    values = [rich_cell_text(value) for value in row[:column_count]]
    if len(values) < column_count:
        values.extend([""] * (column_count - len(values)))
    return values


def trim_empty_rows(rows: list[list[str]]) -> list[list[str]]:
    return [row for row in rows if any(cell.strip() for cell in row)]


def column_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def render_table_png(rows: list[list[str]], output_path: Path, *, title: str, layout: str = "single") -> None:
    from playwright.sync_api import sync_playwright

    html_text = table_html(rows, title=title, layout=layout)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=str(find_chrome()),
            headless=True,
        )
        page = browser.new_page(viewport={"width": 2200, "height": 1600}, device_scale_factor=1)
        page.set_content(html_text, wait_until="domcontentloaded")
        table = page.locator(".sheet-card")
        table.screenshot(path=str(output_path))
        browser.close()


def table_html(rows: list[list[str]], *, title: str, layout: str = "single") -> str:
    column_count = max(len(row) for row in rows)
    table_rows = render_table_rows(rows, layout)
    min_width = max(980, column_count * 88)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 12px; background: #ffffff; font-family: "Microsoft YaHei", Arial, sans-serif; }}
  .sheet-card {{ display: inline-block; background: #ffffff; }}
  .title {{ display: none; }}
  table {{ border-collapse: collapse; table-layout: fixed; min-width: {min_width}px; font-size: 14px; color: #111827; }}
  th, td {{ border: 1px solid #d9d9d9; height: 31px; padding: 4px 8px; text-align: center; vertical-align: middle; white-space: nowrap; overflow: hidden; }}
  th {{ background: #83d7f0; font-weight: 700; color: #000; }}
  td {{ background: #fff; font-weight: 400; }}
  tr.daily-summary td {{ background: #d9f3fb; font-weight: 700; }}
  tr.month-summary td {{ background: #f2f2f2; font-weight: 700; }}
  .summary-emphasis {{ color: #ff0000; font-weight: 700; }}
</style>
</head>
<body>
  <div class="sheet-card">
    <div class="title">{html.escape(title)}</div>
    <table>
      {table_rows}
    </table>
  </div>
</body>
</html>"""


def render_table_rows(rows: list[list[str]], layout: str) -> str:
    if not rows:
        return ""
    rendered = [row_html(rows[0], 0, layout)]
    index = 1
    while index < len(rows):
        if layout == "multi" and is_multi_day_start(rows, index):
            rendered.extend(multi_day_block_html(rows[index:index + 3]))
            index += 3
            continue
        if layout == "disease" and is_disease_day_start(rows, index):
            rendered.extend(disease_day_block_html(rows[index:index + 4]))
            index += 4
            continue
        rendered.append(row_html(rows[index], index, layout))
        index += 1
    return "\n".join(rendered)


def row_html(row: list[str], row_index: int, layout: str = "single") -> str:
    if row_index == 0:
        cells = "".join(f"<th>{html.escape(cell)}</th>" for cell in row)
        return f"<tr>{cells}</tr>"
    css_class = row_class(row)
    tag = "tr" if not css_class else f'tr class="{css_class}"'
    if css_class:
        colspan = 4 if layout == "disease" else 3
        cells = summary_cells_html(row, colspan)
        return f"<{tag}>{cells}</tr>"
    cells = "".join(f"<td>{html.escape(cell)}</td>" for cell in row)
    return f"<{tag}>{cells}</tr>"


def summary_cells_html(row: list[str], colspan: int) -> str:
    first = summary_label_html(row[0])
    cells = [f'<td colspan="{colspan}">{first}</td>']
    cells.extend(f"<td>{html.escape(cell)}</td>" for cell in row[colspan:])
    return "".join(cells)


def summary_label_html(label: str) -> str:
    escaped = html.escape(label)
    for marker in ("2盒装", "3盒装"):
        if marker in label:
            return escaped.replace(html.escape(marker), f'<span class="summary-emphasis">{html.escape(marker)}</span>')
    return escaped


def is_multi_day_start(rows: list[list[str]], index: int) -> bool:
    if index + 2 >= len(rows):
        return False
    row = rows[index]
    next_row = rows[index + 1]
    summary = rows[index + 2]
    return bool(row[0].strip()) and not next_row[0].strip() and summary[0].strip() == "数据汇总"


def multi_day_block_html(block: list[list[str]]) -> list[str]:
    first, second, summary = block
    first_cells = [
        f'<td rowspan="2">{html.escape(first[0])}</td>',
        f'<td rowspan="2">{html.escape(first[1])}</td>',
    ]
    first_cells.extend(f"<td>{html.escape(cell)}</td>" for cell in first[2:])
    second_cells = [f"<td>{html.escape(cell)}</td>" for cell in second[2:]]
    return [
        f"<tr>{''.join(first_cells)}</tr>",
        f"<tr>{''.join(second_cells)}</tr>",
        f'<tr class="daily-summary">{summary_cells_html(summary, 3)}</tr>',
    ]


def is_disease_day_start(rows: list[list[str]], index: int) -> bool:
    if index + 3 >= len(rows):
        return False
    first = rows[index]
    rest = rows[index + 1:index + 4]
    return bool(first[0].strip()) and all(not row[0].strip() for row in rest)


def disease_day_block_html(block: list[list[str]]) -> list[str]:
    rendered: list[str] = []
    for offset, row in enumerate(block):
        if offset == 0:
            cells = [
                f'<td rowspan="4">{html.escape(row[0])}</td>',
                f'<td rowspan="4">{html.escape(row[1])}</td>',
                f'<td rowspan="4">{html.escape(row[2])}</td>',
            ]
            cells.extend(f"<td>{html.escape(cell)}</td>" for cell in row[3:11])
            cells.extend(f'<td rowspan="4">{html.escape(cell)}</td>' for cell in row[11:14])
        else:
            cells = [f"<td>{html.escape(cell)}</td>" for cell in row[3:11]]
        rendered.append(f"<tr>{''.join(cells)}</tr>")
    return rendered


def row_class(row: list[str]) -> str:
    first = row[0].strip() if row else ""
    if first == "数据汇总":
        return "daily-summary"
    if "数据汇总" in first:
        return "month-summary"
    return ""


def safe_filename(name: str) -> str:
    keep = []
    for char in name:
        if char in '<>:"/\\|?*':
            keep.append("_")
        else:
            keep.append(char)
    return "".join(keep)
