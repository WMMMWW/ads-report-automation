from django.db import migrations


def remove_guiyuan_tags(apps, schema_editor):
    ReportTag = apps.get_model("collectors", "ReportTag")
    ReportTag.objects.filter(name__in=("桂圆", "桂圆-聚好麦-169")).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("collectors", "0005_add_wuji_baifengwan_tag"),
    ]

    operations = [
        migrations.RunPython(remove_guiyuan_tags, migrations.RunPython.noop),
    ]
