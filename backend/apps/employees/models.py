import uuid
from django.db import models
from apps.accounts.models import User
from apps.common.models import SoftDeleteModel


class Employee(SoftDeleteModel):
    class Gender(models.TextChoices):
        MALE   = 'male',   '男性'
        FEMALE = 'female', '女性'
        OTHER  = 'other',  'その他'

    class EmploymentType(models.TextChoices):
        FULL_TIME  = 'full_time',  '正社員'
        PART_TIME  = 'part_time',  'パート'
        CONTRACT   = 'contract',   '契約社員'
        DISPATCH   = 'dispatch',   '派遣社員'

    id                = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user              = models.OneToOneField(User, on_delete=models.CASCADE, related_name='employee')
    employee_number   = models.CharField(max_length=20, unique=True, verbose_name='社員番号')
    last_name         = models.CharField(max_length=50, verbose_name='姓')
    first_name        = models.CharField(max_length=50, blank=True, verbose_name='名')
    last_name_kana    = models.CharField(max_length=50, blank=True, verbose_name='姓（カナ）')
    first_name_kana   = models.CharField(max_length=50, blank=True, verbose_name='名（カナ）')
    birth_date        = models.DateField(null=True, blank=True, verbose_name='生年月日')
    gender            = models.CharField(max_length=10, choices=Gender.choices, null=True, blank=True, verbose_name='性別')
    hire_date         = models.DateField(null=True, blank=True, verbose_name='入社日')
    retire_date       = models.DateField(null=True, blank=True, verbose_name='退職日')
    department        = models.CharField(max_length=100, verbose_name='部署')
    position          = models.CharField(max_length=100, verbose_name='役職')
    grade             = models.PositiveIntegerField(default=1, verbose_name='等級')
    employment_type   = models.CharField(max_length=20, choices=EmploymentType.choices, default=EmploymentType.FULL_TIME)
    phone             = models.CharField(max_length=20, blank=True, verbose_name='電話番号')
    personal_email    = models.EmailField(blank=True, verbose_name='個人メール')
    # 住所
    zip_code          = models.CharField(max_length=10, blank=True, verbose_name='郵便番号')
    address           = models.CharField(max_length=200, blank=True, verbose_name='住所')
    nearest_station   = models.CharField(max_length=100, blank=True, verbose_name='最寄り駅')
    # 勤務先
    workplace_name    = models.CharField(max_length=200, blank=True, verbose_name='勤務先名')
    workplace_address = models.CharField(max_length=200, blank=True, verbose_name='勤務先住所')
    workplace_phone   = models.CharField(max_length=20, blank=True, verbose_name='勤務先電話番号')
    # 通勤経路
    commute_route     = models.TextField(blank=True, verbose_name='通勤経路')
    avatar            = models.ImageField(upload_to='avatars/', null=True, blank=True, verbose_name='アバター画像')
    # 銀行口座情報（給与振込先）
    bank_name         = models.CharField(max_length=100, blank=True, verbose_name='銀行名')
    bank_branch       = models.CharField(max_length=100, blank=True, verbose_name='支店名')
    bank_account_type = models.CharField(max_length=20, blank=True, verbose_name='口座種別',
                                         help_text='普通 / 当座')
    bank_account_number = models.CharField(max_length=20, blank=True, verbose_name='口座番号')
    bank_account_holder = models.CharField(max_length=100, blank=True, verbose_name='口座名義')
    managers          = models.ManyToManyField('self', symmetrical=False, blank=True,
                                               related_name='subordinates', verbose_name='上司')
    created_at        = models.DateTimeField(auto_now_add=True)
    updated_at        = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = '社員情報'
        verbose_name_plural = '社員情報'
        ordering            = ['employee_number']

    def __str__(self):
        return f'{self.last_name} {self.first_name}（{self.employee_number}）'

    @property
    def full_name(self):
        return f'{self.last_name} {self.first_name}'


class EmergencyContact(SoftDeleteModel):
    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee     = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='emergency_contacts')
    name         = models.CharField(max_length=100, verbose_name='氏名')
    relationship = models.CharField(max_length=50, verbose_name='続柄')
    phone        = models.CharField(max_length=20, verbose_name='電話番号')
    sort_order   = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order']


class FamilyMember(SoftDeleteModel):
    class Relationship(models.TextChoices):
        SPOUSE   = 'spouse',   '配偶者'
        CHILD    = 'child',    '子'
        PARENT   = 'parent',   '親'
        SIBLING  = 'sibling',  '兄弟姉妹'
        OTHER    = 'other',    'その他'

    id           = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee     = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='family_members')
    name         = models.CharField(max_length=100, verbose_name='氏名')
    relationship = models.CharField(max_length=20, choices=Relationship.choices, verbose_name='続柄')
    birth_date   = models.DateField(verbose_name='生年月日')
    is_dependent = models.BooleanField(default=False, verbose_name='扶養家族')

    class Meta:
        verbose_name = '家族構成'


