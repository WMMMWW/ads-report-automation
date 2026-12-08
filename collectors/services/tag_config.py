from __future__ import annotations

METRIC_KEYS = (
    "cost",
    "orders",
    "gmv",
    "wallet_balance",
    "refund_gmv",
    "recharge",
)

METRIC_FIELD_MAP = {
    "cost": "metric_cost",
    "orders": "metric_orders",
    "gmv": "metric_gmv",
    "wallet_balance": "metric_wallet_balance",
    "refund_gmv": "metric_refund_gmv",
    "recharge": "metric_recharge",
}

ZHENSHUFU_DETAIL_TAGS = [
    "珍疏服-聚好麦2贴-",
    "珍疏服-聚好麦-关节",
    "珍疏服-聚好麦-腰椎",
    "珍疏服-聚好麦-颈椎",
    "珍疏服-聚好麦-清水",
    "珍疏服-聚好麦-肩周",
]

WUJI_BAIFENGWAN_TAG = "乌鸡白凤丸"
CID_PRODUCT_TAGS = ("肠胃宁", "咽炎片", "天麻胶囊", "调经膏", "葡萄糖酸钙")

DEFAULT_TAGS = ["瑞隆安", "百年尚氏", "荣发", *CID_PRODUCT_TAGS]
DEFAULT_EXCLUDED_TAGS = {
    "曹清华",
    "沙棘",
    WUJI_BAIFENGWAN_TAG,
    *ZHENSHUFU_DETAIL_TAGS,
}

DEFAULT_METRIC_OPTIONS = {
    tag: {
        "cost": True,
        "orders": True,
        "gmv": True,
        "wallet_balance": False,
        "refund_gmv": False,
        "recharge": False,
    }
    for tag in DEFAULT_TAGS
}
DEFAULT_METRIC_OPTIONS["百年尚氏"].update({
    "recharge": True,
})
DEFAULT_METRIC_OPTIONS["荣发"].update({
    "wallet_balance": True,
    "refund_gmv": True,
    "recharge": True,
})
DEFAULT_METRIC_OPTIONS[WUJI_BAIFENGWAN_TAG] = {
    "cost": True,
    "orders": True,
    "gmv": True,
    "wallet_balance": False,
    "refund_gmv": True,
    "recharge": False,
}
for _cid_tag in CID_PRODUCT_TAGS:
    DEFAULT_METRIC_OPTIONS[_cid_tag] = {
        "cost": True,
        # These values come from the CID 拼多多全店订单接口, while cost
        # still comes from the Tencent Ads report.
        "orders": True,
        "gmv": True,
        "wallet_balance": False,
        "refund_gmv": True,
        "recharge": False,
    }


def configured_report_tags(enabled_only: bool = True) -> list[str]:
    try:
        from collectors.models import ReportTag

        queryset = ReportTag.objects.all()
        if enabled_only:
            queryset = queryset.filter(enabled=True)
        tags = list(queryset.order_by("id").values_list("name", flat=True))
    except Exception:
        return list(DEFAULT_TAGS)

    tags = [tag for tag in tags if tag not in DEFAULT_EXCLUDED_TAGS]
    for cid_tag in CID_PRODUCT_TAGS:
        if cid_tag not in tags:
            tags.append(cid_tag)
    return tags or list(DEFAULT_TAGS)


def default_metric_options_for(name: str) -> dict[str, bool]:
    return dict(DEFAULT_METRIC_OPTIONS.get(name, {
        "cost": True,
        "orders": True,
        "gmv": True,
        "wallet_balance": False,
        "refund_gmv": False,
        "recharge": False,
    }))


def configured_report_tag_options(enabled_only: bool = True) -> dict[str, dict[str, bool]]:
    try:
        from collectors.models import ReportTag

        queryset = ReportTag.objects.all()
        if enabled_only:
            queryset = queryset.filter(enabled=True)
        result = {}
        for tag in queryset.order_by("id"):
            result[tag.name] = {
                key: bool(getattr(tag, field))
                for key, field in METRIC_FIELD_MAP.items()
            }
    except Exception:
        return {name: default_metric_options_for(name) for name in DEFAULT_TAGS}

    if not result:
        return {name: default_metric_options_for(name) for name in DEFAULT_TAGS}
    if "百年尚氏" in result:
        result["百年尚氏"]["recharge"] = True
    if "荣发" in result:
        result["荣发"]["wallet_balance"] = True
        result["荣发"]["refund_gmv"] = True
        result["荣发"]["recharge"] = True
    for tag in CID_PRODUCT_TAGS:
        if tag in result:
            result[tag] = default_metric_options_for(tag)
    return result
