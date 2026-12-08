from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from django.conf import settings
from openpyxl import Workbook

from .douyin_mall_files import DEFAULT_STORES, STORE_FILE_PREFIXES, download_dir, unzip_password_txt_path
from .feishu_oceanengine_sync import (
    OCEAN_PRODUCTS,
    day_cell_matches,
    find_day_header_row,
    ocean_month_title,
)
from .feishu_sheets import (
    FEISHU_DOCS,
    FeishuError,
    find_sheet_by_title,
    get_values_payload,
    put_values,
    sheet_id,
)


PRODUCT_CONFIG_PATH = Path(settings.BASE_DIR) / "douyin_order_products.json"

# Parse every configured shop by default.  Pu'an is only skipped at runtime
# when its source zip is genuinely absent for the requested run.
PARSER_STORES = tuple(DEFAULT_STORES)
OPTIONAL_MISSING_ZIP_STORES = {"普安"}

# These are the IDs from the original script. The JSON file is the editable
# source of truth, so new product IDs can be added without changing Python.
DEFAULT_PRODUCT_CONFIG: dict[str, dict[str, Any]] = {
    "熊宝堂": {
        "product_name": "熊宝堂",
        "product_ids": [
            "3650408455556189679", "3650408416725356526", "3650408380302009853",
            "3729970170156941483", "3744837188924343211", "3744835219639894463",
            "3744837049371459886", "3650393489776203230", "3746184481275510914",
            "3746483825488822301", "3746183994014826813", "3699926223342928120",
            "3766189680903717771", "3767868832903987373", "3767868914466423047",
            "3767869461990867303", "3767869992368996407", "3767869210701726161",
            "3767869520132309002", "3771590529356267914", "3771582087732265016",
            "3771579115463901682", "3753967758732296617", "3785878721555202083",
            "3788281375644320225", "3785879209159819604", "3785879456053330729",
            "3769909779837878662", "3769909311585779904",
            "3771583060492025904", "3769909979394474120", "3771582534190760323",
            "3771582495754158116", "3785878970713637378", "3785879458251145475",
            "3788276324855054493", "3788275826680791310", "3788275607444521281",
            "3785126589096919150", "3785125916976481174", "3785125487454585224",
            "3785124866924086003", "3785879535535391722", "3785879960586158928",
            "3785878844028879923", "3785879140423565762", "3785878859103208113",
            "3650408343920600827", "3744312663686119640", "3729977568321995173",
            "3687305719641669679", "3745223207490289751", "3687314618956513486",
            "3771590851495592109", "3753967518314791286", "3699926311465254926",
            "3699926077213376564", "3753968080880009492", "3699925772346196421",
            "3766202698974757273", "3699925871197553004", "3766202898850120096",
        ],
    },
    "北国熊宝": {
        "product_name": "北国熊宝",
        "product_ids": [
            "3826311941090050343", "3826310629011096016", "3827800117017182677",
            "3829254775388635583", "3827801100573081683", "3826321188020420985",
        ],
    },
    "龙牙2粒": {
        "product_name": "龙牙2粒",
        "product_ids": [
            "3790099136875987229", "3790096059439645115", "3790130067066192361",
            "3790887076409507993", "3790884819647463813", "3791987485869998572",
            "3790878441411313745", "3790876643950723525", "3781005797664882987",
            "3781005451978735834", "3781003532254183638",
        ],
    },
}

# The original script assigned the owner by ID group rather than reading it
# from the export. Keep that behavior in the generated detailed workbook.
DEFAULT_OWNER_BY_ID: dict[str, dict[str, str]] = {
    "熊宝堂": {
        product_id: "起起"
        for product_id in DEFAULT_PRODUCT_CONFIG["熊宝堂"]["product_ids"]
    },
    "北国熊宝": {
        **{
            product_id: "甄荣锐"
            for product_id in DEFAULT_PRODUCT_CONFIG["北国熊宝"]["product_ids"][:3]
        },
        **{
            product_id: "蓝立志"
            for product_id in DEFAULT_PRODUCT_CONFIG["北国熊宝"]["product_ids"][3:]
        },
    },
    "龙牙2粒": {
        **{
            product_id: "蓝立志"
            for product_id in DEFAULT_PRODUCT_CONFIG["龙牙2粒"]["product_ids"][:8]
        },
        **{
            product_id: "甄荣锐"
            for product_id in DEFAULT_PRODUCT_CONFIG["龙牙2粒"]["product_ids"][8:]
        },
    },
}