class PersonnelChange(SoftDeleteModel):
    """
    人事異動の履歴（発令の記録）。

    - before_*: 変更前の値。登録時点（予定の場合は反映時点）の Employee から自動で控える
    - after_* : 変更後の値。空（None / 空文字）の項目は「変更なし」を意味する
    - 発令日（effective_date）が今日以前なら登録と同時に Employee に反映し、
      未来日なら「予定」で保存して、発令日に管理コマンド（apply_personnel_changes）で反映する
    """

    class ChangeType(models.TextChoices):
        TRANSFER          = 'transfer',          '異動'
        PROMOTION         = 'promotion',         '昇格'
        DEMOTION          = 'demotion',          '降格'
        POSITION_CHANGE   = 'position_change',   '役職変更'
        EMPLOYMENT_CHANGE = 'employment_change', '雇用形態変更'
        RETIREMENT        = 'retirement',        '退職'
        OTHER             = 'other',             'その他'

    class Status(models.TextChoices):
        SCHEDULED = 'scheduled', '予定'
        APPLIED   = 'applied',   '反映済'
        CANCELLED = 'cancelled', '取消'

    id             = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee       = models.ForeignKey(Employee, on_delete=models.CASCADE,
                                       related_name='personnel_changes', verbose_name='対象社員')
    change_type    = models.CharField(max_length=20, choices=ChangeType.choices, verbose_name='種別')
    effective_date = models.DateField(verbose_name='発令日')
    # 変更前
    before_department      = models.CharField(max_length=100, blank=True, verbose_name='変更前の部署')
    before_position        = models.CharField(max_length=100, blank=True, verbose_name='変更前の役職')
    before_grade           = models.PositiveIntegerField(null=True, blank=True, verbose_name='変更前の等級')
    before_employment_type = models.CharField(max_length=20, blank=True, verbose_name='変更前の雇用形態')
    # 変更後（空 = 変更なし）
    after_department       = models.CharField(max_length=100, blank=True, verbose_name='変更後の部署')
    after_position         = models.CharField(max_length=100, blank=True, verbose_name='変更後の役職')
    after_grade            = models.PositiveIntegerField(null=True, blank=True, verbose_name='変更後の等級')
    after_employment_type  = models.CharField(max_length=20, blank=True,
                                              choices=Employee.EmploymentType.choices,
                                              verbose_name='変更後の雇用形態')
    status         = models.CharField(max_length=20, choices=Status.choices,
                                      default=Status.SCHEDULED, verbose_name='状態')
    applied_at     = models.DateTimeField(null=True, blank=True, verbose_name='反映日時')
    note           = models.TextField(blank=True, verbose_name='備考')
    created_by     = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='personnel_changes_created', verbose_name='登録者')
    created_at     = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '人事異動'
        ordering     = ['-effective_date', '-created_at']

    def __str__(self):
        return f'{self.employee.full_name} {self.get_change_type_display()}（{self.effective_date}）'


class RetirementProcedure(SoftDeleteModel):
    """
    退職手続き。

    開始すると手動チェック項目（RetirementChecklistItem）が作られる。
    貸与資産・承認待ちなどの「自動で洗い出す項目」は DB に保存せず、
    表示のたびに最新の状態を集計する（services.build_retirement_auto_checks）。
    """

    class Status(models.TextChoices):
        IN_PROGRESS = 'in_progress', '手続き中'
        RETIRED     = 'retired',     '退職処理済'
        CANCELLED   = 'cancelled',   '取消'

    id          = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    employee    = models.ForeignKey(Employee, on_delete=models.CASCADE,
                                    related_name='retirement_procedures', verbose_name='対象社員')
    retire_date = models.DateField(verbose_name='退職日')
    reason      = models.TextField(blank=True, verbose_name='退職理由・メモ')
    status      = models.CharField(max_length=20, choices=Status.choices,
                                   default=Status.IN_PROGRESS, verbose_name='状態')
    # 退職手続きと対になる人事異動（種別=退職）の履歴
    personnel_change = models.ForeignKey(PersonnelChange, on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name='retirement_procedures')
    # 退職処理（アカウント無効化）の記録。取り消すときに元へ戻すために使う
    account_was_active  = models.BooleanField(default=True, verbose_name='処理前のアカウント有効状態')
    account_disabled_at = models.DateTimeField(null=True, blank=True, verbose_name='アカウント無効化日時')
    processed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='retirements_processed', verbose_name='退職処理の実行者')
    created_by  = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='retirements_created', verbose_name='登録者')
    created_at  = models.DateTimeField(auto_now_add=True)
    updated_at  = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = '退職手続き'
        ordering     = ['-retire_date', '-created_at']

    def __str__(self):
        return f'{self.employee.full_name} 退職手続き（{self.retire_date}）'


class RetirementChecklistItem(SoftDeleteModel):
    """退職手続きの手動チェック項目（社員証の返却・離職票の発行 など）"""
    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    procedure  = models.ForeignKey(RetirementProcedure, on_delete=models.CASCADE, related_name='items')
    title      = models.CharField(max_length=200, verbose_name='項目名')
    is_default = models.BooleanField(default=False, verbose_name='既定の項目')
    is_done    = models.BooleanField(default=False, verbose_name='完了')
    done_at    = models.DateTimeField(null=True, blank=True)
    done_by    = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='retirement_items_done')
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = '退職チェック項目'
        ordering     = ['sort_order', 'id']

    def __str__(self):
        return self.title
