"""
finance/models.py
=================
経営管理（PL・BS）用のモデル。

- FinanceEntry : 売上や費用などの「取引」1件。PL（損益計算書）の元データ。
- BalanceItem  : 現金預金・借入金などの「月末残高」。BS（貸借対照表）の元データ。

経費申請・給与明細・資産台帳は既存アプリのデータを集計時に自動で取り込むため、
ここに二重登録する必要はない（services.py 参照）。
"""
import uuid
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from apps.common.models import SoftDeleteModel


class FinanceEntry(SoftDeleteModel):
    """売上・費用などの取引（PLの元データ）"""

    class Category(models.TextChoices):
        SALES          = 'sales',          '売上高'
        COGS           = 'cogs',           '売上原価'
        SGA            = 'sga',            '販売費及び一般管理費'
        NON_OP_INCOME  = 'non_op_income',  '営業外収益'
        NON_OP_EXPENSE = 'non_op_expense', '営業外費用'
        EXTRA_INCOME   = 'extra_income',   '特別利益'
        EXTRA_LOSS     = 'extra_loss',     '特別損失'
        TAX            = 'tax',            '法人税等'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    date         = models.DateField(verbose_name='計上日')
    category     = models.CharField(max_length=20, choices=Category.choices, verbose_name='区分')
    subject      = models.CharField(max_length=100, verbose_name='科目名')   # 例: 地代家賃、外注費
    amount       = models.PositiveBigIntegerField(verbose_name='金額（円）')
    counterparty = models.CharField(max_length=200, blank=True, verbose_name='取引先')
    description  = models.TextField(blank=True, verbose_name='摘要')
    created_by   = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                     null=True, blank=True, related_name='finance_entries',
                                     verbose_name='登録者')
    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '取引（売上・費用）'
        ordering     = ['-date', '-created_at']

    def __str__(self):
        return f'{self.date} {self.get_category_display()} {self.subject} ¥{self.amount}'


class BalanceItem(SoftDeleteModel):
    """
    月末時点の残高（BSの元データ）

    例: 2026年4月末の「現金預金」が 5,000,000円。
    入力した残高は、次に同じ名称の残高を入力するまで翌月以降に繰り越される。
    """

    class Category(models.TextChoices):
        CURRENT_ASSET     = 'current_asset',     '流動資産'
        FIXED_ASSET       = 'fixed_asset',       '固定資産'
        CURRENT_LIABILITY = 'current_liability', '流動負債'
        FIXED_LIABILITY   = 'fixed_liability',   '固定負債'
        CAPITAL           = 'capital',           '資本金等'

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    year       = models.PositiveIntegerField(verbose_name='年')
    month      = models.PositiveIntegerField(
        verbose_name='月', validators=[MinValueValidator(1), MaxValueValidator(12)])
    category   = models.CharField(max_length=20, choices=Category.choices, verbose_name='区分')
    name       = models.CharField(max_length=100, verbose_name='名称')        # 例: 現金預金、売掛金
    amount     = models.PositiveBigIntegerField(verbose_name='残高（円）')
    note       = models.TextField(blank=True, verbose_name='備考')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='balance_items',
                                   verbose_name='登録者')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '残高（BS）'
        ordering     = ['-year', '-month', 'category', 'name']

    def __str__(self):
        return f'{self.year}年{self.month}月末 {self.name} ¥{self.amount}'
