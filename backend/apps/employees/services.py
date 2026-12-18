"""
employees/services.py
=====================
人事異動・退職手続きの「処理本体」をまとめたモジュール。

画面（API）からも、定期実行の管理コマンドからも同じ関数を呼ぶことで、
どちらから実行しても結果が同じになるようにしている。

- 人事異動: apply_personnel_change / apply_due_personnel_changes
- 退職手続き: start_retirement / build_retirement_auto_checks /
              finalize_retirement / revert_retirement / cancel_retirement / process_due_retirements
"""
from django.db import transaction
from django.utils import timezone

from .models import Employee, PersonnelChange, RetirementProcedure, RetirementChecklistItem

# 人事異動で扱う Employee の項目（before_xxx / after_xxx と対応する）
PERSONNEL_FIELDS = ('department', 'position', 'grade', 'employment_type')

# 退職手続きを開始したときに自動で作る手動チェック項目（既定値）
DEFAULT_RETIREMENT_ITEMS = [
    '退職届の受領',
    '業務の引き継ぎ完了の確認',
    '社員証・入館証の返却',
    '鍵・セキュリティカードの返却',
    '健康保険証の回収',
    'アカウント停止（メール・各種システム）',
    '社会保険・雇用保険の資格喪失手続き',
    '離職票の発行',
    '源泉徴収票の発行',
    '住民税の手続き（特別徴収の異動届）',
]


def _is_empty(value):
    """after_* が「変更なし」を表す値（None か空文字）かどうか"""
    return value is None or value == ''


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 人事異動
# ─────────────────────────────────────────────────────────────────────────────

def snapshot_before(change, employee=None):
    """変更前の値（before_*）を、いまの Employee から控える"""
    employee = employee or change.employee
    for field in PERSONNEL_FIELDS:
        setattr(change, f'before_{field}', getattr(employee, field))


@transaction.atomic
def apply_personnel_change(change):
    """
    人事異動を Employee に反映する。

    after_* に値が入っている項目だけを書き換える（空の項目は変更なし）。
    反映直前の値を before_* に控え直すので、予定として登録してから発令日までに
    別の変更があっても、履歴の「変更前」は実際の値と一致する。
    """
    employee = change.employee
    snapshot_before(change, employee)

    updated = []
    for field in PERSONNEL_FIELDS:
        after = getattr(change, f'after_{field}')
        if not _is_empty(after) and getattr(employee, field) != after:
            setattr(employee, field, after)
            updated.append(field)
    if updated:
        employee.save(update_fields=updated + ['updated_at'])

    change.status = PersonnelChange.Status.APPLIED
    change.applied_at = timezone.now()
    change.save()
    return change


def apply_due_personnel_changes(today=None):
    """
    発令日が来た「予定」の人事異動をまとめて反映する（管理コマンド・手動実行 API から呼ぶ）。
    種別=退職 は退職手続き側（process_due_retirements）で扱うので対象外。
    戻り値: 反映した PersonnelChange のリスト
    """
    today = today or timezone.localdate()
    due = (PersonnelChange.objects
           .filter(status=PersonnelChange.Status.SCHEDULED, effective_date__lte=today)
           .exclude(change_type=PersonnelChange.ChangeType.RETIREMENT)
           .select_related('employee')
           .order_by('effective_date', 'created_at'))  # 発令日が早い順に反映する
    return [apply_personnel_change(change) for change in due]


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 退職手続き
# ─────────────────────────────────────────────────────────────────────────────

@transaction.atomic
def start_retirement(employee, retire_date, reason='', user=None):
    """退職手続きを開始する（手続き・既定のチェック項目・退職の人事異動履歴（予定）を作る）"""
    change = PersonnelChange(
        employee=employee,
        change_type=PersonnelChange.ChangeType.RETIREMENT,
        effective_date=retire_date,
        status=PersonnelChange.Status.SCHEDULED,
        note=reason,
        created_by=user,
    )
    snapshot_before(change, employee)
    change.save()

    procedure = RetirementProcedure.objects.create(
        employee=employee, retire_date=retire_date, reason=reason,
        personnel_change=change, created_by=user,
    )
    RetirementChecklistItem.objects.bulk_create([
        RetirementChecklistItem(procedure=procedure, title=title, is_default=True, sort_order=i)
        for i, title in enumerate(DEFAULT_RETIREMENT_ITEMS, start=1)
    ])
    return procedure


