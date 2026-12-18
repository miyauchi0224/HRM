"""
skills/services.py
==================
資格の「期限切れ通知」と「技術者検索」のロジック（サービス層＝API と管理コマンドの両方から呼ぶ共通処理）。
"""
import datetime
import re

from django.db.models import Q

from apps.employees.models import Employee
from apps.notifications.models import Notification
from .models import Skill, SkillExpiryNotice


# ─────────────────────────────────────────────────────────────────────────────
# 期限切れ通知
# ─────────────────────────────────────────────────────────────────────────────

def _stage_for(days_left: int) -> str | None:
    """残り日数から通知の段階を決める。90日より先なら通知しない（None）"""
    Stage = SkillExpiryNotice.Stage
    if days_left < 0:
        return Stage.EXPIRED
    if days_left <= 30:
        return Stage.D30
    if days_left <= 90:
        return Stage.D90
    return None


def send_expiry_notifications(today: datetime.date | None = None, dry_run: bool = False) -> dict:
    """
    有効期限の 90日前・30日前・期限切れ の各段階で、本人と上司へ通知する。

    重複防止: SkillExpiryNotice に（資格・段階・有効期限）を記録し、
    同じ段階の通知は 1 回だけ送る。毎日実行しても重複しない。
    実行が数日止まっていても、次の実行時にその時点の段階の通知が送られる。

    dry_run=True のときは、通知も記録もせず対象だけを返す（確認用）。
    """
    today = today or datetime.date.today()
    limit = today + datetime.timedelta(days=90)

    skills = (
        Skill.objects
        .filter(expiry_date__isnull=False, expiry_date__lte=limit, employee__is_deleted=False)
        # 退職済みの社員には通知しない
        .filter(Q(employee__retire_date__isnull=True) | Q(employee__retire_date__gte=today))
        .select_related('employee', 'employee__user')
        .order_by('expiry_date')
    )

    notified = []
    per_manager = {}   # 上司ごとに部下の資格をまとめる {user: [文言, ...]}

    for skill in skills:
        days_left = (skill.expiry_date - today).days
        stage = _stage_for(days_left)
        if stage is None:
            continue
        if SkillExpiryNotice.objects.filter(
                skill=skill, stage=stage, expiry_date=skill.expiry_date).exists():
            continue   # 同じ段階で通知済み

        emp = skill.employee
        notified.append({
            'employee_name': emp.full_name, 'skill_name': skill.skill_name,
            'expiry_date': skill.expiry_date.isoformat(), 'days_left': days_left, 'stage': stage,
        })
        if dry_run:
            continue

        if stage == SkillExpiryNotice.Stage.EXPIRED:
            title = f'資格の有効期限が切れました：{skill.skill_name}'
            body  = f'{skill.skill_name}の有効期限（{skill.expiry_date}）が過ぎました。更新手続きを確認してください。'
            line  = f'{emp.full_name}さん「{skill.skill_name}」期限切れ（{skill.expiry_date}）'
        else:
            title = f'資格有効期限アラート：{skill.skill_name}'
            body  = f'{skill.skill_name}の有効期限まであと{days_left}日です（{skill.expiry_date}）。'
            line  = f'{emp.full_name}さん「{skill.skill_name}」あと{days_left}日（{skill.expiry_date}）'

        Notification.send(
            user=emp.user,
            type_=Notification.NotificationType.SKILL_EXPIRY,
            title=title, message=body, related_url='/skills',
        )
        # 論理削除済みの記録が残っている場合も考え、all_objects で作成・更新する
        SkillExpiryNotice.all_objects.update_or_create(
            skill=skill, stage=stage, expiry_date=skill.expiry_date,
            defaults={'is_deleted': False},
        )
        for manager in emp.managers.select_related('user').all():
            per_manager.setdefault(manager.user, []).append(line)

    # 上司には部下の分を 1 通にまとめて送る
    for user, lines in per_manager.items():
        Notification.send(
            user=user,
            type_=Notification.NotificationType.SKILL_EXPIRY,
            title=f'部下の資格の有効期限のお知らせ（{len(lines)}件）',
            message='\n'.join(lines),
            related_url='/skills',
        )

    return {
        'dry_run': dry_run,
        'notified_count': len(notified),
        'manager_count': len(per_manager),
        'notified': notified,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 技術者検索
# ─────────────────────────────────────────────────────────────────────────────

def split_terms(values: list[str]) -> list[str]:
    """
    資格名の検索語を分解する。
    「技術士,RCCM」「技術士 RCCM」「技術士、RCCM」のように、
    カンマ・読点・空白（全角含む）のどれで区切っても複数語として扱う。
    """
    terms = []
    for value in values:
        for term in re.split(r'[,、，\s\u3000]+', value or ''):
            if term and term not in terms:
                terms.append(term)
    return terms


def search_engineers(*, terms: list[str], category: str = '', level: str = '',
                     department: str = '', valid_only: bool = False,
                     today: datetime.date | None = None) -> list[dict]:
    """
    条件に合う資格を持つ社員を検索し、社員ごとに保有資格をまとめて返す。

    - terms      : 資格名（部分一致）。複数あるときは AND（すべての資格を持つ社員だけ）
    - category   : カテゴリ（完全一致）
    - level      : レベル（部分一致。例: 「1級」「総合技術監理」）
    - department : 部署（部分一致）
    - valid_only : True なら期限切れの資格は「持っていない」ものとして扱う
    """
    today = today or datetime.date.today()

    # 「条件に合う資格」の共通条件（Q オブジェクト＝検索条件を組み立てる部品）
    cond = Q()
    if category:
        cond &= Q(category=category)
    if level:
        cond &= Q(level__icontains=level)
    if valid_only:
        cond &= (Q(expiry_date__isnull=True) | Q(expiry_date__gte=today))

    employees = (
        Employee.objects
        .filter(Q(retire_date__isnull=True) | Q(retire_date__gte=today))   # 退職者は除く
        .order_by('department', 'employee_number')
    )
    if department:
        employees = employees.filter(department__icontains=department)

    if terms:
        # AND 検索: 検索語ごとに「その資格を持つ社員」で絞り込みを重ねる
        for term in terms:
            employees = employees.filter(
                id__in=Skill.objects.filter(cond, skill_name__icontains=term).values('employee_id')
            )
    else:
        # 資格名の指定なし: 条件に合う資格を 1 つでも持つ社員
        employees = employees.filter(id__in=Skill.objects.filter(cond).values('employee_id'))

    results = []
    for emp in employees.prefetch_related('skills'):
        skills = []
        for s in emp.skills.all():
            if s.is_deleted:
                continue   # 論理削除された資格は除く（prefetch は全件を取るため手動で除外）
            # 検索条件に合った資格かどうか（画面で強調表示するための目印）
            matched = (
                (not category or s.category == category)
                and (not level or level.lower() in s.level.lower())
                and (not valid_only or s.expiry_status != 'expired')
                and (not terms or any(t.lower() in s.skill_name.lower() for t in terms))
            )
            skills.append({
                'id':               str(s.id),
                'skill_name':       s.skill_name,
                'category':         s.category,
                'category_display': s.get_category_display(),
                'level':            s.level,
                'organizer':        s.organizer,
                'certified_date':   s.certified_date.isoformat() if s.certified_date else None,
                'expiry_date':      s.expiry_date.isoformat() if s.expiry_date else None,
                'expiry_status':    s.expiry_status,
                'matched':          matched,
            })
        # 条件に合った資格を先に、その中では資格名順に並べる
        skills.sort(key=lambda x: (not x['matched'], x['skill_name']))
        results.append({
            'employee_id':     str(emp.id),
            'employee_number': emp.employee_number,
            'employee_name':   emp.full_name,
            'department':      emp.department,
            'position':        emp.position,
            'matched_count':   sum(1 for x in skills if x['matched']),
            'skills':          skills,
        })
    return results
