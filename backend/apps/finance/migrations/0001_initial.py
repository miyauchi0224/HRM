# finance アプリの初期マイグレーション（取引・残高テーブルの作成）

import uuid
import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='FinanceEntry',
            fields=[
                ('is_deleted', models.BooleanField(db_index=True, default=False, verbose_name='削除済み')),
                ('deleted_at', models.DateTimeField(blank=True, null=True, verbose_name='削除日時')),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('date', models.DateField(verbose_name='計上日')),
                ('category', models.CharField(
                    choices=[
                        ('sales', '売上高'), ('cogs', '売上原価'), ('sga', '販売費及び一般管理費'),
                        ('non_op_income', '営業外収益'), ('non_op_expense', '営業外費用'),
                        ('extra_income', '特別利益'), ('extra_loss', '特別損失'), ('tax', '法人税等'),
                    ],
                    max_length=20, verbose_name='区分')),
                ('subject', models.CharField(max_length=100, verbose_name='科目名')),
                ('amount', models.PositiveBigIntegerField(verbose_name='金額（円）')),
                ('counterparty', models.CharField(blank=True, max_length=200, verbose_name='取引先')),
                ('description', models.TextField(blank=True, verbose_name='摘要')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('created_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='finance_entries', to=settings.AUTH_USER_MODEL, verbose_name='登録者')),
                ('deleted_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='削除者')),
            ],
            options={
                'verbose_name': '取引（売上・費用）',
                'ordering': ['-date', '-created_at'],
            },
        ),
        migrations.CreateModel(
            name='BalanceItem',
            fields=[
                ('is_deleted', models.BooleanField(db_index=True, default=False, verbose_name='削除済み')),
                ('deleted_at', models.DateTimeField(blank=True, null=True, verbose_name='削除日時')),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('year', models.PositiveIntegerField(verbose_name='年')),
                ('month', models.PositiveIntegerField(
                    validators=[
                        django.core.validators.MinValueValidator(1),
                        django.core.validators.MaxValueValidator(12),
                    ],
                    verbose_name='月')),
                ('category', models.CharField(
                    choices=[
                        ('current_asset', '流動資産'), ('fixed_asset', '固定資産'),
                        ('current_liability', '流動負債'), ('fixed_liability', '固定負債'),
                        ('capital', '資本金等'),
                    ],
                    max_length=20, verbose_name='区分')),
                ('name', models.CharField(max_length=100, verbose_name='名称')),
                ('amount', models.PositiveBigIntegerField(verbose_name='残高（円）')),
                ('note', models.TextField(blank=True, verbose_name='備考')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('created_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='balance_items', to=settings.AUTH_USER_MODEL, verbose_name='登録者')),
                ('deleted_by', models.ForeignKey(
                    blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                    related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='削除者')),
            ],
            options={
                'verbose_name': '残高（BS）',
                'ordering': ['-year', '-month', 'category', 'name'],
            },
        ),
    ]
