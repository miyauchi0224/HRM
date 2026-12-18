"""
approval/delegation.py
======================
代理承認（承認の委任）の判定ヘルパー。

「このユーザーは、この承認者の代わりに今日承認できるか」を 1 か所で判定するための関数群。
稟議だけでなく、勤怠の月締め承認など「特定の上司が承認する」機能から共通で呼べる。

使い方の例（他アプリから）:

    from apps.approval.delegation import can_approve_as, acting_approvers

    # ① 承認者が 1 人に決まっている場合
    if not can_approve_as(request.user, 承認者のEmployee):
        return Response({'error': '権限がありません'}, status=403)

    # ② 「自分の部下の申請」を一覧する場合（自分 + 代理している上司の部下まで広げる）
    Employee.objects.filter(managers__in=acting_approvers(request.user))

用語
----
- 委任元（delegator）: 本来の承認者。不在のあいだ承認を任せる人
- 代理人（delegate） : 委任元の代わりに承認する人
"""
from django.utils import timezone

from apps.employees.models import Employee
from .models import ApprovalDelegation


def _today(on_date=None):
    """判定に使う日付。指定がなければ日本時間の今日（settings.TIME_ZONE に従う）"""
    return on_date or timezone.localdate()


def _employee_of(user):
    """User に紐づく Employee（社員情報）を返す。無ければ None"""
    return getattr(user, 'employee', None)


def active_delegations(on_date=None):
    """指定日に有効な委任の QuerySet（解除＝論理削除されたものは自動で除外される）"""
    day = _today(on_date)
    return ApprovalDelegation.objects.filter(start_date__lte=day, end_date__gte=day)


def find_delegation(user, approver, on_date=None):
    """user が approver（Employee）の代理人になっている有効な委任を 1 件返す。無ければ None"""
    employee = _employee_of(user)
    if employee is None or approver is None:
        return None
    return active_delegations(on_date).filter(delegator=approver, delegate=employee).first()


def can_approve_as(user, approver, on_date=None):
    """
    「user は approver（Employee）として今日承認できるか」を返す。

    - 承認者本人なら True
    - 本人でなくても、有効な委任（期間内）の代理人なら True
    """
    employee = _employee_of(user)
    if employee is None or approver is None:
        return False
    if employee.pk == approver.pk:
        return True
    return find_delegation(user, approver, on_date) is not None


def get_delegators(user, on_date=None):
    """user が今日代理している承認者（委任元）の一覧を Employee の QuerySet で返す"""
    employee = _employee_of(user)
    if employee is None:
        return Employee.objects.none()
    return Employee.objects.filter(
        id__in=active_delegations(on_date).filter(delegate=employee).values('delegator_id')
    )


def get_active_delegates(approver, on_date=None):
    """approver（Employee）の、今日有効な代理人の一覧を Employee の QuerySet で返す"""
    if approver is None:
        return Employee.objects.none()
    return Employee.objects.filter(
        id__in=active_delegations(on_date).filter(delegator=approver).values('delegate_id')
    )


def acting_approver_ids(user, on_date=None):
    """
    user が「承認者として振る舞える」Employee の ID 一覧（自分自身 + 代理している承認者）。
    承認ステップの絞り込み（approver_id__in=...）に使う。
    """
    employee = _employee_of(user)
    if employee is None:
        return []
    ids = [employee.pk]
    ids.extend(get_delegators(user, on_date).values_list('id', flat=True))
    return ids


def acting_approvers(user, on_date=None):
    """acting_approver_ids の QuerySet 版（自分自身 + 代理している承認者）"""
    return Employee.objects.filter(id__in=acting_approver_ids(user, on_date))
