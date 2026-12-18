import uuid
from django.db import models
from apps.employees.models import Employee
from apps.common.models import SoftDeleteModel


class Skill(SoftDeleteModel):
    class Category(models.TextChoices):
        LANGUAGE    = 'language',    'プログラミング言語'
        FRAMEWORK   = 'framework',   'フレームワーク'
        INFRA       = 'infra',       'インフラ'
        MANAGEMENT  = 'management',  'マネジメント'
        LANGUAGE_KI = 'lang_spoken', '語学'
        CERTIFICATE = 'certificate', '資格'
        OTHER       = 'other',       'その他'

    id             = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee       = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='skills')
    skill_name     = models.CharField(max_length=100, verbose_name='スキル名')
    category       = models.CharField(max_length=20, choices=Category.choices)
    level          = models.CharField(max_length=50, blank=True, verbose_name='レベル')
    organizer      = models.CharField(max_length=100, blank=True, verbose_name='主催者・発行機関')
    certified_date = models.DateField(null=True, blank=True, verbose_name='取得日')
    expiry_date    = models.DateField(null=True, blank=True, verbose_name='有効期限')
    note             = models.TextField(blank=True, verbose_name='備考')
    certificate_file = models.FileField(
        upload_to='skills/certificates/%Y/%m/',
        null=True, blank=True,
        verbose_name='認定証ファイル'
    )

    class Meta:
        verbose_name = 'スキル'
        ordering     = ['category', 'skill_name']

    # 「まもなく期限」と表示し始める日数（期限の何日前からか）
    EXPIRING_SOON_DAYS = 90

    @property
    def days_until_expiry(self):
        """有効期限までの残り日数。期限なしは None、マイナスは期限切れ"""
        if not self.expiry_date:
            return None
        import datetime
        return (self.expiry_date - datetime.date.today()).days

    @property
    def expiry_status(self) -> str:
        """
        有効期限の状態を返す。
        none=期限なし / valid=有効 / expiring=まもなく期限（90日以内） / expired=期限切れ
        ※ 有効期限の当日までは有効、翌日から期限切れとして扱う
        """
        days = self.days_until_expiry
        if days is None:
            return 'none'
        if days < 0:
            return 'expired'
        if days <= self.EXPIRING_SOON_DAYS:
            return 'expiring'
        return 'valid'


class SkillExpiryNotice(SoftDeleteModel):
    """
    資格の期限通知を送った記録（送信済みの記録）。

    毎日の定期実行で同じ通知を重複して送らないために使う。
    expiry_date も一緒に記録するので、資格を更新して有効期限が変われば、
    新しい期限に対してまた 90日前・30日前・期限切れ の通知が送られる。
    """
    class Stage(models.TextChoices):
        D90     = 'd90',     '期限90日前'
        D30     = 'd30',     '期限30日前'
        EXPIRED = 'expired', '期限切れ'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    skill       = models.ForeignKey(Skill, on_delete=models.CASCADE, related_name='expiry_notices')
    stage       = models.CharField(max_length=10, choices=Stage.choices, verbose_name='通知の段階')
    expiry_date = models.DateField(verbose_name='通知時点の有効期限')
    sent_at     = models.DateTimeField(auto_now_add=True, verbose_name='送信日時')

    class Meta:
        unique_together = ('skill', 'stage', 'expiry_date')
        verbose_name    = '資格期限の通知記録'
        ordering        = ['-sent_at']
