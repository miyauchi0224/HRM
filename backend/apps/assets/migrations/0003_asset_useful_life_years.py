# 資産に「耐用年数」を追加（経営管理の減価償却計算で使用）

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('assets', '0002_softdelete_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='asset',
            name='useful_life_years',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='耐用年数（年）'),
        ),
    ]
