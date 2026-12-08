from django.db import migrations


TAG_NAME = "乌鸡白凤丸"


def add_tag(apps, schema_editor):
    ReportTag = apps.get_model("collectors", "ReportTag")
    defaults = {
        "enabled": True,
        "metric_cost": True,
        "metric_orders": True,
        "metric_gmv": True,
        "metric_wallet_balance": False,
        "metric_refund_gmv": True,
        "metric_recharge": False,
    }
    ReportTag.objects.update_or_create(name=TAG_NAME, defaults=defaults)


def remove_tag(apps, schema_editor):
    ReportTag = apps.get_model("collectors", "ReportTag")
    ReportTag.objects.filter(name=TAG_NAME).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("collectors", "0004_add_guiyuan_2box_tag"),
    ]

    operations = [
        migrations.RunPython(add_tag, remove_tag),
    ]
