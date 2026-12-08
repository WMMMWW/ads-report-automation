from django.db import migrations


ZHENSHUFU_DETAIL_TAGS = [
    "珍疏服-聚好麦-关节",
    "珍疏服-聚好麦-腰椎",
    "珍疏服-聚好麦-颈椎",
    "珍疏服-聚好麦-清水",
    "珍疏服-聚好麦-肩周",
]


def add_zhenshufu_detail_tags(apps, schema_editor):
    report_tag = apps.get_model("collectors", "ReportTag")
    for name in ZHENSHUFU_DETAIL_TAGS:
        report_tag.objects.get_or_create(
            name=name,
            defaults={
                "enabled": True,
                "metric_cost": True,
                "metric_orders": True,
                "metric_gmv": True,
                "metric_wallet_balance": False,
                "metric_refund_gmv": False,
                "metric_recharge": False,
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("collectors", "0002_reporttag_metric_flags"),
    ]

    operations = [
        migrations.RunPython(add_zhenshufu_detail_tags, migrations.RunPython.noop),
    ]
