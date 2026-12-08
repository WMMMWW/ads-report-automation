from django.db import migrations, models


DEFAULT_METRICS = {
    "瑞隆安": {},
    "百年尚氏": {"metric_recharge": True},
    "曹清华": {},
    "珍疏服-聚好麦2贴-": {},
    "沙棘": {"metric_recharge": True},
    "桂圆": {
        "metric_wallet_balance": True,
        "metric_refund_gmv": True,
        "metric_recharge": True,
    },
    "荣发": {
        "metric_refund_gmv": True,
        "metric_recharge": True,
    },
}


def set_default_metrics(apps, schema_editor):
    report_tag = apps.get_model("collectors", "ReportTag")
    for tag in report_tag.objects.all():
        values = {
            "metric_cost": True,
            "metric_orders": True,
            "metric_gmv": True,
            "metric_wallet_balance": False,
            "metric_refund_gmv": False,
            "metric_recharge": False,
        }
        values.update(DEFAULT_METRICS.get(tag.name, {}))
        for field, value in values.items():
            setattr(tag, field, value)
        tag.save(update_fields=list(values.keys()))


class Migration(migrations.Migration):
    dependencies = [
        ("collectors", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="reporttag",
            name="metric_cost",
            field=models.BooleanField(default=True, verbose_name="消耗"),
        ),
        migrations.AddField(
            model_name="reporttag",
            name="metric_orders",
            field=models.BooleanField(default=True, verbose_name="订单"),
        ),
        migrations.AddField(
            model_name="reporttag",
            name="metric_gmv",
            field=models.BooleanField(default=True, verbose_name="GMV"),
        ),
        migrations.AddField(
            model_name="reporttag",
            name="metric_wallet_balance",
            field=models.BooleanField(default=False, verbose_name="钱包余额"),
        ),
        migrations.AddField(
            model_name="reporttag",
            name="metric_refund_gmv",
            field=models.BooleanField(default=False, verbose_name="退货 GMV"),
        ),
        migrations.AddField(
            model_name="reporttag",
            name="metric_recharge",
            field=models.BooleanField(default=False, verbose_name="充值"),
        ),
        migrations.RunPython(set_default_metrics, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="reporttag",
            name="sort_order",
        ),
        migrations.AlterModelOptions(
            name="reporttag",
            options={
                "ordering": ["id"],
                "verbose_name": "报表标签",
                "verbose_name_plural": "报表标签",
            },
        ),
    ]
