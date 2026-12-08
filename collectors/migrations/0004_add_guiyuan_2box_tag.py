from django.db import migrations


def add_guiyuan_2box_tag(apps, schema_editor):
    report_tag = apps.get_model("collectors", "ReportTag")
    report_tag.objects.get_or_create(
        name="桂圆-聚好麦-169",
        defaults={
            "enabled": True,
            "metric_cost": True,
            "metric_orders": True,
            "metric_gmv": True,
            "metric_wallet_balance": False,
            "metric_refund_gmv": True,
            "metric_recharge": False,
        },
    )


class Migration(migrations.Migration):
    dependencies = [
        ("collectors", "0003_add_zhenshufu_detail_tags"),
    ]

    operations = [
        migrations.RunPython(add_guiyuan_2box_tag, migrations.RunPython.noop),
    ]