for _product, _owners in DEFAULT_OWNER_BY_ID.items():
    DEFAULT_PRODUCT_CONFIG[_product]["owner_by_id"] = _owners


class DouyinOrderParserError(RuntimeError):
    pass


def _copy_config(config: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        name: {
            "product_name": str(item.get("product_name") or name),
            "product_ids": [str(value).strip() for value in item.get("product_ids", []) if str(value).strip()],
            "owner_by_id": {
                str(product_id).strip(): str(owner).strip()
                for product_id, owner in (item.get("owner_by_id") or {}).items()
                if str(product_id).strip() and str(owner).strip()
            },
        }
        for name, item in config.items()
    }


def load_product_config() -> dict[str, dict[str, Any]]:
    if not PRODUCT_CONFIG_PATH.exists():
        save_product_config(DEFAULT_PRODUCT_CONFIG)
        return _copy_config(DEFAULT_PRODUCT_CONFIG)
    try:
        data = json.loads(PRODUCT_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DouyinOrderParserError(f"商品 ID 配置文件无法读取：{PRODUCT_CONFIG_PATH}") from exc
    if not isinstance(data, dict):
        raise DouyinOrderParserError("商品 ID 配置必须是 JSON 对象。")
    normalized = _copy_config(data)
    for name in DEFAULT_PRODUCT_CONFIG:
        default_item = _copy_config(DEFAULT_PRODUCT_CONFIG)[name]
        normalized.setdefault(name, default_item)
        normalized[name]["owner_by_id"] = {
            **default_item.get("owner_by_id", {}),
            **normalized[name].get("owner_by_id", {}),
        }
    return normalized


def save_product_config(config: dict[str, dict[str, Any]]) -> Path:
    normalized = _copy_config(config)
    if set(normalized) != set(DEFAULT_PRODUCT_CONFIG):
        raise DouyinOrderParserError("商品配置必须保留熊宝堂、北国熊宝、龙牙2粒三个产品。")
    for product, item in normalized.items():
        if not item["product_ids"]:
            raise DouyinOrderParserError(f"{product} 至少需要一个商品 ID。")
        invalid = [value for value in item["product_ids"] if not value.isdigit()]
        if invalid:
            raise DouyinOrderParserError(f"{product} 存在非数字商品 ID：{', '.join(invalid[:3])}")
        missing_owner = [
            value for value in item["product_ids"] if not item.get("owner_by_id", {}).get(value)
        ]
        if missing_owner:
            raise DouyinOrderParserError(
                f"{product} 有商品 ID 没有投放人：{', '.join(missing_owner[:3])}；"
                "请按 商品ID=投放人 格式补充。"
            )
    PRODUCT_CONFIG_PATH.write_text(
        json.dumps(normalized, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return PRODUCT_CONFIG_PATH


def config_from_post(post: Any) -> dict[str, dict[str, Any]]:
    current = load_product_config()
    result = {}
    for product in DEFAULT_PRODUCT_CONFIG:
        raw = post.get(f"ids_{product}", "")
        ids = [line.strip() for line in str(raw).replace(",", "\n").splitlines() if line.strip()]
        owners = {}
        for line in str(post.get(f"owners_{product}", "")).splitlines():
            line = line.strip()
            if not line:
                continue
            if "=" not in line:
                raise DouyinOrderParserError(f"{product} 的投放人映射格式错误：{line}")
            product_id, owner = [part.strip() for part in line.split("=", 1)]
            if product_id and owner:
                owners[product_id] = owner
        owners = {
            product_id: owners.get(product_id, current[product].get("owner_by_id", {}).get(product_id, ""))
            for product_id in ids
            if owners.get(product_id) or current[product].get("owner_by_id", {}).get(product_id)
        }
        result[product] = {"product_name": product, "product_ids": ids, "owner_by_id": owners}
    return result


def _password_entries() -> dict[str, dict[str, str]]:
    path = unzip_password_txt_path()
    if not path.exists():
        raise DouyinOrderParserError(f"未找到解压码文件：{path}")
    entries: dict[str, dict[str, str]] = {}
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) >= 3 and parts[0].strip():
            entries[parts[0].strip()] = {
                "password": parts[1].strip(),
                "updated_at": parts[2].strip(),
                "file": parts[3].strip() if len(parts) > 3 else "",
            }
    return entries


def _decimal(value: Any) -> Decimal:
    text = str(value or "").strip().replace(",", "")
    if not text:
        return Decimal("0")
    try:
        return Decimal(text)
    except InvalidOperation:
        return Decimal("0")


def _clean_id(value: Any) -> str:
    text = str(value or "").strip()
    if "\t" in text:
        pieces = [piece.strip() for piece in text.split("\t") if piece.strip()]
        return pieces[-1] if pieces else ""
    return text


def _owner_for(config: dict[str, dict[str, Any]], product: str, product_id: str) -> str:
    return config.get(product, {}).get("owner_by_id", {}).get(product_id, "")


def _payment_day(value: Any) -> date | None:
    text = str(value or "").strip()
    if not text or text.lower() == "nan":
        return None
    try:
        return datetime.fromisoformat(text.replace("/", "-")).date()
    except ValueError:
        return None


def _read_csv_rows(zip_path: Path, password: str) -> tuple[list[dict[str, str]], Path]:
    try:
        with zipfile.ZipFile(zip_path) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
            if not names:
                raise DouyinOrderParserError(f"压缩包为空：{zip_path.name}")
            member_name = names[0]
            raw = archive.read(member_name, pwd=password.encode("utf-8"))
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
        raise DouyinOrderParserError(f"无法解压 {zip_path.name}：{exc}") from exc
    extracted_path = download_dir() / Path(member_name).name
    try:
        extracted_path.write_bytes(raw)
    except OSError as exc:
        raise DouyinOrderParserError(f"解压文件无法保存：{extracted_path}") from exc
    text = raw.decode("utf-8-sig", errors="replace")
    return list(csv.DictReader(io.StringIO(text))), extracted_path


def _write_detail_workbook(detail_rows: list[dict[str, Any]], target_day: date) -> Path:
    """Keep the detailed summary generated by the original standalone script."""
    output_path = download_dir() / f"{target_day:%Y%m%d}_千川订单详细.xlsx"
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "千川订单详细"
    headers = ["商品id", "投放人", "产品", "订单数", "订单金额", "退货数", "退货金额", "退货率"]
    worksheet.append(headers)
    for row in detail_rows:
        worksheet.append([
            row["product_id"],
            row.get("owner", ""),
            row["product"],
            row["orders"],
            float(row["gmv"]),
            row["refund_count"],
            float(row["refund_gmv"]),
            float(row["refund_rate"]),
        ])
    for cell in worksheet[1]:
        cell.font = cell.font.copy(bold=True)
    for row in worksheet.iter_rows(min_row=2, min_col=8, max_col=8):
        row[0].number_format = "0.00%"
    for column in worksheet.columns:
        width = min(max(max(len(str(cell.value or "")) for cell in column) + 2, 10), 24)
        worksheet.column_dimensions[column[0].column_letter].width = width
    workbook.save(output_path)
    return output_path


def _source_checks(target_day: date) -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    today = date.today()
    passwords = _password_entries()
    checks = []
    for store in PARSER_STORES:
        prefix = STORE_FILE_PREFIXES.get(store, "")
        zip_path = download_dir() / f"{prefix}.zip"
        entry = passwords.get(store, {})
        errors: list[str] = []
        if not zip_path.exists():
            errors.append("缺少压缩包")
        elif datetime.fromtimestamp(zip_path.stat().st_mtime).date() != today:
            errors.append("压缩包不是今天下载")
        if not entry.get("password"):
            errors.append("缺少解压码")
        else:
            try:
                password_day = datetime.fromisoformat(entry["updated_at"]).date()
                if password_day != today:
                    errors.append("解压码不是今天获取")
            except ValueError:
                errors.append("解压码时间无法识别")
        checks.append({
            "store": store,
            "zip": str(zip_path),
            "zip_name": zip_path.name,
            "target_day": target_day.isoformat(),
            "ok": not errors,
            "errors": errors,
        })
    return checks, passwords


def parse_douyin_orders(
    target_day: date | None = None,
    *,
    skip_stores: set[str] | None = None,
) -> dict[str, Any]:
    target_day = target_day or (date.today() - timedelta(days=1))
    config = load_product_config()
    checks, passwords = _source_checks(target_day)
    requested_skips = {
        str(store).strip()
        for store in (skip_stores or set())
        if str(store).strip()
    }
    active_stores: list[str] = []
    skipped_stores: list[dict[str, str]] = []
    for item in checks:
        if item["store"] in requested_skips:
            item["skipped"] = True
            item["skip_reason"] = "本次手动跳过"
            skipped_stores.append({"store": item["store"], "reason": item["skip_reason"]})
            continue
        if (
            (item["store"] in OPTIONAL_MISSING_ZIP_STORES
             or any(item["store"].startswith(store) for store in OPTIONAL_MISSING_ZIP_STORES))
            and "缺少压缩包" in item["errors"]
        ):
            item["skipped"] = True
            item["skip_reason"] = "当天没有压缩包"
            skipped_stores.append({"store": item["store"], "reason": item["skip_reason"]})
            continue
        active_stores.append(item["store"])

    if any(not item["ok"] for item in checks if not item.get("skipped")):
        details = "；".join(
            f"{item['store']}：{', '.join(item['errors'])}"
            for item in checks
            if not item.get("ok") and not item.get("skipped")
        )
        raise DouyinOrderParserError(f"源文件检查未通过，未解析：{details}")

    id_to_product = {
        product_id: product
        for product, item in config.items()
        for product_id in item["product_ids"]
    }
    stats = {
        product: {"orders": Decimal("0"), "gmv": Decimal("0"), "refund_count": Decimal("0"), "refund_gmv": Decimal("0")}
        for product in config
    }
    unmatched_ids: set[str] = set()
    detail: dict[tuple[str, str], dict[str, Any]] = {}
    extracted_files: list[str] = []
    source_rows = 0
    matched_rows = 0
    for store in active_stores:
        prefix = STORE_FILE_PREFIXES[store]
        zip_path = download_dir() / f"{prefix}.zip"
        rows, extracted_path = _read_csv_rows(zip_path, passwords[store]["password"])
        extracted_files.append(str(extracted_path))
        for row in rows:
            if _payment_day(row.get("支付完成时间")) != target_day:
                continue
            source_rows += 1
            product_id = _clean_id(row.get("商品ID"))
            product = id_to_product.get(product_id)
            if not product:
                if product_id:
                    unmatched_ids.add(product_id)
                continue
            matched_rows += 1
            amount = _decimal(row.get("订单应付金额")) + _decimal(row.get("平台实际承担优惠金额"))
            stats[product]["orders"] += Decimal("1")
            stats[product]["gmv"] += amount
            detail_key = (product_id, product)
            detail_row = detail.setdefault(
                detail_key,
                {
                    "product_id": product_id,
                    "owner": _owner_for(config, product, product_id),
                    "product": product,
                    "orders": 0,
                    "gmv": Decimal("0"),
                    "refund_count": 0,
                    "refund_gmv": Decimal("0"),
                },
            )
            detail_row["orders"] += 1
            detail_row["gmv"] += amount
            if str(row.get("订单状态") or "").strip() == "已关闭":
                stats[product]["refund_count"] += Decimal("1")
                stats[product]["refund_gmv"] += amount
                detail_row["refund_count"] += 1
                detail_row["refund_gmv"] += amount

    detail_rows = []
    for row in sorted(detail.values(), key=lambda item: (item["product"], item["product_id"])):
        if not row["orders"]:
            continue
        row["refund_rate"] = (
            row["refund_count"] / row["orders"] if row["orders"] else Decimal("0")
        )
        detail_rows.append(row)
    detail_path = _write_detail_workbook(detail_rows, target_day)

    return {
        "target_day": target_day.isoformat(),
        "download_dir": str(download_dir()),
        "extracted_files": extracted_files,
        "detail_workbook": str(detail_path),
        "checks": checks,
        "skipped_stores": skipped_stores,
        "source_rows": source_rows,
        "matched_rows": matched_rows,
        "unmatched_ids": sorted(unmatched_ids),
        "details": [
            {
                **row,
                "gmv": float(row["gmv"].quantize(Decimal("0.01"))),
                "refund_gmv": float(row["refund_gmv"].quantize(Decimal("0.01"))),
                "refund_rate": float(_decimal(row["refund_rate"]).quantize(Decimal("0.0001"))),
            }
            for row in detail_rows
        ],
        "products": {
            product: {key: float(value.quantize(Decimal("0.01"))) for key, value in values.items()}
            for product, values in stats.items()
        },
    }


def _number(value: Any) -> Decimal:
    return _decimal(value)


def compare_and_sync_douyin_orders(
    target_day: date | None = None,
    *,
    write_to_feishu: bool = True,
    skip_stores: set[str] | None = None,
) -> dict[str, Any]:
    parsed = parse_douyin_orders(target_day, skip_stores=skip_stores)
    day = date.fromisoformat(parsed["target_day"])
    doc = FEISHU_DOCS["巨量"]
    sheet = find_sheet_by_title(doc, ocean_month_title(day))
    if not sheet:
        raise FeishuError(f"未找到巨量工作表：{ocean_month_title(day)}")
    target_sheet_id = sheet_id(sheet)
    header_row = find_day_header_row(doc, target_sheet_id, day)
    if not header_row:
        raise FeishuError(f"巨量表中未找到日期：{day.month}月{day.day}日")
    payload = get_values_payload(
        doc,
        f"{target_sheet_id}!A{header_row}:P{header_row + len(OCEAN_PRODUCTS) + 1}",
        value_render_option="ToString",
        datetime_render_option="FormattedString",
    )
    rows = ((payload.get("data") or {}).get("valueRange") or {}).get("values") or []
    existing: dict[str, tuple[int, dict[str, float]]] = {}
    for offset, row in enumerate(rows[1:1 + len(OCEAN_PRODUCTS)], start=1):
        product = str(row[1]).strip() if len(row) > 1 and row[1] is not None else ""
        if not product:
            continue
        existing[product] = (
            header_row + offset,
            {
                "orders": float(_number(row[6] if len(row) > 6 else 0)),
                "gmv": float(_number(row[8] if len(row) > 8 else 0)),
                "refund_count": float(_number(row[12] if len(row) > 12 else 0)),
                "refund_gmv": float(_number(row[13] if len(row) > 13 else 0)),
            },
        )

    comparison = []
    written = []
    for product, parsed_values in parsed["products"].items():
        row_number, old_values = existing.get(product, (0, {key: 0.0 for key in parsed_values}))
        differences = {
            key: round(parsed_values[key] - old_values.get(key, 0.0), 2)
            for key in parsed_values
        }
        same = all(abs(value) < 0.005 for value in differences.values())
        comparison.append({
            "product": product,
            "row": row_number,
            "douyin": parsed_values,
            "oceanengine": old_values,
            "differences": differences,
            "same": same,
        })
        if write_to_feishu and row_number:
            put_values(doc, f"{target_sheet_id}!G{row_number}:G{row_number}", [[parsed_values["orders"]]])
            put_values(doc, f"{target_sheet_id}!I{row_number}:I{row_number}", [[parsed_values["gmv"]]])
            put_values(doc, f"{target_sheet_id}!M{row_number}:M{row_number}", [[parsed_values["refund_count"]]])
            put_values(doc, f"{target_sheet_id}!N{row_number}:N{row_number}", [[parsed_values["refund_gmv"]]])
            written.append({"product": product, "row": row_number})

    return {
        **parsed,
        "feishu": {
            "doc": doc.name,
            "sheet_id": target_sheet_id,
            "sheet_title": ocean_month_title(day),
            "header_row": header_row,
            "comparison": comparison,
            "written": written,
        },
    }