def build_retirement_auto_checks(employee):
    """
    退職前に片付ける必要があるものを、他アプリのデータから自動で洗い出す。

    ここでは「読むだけ」で、他アプリのデータは一切変更しない。
    表示のたびに呼ぶので、資産を返却すれば次に開いたときには自動で消える。
    戻り値: [{'key', 'label', 'count', 'ok', 'hint', 'items': [表示用の文字列, ...]}, ...]
    """
    # 他アプリのモデルは関数の中で import する
    # （employees は多くのアプリから参照される土台なので、循環 import を避けるため）
    from apps.assets.models import Asset
    from apps.approval.models import ApprovalRequest, ApprovalStep
    from apps.attendance.models import ProjectManager
    from apps.expense.models import ExpenseRequest

    checks = []

    def add(key, label, hint, items):
        checks.append({
            'key': key, 'label': label, 'hint': hint,
            'count': len(items), 'ok': len(items) == 0, 'items': items,
        })

    # ① 貸与中の資産（返却が必要）
    assets = Asset.objects.filter(assigned_to=employee)
    add('assets', '貸与中の資産', '資産管理で返却処理をしてください',
        [f'{a.asset_number} {a.name}' for a in assets])

    # ② 本人が承認者になっている、承認待ちの稟議
    steps = (ApprovalStep.objects
             .filter(approver=employee, decision=ApprovalStep.Decision.PENDING,
                     request__status=ApprovalRequest.Status.PENDING)
             .select_related('request__applicant'))
    add('approvals', '承認待ちの稟議（本人が承認者）', '承認・却下するか、代理承認を設定してください',
        [f'{s.request.title}（起案: {s.request.applicant.full_name}）' for s in steps])

    # ③ 管理者になっているプロジェクト（件番）
    roles = (ProjectManager.objects
             .filter(employee=employee, project__is_active=True)
             .select_related('project'))
    add('projects', '管理者になっているプロジェクト', '後任の管理者を設定してください',
        [f'{r.project.code} {r.project.name}（{r.get_role_display()}）' for r in roles])

    # ④ 未精算の経費申請（申請中・承認済でまだ精算されていないもの）
    expenses = ExpenseRequest.objects.filter(
        applicant=employee,
        status__in=[ExpenseRequest.Status.PENDING, ExpenseRequest.Status.APPROVED],
    )
    add('expenses', '未精算の経費申請', '退職日までに承認・精算してください',
        [f'{e.expense_date} ¥{e.amount:,}（{e.get_status_display()}）' for e in expenses])

    # ⑤ 部下（上司の引き継ぎが必要）
    subordinates = employee.subordinates.filter(retire_date__isnull=True)
    add('subordinates', '部下（上司の引き継ぎ）', '部下の上司を後任に付け替えてください',
        [f'{s.full_name}（{s.department}）' for s in subordinates])

    return checks


@transaction.atomic
def finalize_retirement(procedure, user=None, today=None):
    """
    退職処理を実行する: Employee.retire_date の設定 + ログインアカウントの無効化。

    退職日を過ぎていない（退職日当日まで）場合は ValueError を送出する。
    チェックリストが未完了でも実行できる（アカウントの停止は書類手続きを待たせない）。
    """
    today = today or timezone.localdate()
    if procedure.status != RetirementProcedure.Status.IN_PROGRESS:
        raise ValueError('手続き中の退職手続きのみ実行できます')
    if procedure.retire_date >= today:
        raise ValueError('退職日を過ぎてから実行してください（退職日当日まではログインできます）')

    employee = procedure.employee
    account = employee.user

    # 取り消し（revert）で元に戻せるよう、処理前の状態を控える
    procedure.account_was_active = account.is_active
    procedure.account_disabled_at = timezone.now()
    procedure.processed_by = user
    procedure.status = RetirementProcedure.Status.RETIRED
    procedure.save()

    employee.retire_date = procedure.retire_date
    employee.save(update_fields=['retire_date', 'updated_at'])

    # is_active=False にすると、ログインも発行済みトークンでのアクセスもできなくなる
    account.is_active = False
    account.save(update_fields=['is_active', 'updated_at'])

    change = procedure.personnel_change
    if change and change.status == PersonnelChange.Status.SCHEDULED:
        change.status = PersonnelChange.Status.APPLIED
        change.applied_at = timezone.now()
        change.save()
    return procedure


@transaction.atomic
def revert_retirement(procedure, user=None):
    """
    退職処理を取り消す（誤操作対策）: 退職日を空に戻し、アカウントを処理前の状態に戻す。
    手続き自体は「手続き中」に戻るので、チェックリストはそのまま残る。
    """
    if procedure.status != RetirementProcedure.Status.RETIRED:
        raise ValueError('退職処理済の手続きのみ取り消せます')

    employee = procedure.employee
    employee.retire_date = None
    employee.save(update_fields=['retire_date', 'updated_at'])

    if procedure.account_was_active:
        account = employee.user
        account.is_active = True
        account.save(update_fields=['is_active', 'updated_at'])

    procedure.status = RetirementProcedure.Status.IN_PROGRESS
    procedure.account_disabled_at = None
    procedure.processed_by = None
    procedure.save()

    change = procedure.personnel_change
    if change and change.status == PersonnelChange.Status.APPLIED:
        change.status = PersonnelChange.Status.SCHEDULED
        change.applied_at = None
        change.save()
    return procedure


@transaction.atomic
def cancel_retirement(procedure, user=None):
    """退職手続きそのものを取りやめる（手続き中のものだけ。退職の撤回など）"""
    if procedure.status != RetirementProcedure.Status.IN_PROGRESS:
        raise ValueError('手続き中の退職手続きのみ取り消せます。退職処理済の場合は先に「退職処理の取り消し」をしてください')
    procedure.status = RetirementProcedure.Status.CANCELLED
    procedure.save()
    change = procedure.personnel_change
    if change and change.status == PersonnelChange.Status.SCHEDULED:
        change.status = PersonnelChange.Status.CANCELLED
        change.save()
    return procedure


def process_due_retirements(today=None, user=None):
    """
    退職日を過ぎた「手続き中」の退職手続きをまとめて処理する
    （管理コマンド・手動実行 API から呼ぶ）。
    戻り値: 処理した RetirementProcedure のリスト
    """
    today = today or timezone.localdate()
    due = (RetirementProcedure.objects
           .filter(status=RetirementProcedure.Status.IN_PROGRESS, retire_date__lt=today)
           .select_related('employee__user', 'personnel_change'))
    return [finalize_retirement(procedure, user=user, today=today) for procedure in due]
