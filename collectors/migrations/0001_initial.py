# Generated manually for the local automation project.

from django.db import migrations, models


DEFAULT_TAG_ROWS = [
    ("瑞隆安", 10),
    ("百年尚氏", 20),
    ("曹清华", 30),
    ("珍疏服-聚好麦2贴-", 40),
    ("沙棘", 50),
    ("桂圆", 60),
    ("荣发", 70),
]


def seed_default_tags(apps, schema_editor):
    report_tag = apps.get_model("collectors", "ReportTag")
    for name, sort_order in DEFAULT_TAG_ROWS:
        report_tag.objects.get_or_create(
            name=name,
            defaults={
                "sort_order": sort_order,
                "enabled": True,
            },
        )


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="ReportTag",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100, unique=True, verbose_name="标签名称")),
                ("sort_order", models.PositiveIntegerField(default=100, verbose_name="排序")),
                ("enabled", models.BooleanField(default=True, verbose_name="启用")),
                ("note", models.CharField(blank=True, max_length=255, verbose_name="备注")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="创建时间")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="更新时间")),
            ],
            options={
                "verbose_name": "报表标签",
                "verbose_name_plural": "报表标签",
                "ordering": ["sort_order", "id"],
            },
        ),
        migrations.RunPython(seed_default_tags, migrations.RunPython.noop),
    ]
