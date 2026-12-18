import uuid
from django.db import models
from apps.employees.models import Employee
from apps.common.models import SoftDeleteModel


class LeaveBalance(SoftDeleteModel):
    id            = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee      = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='leave_balances')
    fiscal_year   = models.PositiveIntegerField(verbose_name='年度')
    granted_days  = models.DecimalField(max_digits=4, decimal_places=1, default=0, verbose_name='付与日数')
    used_days     = models.DecimalField(max_digits=4, decimal_places=1, default=0, verbose_name='使用日数')
    carried_days  = models.DecimalField(max_digits=4, decimal_places=1, default=0, verbose_name='繰越日数')

    class Meta:
        unique_together = ('employee', 'fiscal_year')
        verbose_name    = '有給残日数'

    @property
    def remaining_days(self):
        return self.granted_days + self.carried_days - self.used_days


class LeaveRequest(SoftDeleteModel):
    class LeaveType(models.TextChoices):
        ANNUAL        = 'annual',        '有給休暇'
        SPECIAL       = 'special',       '特別休暇'
        SICK          = 'sick',          '病気休暇'
        MATERNITY     = 'maternity',     '産休'
        CHILDCARE     = 'childcare',     '育休'
        BEREAVEMENT   = 'bereavement',   '忌引き'

    class Status(models.TextChoices):
        PENDING  = 'pending',  '申請中'
        APPROVED = 'approved', '承認済'
        REJECTED = 'rejected', '却下'
        CANCELLED = 'cancelled', '取消'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee    = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='leave_requests')
    approver    = models.ForeignKey(Employee, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='leave_approvals')
    leave_type  = models.CharField(max_length=20, choices=LeaveType.choices, verbose_name='休暇種別')
    start_date  = models.DateField(verbose_name='開始日')
    end_date    = models.DateField(verbose_name='終了日')
    days        = models.DecimalField(max_digits=4, decimal_places=1, verbose_name='日数')
    reason      = models.TextField(blank=True, verbose_name='理由')
    status      = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    approved_at = models.DateTimeField(null=True, blank=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '休暇申請'
        ordering     = ['-created_at']


class LeaveObligationNotice(SoftDeleteModel):
    """
    「年5日取得」の注意通知を送った記録（送信済みの記録）。

    定期実行（毎日）で同じ通知を何度も送らないために使う。
    同じ社員・同じ年度・同じ段階（stage）の通知は 1 回だけ送る。
    """
    class Stage(models.TextChoices):
        # 期限までの残り日数で段階を分ける（数字が小さいほど緊急）
        D90     = 'd90',     '期限90日前'
        D30     = 'd30',     '期限30日前'
        D7      = 'd7',      '期限7日前'
        OVERDUE = 'overdue', '期限超過'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee    = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='leave_obligation_notices')
    fiscal_year = models.PositiveIntegerField(verbose_name='年度')
    stage       = models.CharField(max_length=10, choices=Stage.choices, verbose_name='通知の段階')
    shortage_days = models.DecimalField(max_digits=4, decimal_places=1, default=0, verbose_name='通知時点の不足日数')
    sent_at     = models.DateTimeField(auto_now_add=True, verbose_name='送信日時')

    class Meta:
        unique_together = ('employee', 'fiscal_year', 'stage')
        verbose_name    = '年5日取得の通知記録'
        ordering        = ['-sent_at']
