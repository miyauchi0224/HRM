"""
common/views.py
===============
システム管理者向けログ API（/api/v1/system-logs/）。すべて admin ロール専用・読み取り専用。

  GET login-logs/    ログイン履歴        … 誰がいつログインしたか
  GET access-logs/   API 操作ログ        … 誰がどの機能で何をしたか（閲覧・ダウンロード含む）
  GET audit-logs/    データ変更履歴      … どのデータが作成・更新・削除されたか
  GET users/         社員別の利用状況    … 最終ログイン日時・ログイン回数・操作数
  GET summary/       グラフ用の集計値

一覧系は共通で次の絞り込みができる:
  ?date_from=2026-12-01&date_to=2026-12-31   期間（日本時間の日付）
  ?user=<ユーザーID>                          ユーザー
  ?q=キーワード                               部分一致検索
各一覧の末尾に export/ を付けると、同じ絞り込み条件で CSV / XLSX をダウンロードできる:
  GET login-logs/export/?file_type=csv   （file_type=xlsx も可）
"""
import csv
import io
from datetime import date, datetime, timedelta

from django.db.models import Count, Max, Q
from django.db.models.functions import ExtractHour, TruncDate
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsAdmin
from . import lockout
from .models import AccessLog, AuditLog, LoginLog
from .serializers import (
    AccessLogSerializer, AuditLogSerializer, LoginLogSerializer,
    METHOD_LABELS, resource_label, user_display_name,
)

EXPORT_MAX_ROWS = 50_000   # 1 回のダウンロードの上限（サーバーのメモリを守るため）
DEFAULT_RANGE_DAYS = 30    # 期間を指定しなかったときの集計範囲


# ── 共通の小道具 ────────────────────────────────────────────────────────────

def _parse_date(value):
    """'2026-12-01' → date。空や不正な値は None（＝絞り込まない）。"""
    try:
        return datetime.strptime(value, '%Y-%m-%d').date() if value else None
    except ValueError:
        return None


def _local(dt):
    """日時を日本時間の 'YYYY-MM-DD HH:MM:SS' 文字列にする（CSV / Excel 用）。"""
    return timezone.localtime(dt).strftime('%Y-%m-%d %H:%M:%S') if dt else ''


def build_download(filename, headers, rows, file_type):
    """
    見出しと行データから CSV または XLSX のダウンロードレスポンスを作る。

    CSV は先頭に BOM（UTF-8 であることを示す目印）を付ける。付けないと Excel で文字化けする。
    """
    if file_type == 'xlsx':
        import openpyxl
        wb = openpyxl.Workbook(write_only=True)   # write_only = 大量の行でもメモリを食わないモード
        ws = wb.create_sheet('data')
        ws.append(headers)
        for row in rows:
            ws.append(row)
        buf = io.BytesIO()
        wb.save(buf)
        response = HttpResponse(
            buf.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
    else:
        file_type = 'csv'
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(headers)
        writer.writerows(rows)
        response = HttpResponse('\ufeff' + out.getvalue(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}.{file_type}"'
    return response


class LogViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ログ一覧の共通処理（期間・ユーザーでの絞り込みと、CSV / XLSX 出力）。

    ReadOnlyModelViewSet = 一覧と詳細の取得だけができる ViewSet。
    ログは改ざんされては困るので、作成・更新・削除の API は用意しない。

    サブクラスで定義するもの:
      queryset / serializer_class
      search_fields … ?q= で部分一致検索する列
      exact_filters … {クエリパラメータ名: モデルの列名} の完全一致フィルタ
      export_name   … ダウンロードファイル名
      export_columns… [(見出し, 行から値を取り出す関数)]
    """
    permission_classes = [IsAdmin]
    search_fields  = []
    exact_filters  = {}
    export_name    = 'logs'
    export_columns = []

    def filter_queryset(self, queryset):
        params = self.request.query_params
        date_from, date_to = _parse_date(params.get('date_from')), _parse_date(params.get('date_to'))
        # timestamp__date は settings.TIME_ZONE（日本時間）での日付として比較される
        if date_from:
            queryset = queryset.filter(timestamp__date__gte=date_from)
        if date_to:
            queryset = queryset.filter(timestamp__date__lte=date_to)
        if params.get('user'):
            queryset = queryset.filter(user_id=params['user'])
        for param, field in self.exact_filters.items():
            if params.get(param):
                queryset = queryset.filter(**{field: params[param]})
        keyword = params.get('q', '').strip()
        if keyword and self.search_fields:
            condition = Q()
            for field in self.search_fields:
                condition |= Q(**{f'{field}__icontains': keyword})
            queryset = queryset.filter(condition)
        return queryset

    @action(detail=False, methods=['get'], url_path='export')
    def export(self, request):
        """一覧と同じ絞り込み条件で CSV / XLSX をダウンロードする"""
        queryset = self.filter_queryset(self.get_queryset())[:EXPORT_MAX_ROWS]
        headers = [h for h, _ in self.export_columns]
        # iterator() = 全件を一度にメモリへ載せず、少しずつ DB から読む
        rows = ([get(obj) for _, get in self.export_columns] for obj in queryset.iterator(chunk_size=2000))
        return build_download(self.export_name, headers, rows, request.query_params.get('file_type', 'csv'))


# ── ログ一覧 ────────────────────────────────────────────────────────────────

class LoginLogViewSet(LogViewSet):
    """ログイン履歴（?event=login|failed|logout|locked|unlock で種別を絞り込める）"""
    queryset         = LoginLog.objects.select_related('user', 'user__employee')
    serializer_class = LoginLogSerializer
    search_fields    = ['email', 'ip_address', 'user__employee__last_name', 'user__employee__first_name']
    exact_filters    = {'event': 'event'}
    export_name      = 'login_logs'
    export_columns   = [
        ('日時',           lambda o: _local(o.timestamp)),
        ('氏名',           lambda o: user_display_name(o.user)),
        ('メールアドレス', lambda o: o.email),
        ('種別',           lambda o: o.get_event_display()),
        ('IPアドレス',     lambda o: o.ip_address or ''),
        ('ブラウザ情報',   lambda o: o.user_agent),
        ('補足',           lambda o: o.note),
    ]


class AccessLogViewSet(LogViewSet):
    """API 操作ログ（?method=POST や ?resource=attendance、?result=error で絞り込める）"""
    queryset         = AccessLog.objects.select_related('user', 'user__employee')
    serializer_class = AccessLogSerializer
    search_fields    = ['path', 'user__email', 'user__employee__last_name', 'user__employee__first_name']
    exact_filters    = {'method': 'method', 'resource': 'resource'}
    export_name      = 'access_logs'
    export_columns   = [
        ('日時',           lambda o: _local(o.timestamp)),
        ('氏名',           lambda o: user_display_name(o.user)),
        ('メールアドレス', lambda o: o.user.email if o.user else ''),
        ('機能',           lambda o: resource_label(o.resource)),
        ('操作',           lambda o: METHOD_LABELS.get(o.method, o.method)),
        ('メソッド',       lambda o: o.method),
        ('パス',           lambda o: o.path),
        ('ステータス',     lambda o: o.status_code),
        ('処理時間(ms)',   lambda o: o.duration_ms),
        ('IPアドレス',     lambda o: o.ip_address or ''),
    ]

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        result = self.request.query_params.get('result')
        if result == 'error':        # 失敗した操作（権限なし・入力エラー・サーバーエラー）
            queryset = queryset.filter(status_code__gte=400)
        elif result == 'ok':
            queryset = queryset.filter(status_code__lt=400)
        return queryset


class AuditLogViewSet(LogViewSet):
    """データ変更履歴（?action=create|update|delete|restore、?model_name= で絞り込める）"""
    queryset         = AuditLog.objects.select_related('user', 'user__employee')
    serializer_class = AuditLogSerializer
    search_fields    = ['object_repr', 'model_name', 'user__email',
                        'user__employee__last_name', 'user__employee__first_name']
    exact_filters    = {'action': 'action', 'model_name': 'model_name', 'app_label': 'app_label'}
    export_name      = 'audit_logs'
    export_columns   = [
        ('日時',           lambda o: _local(o.timestamp)),
        ('氏名',           lambda o: user_display_name(o.user)),
        ('メールアドレス', lambda o: o.user.email if o.user else ''),
        ('操作',           lambda o: o.get_action_display()),
        ('機能',           lambda o: resource_label(o.app_label)),
        ('データ種別',     lambda o: o.model_name),
        ('対象',           lambda o: o.object_repr),
        ('レコードID',     lambda o: o.object_id),
        ('IPアドレス',     lambda o: o.ip_address or ''),
    ]


# ── 集計 ────────────────────────────────────────────────────────────────────

def _date_range(request):
    """集計期間（開始日, 終了日）。未指定なら直近 30 日。最大 1 年に制限する。"""
    today = timezone.localdate()
    date_to   = _parse_date(request.query_params.get('date_to')) or today
    date_from = _parse_date(request.query_params.get('date_from')) or date_to - timedelta(days=DEFAULT_RANGE_DAYS - 1)
    if date_from > date_to:
        date_from, date_to = date_to, date_from
    if (date_to - date_from).days > 366:
        date_from = date_to - timedelta(days=366)
    return date_from, date_to


def _in_range(queryset, date_from, date_to):
    return queryset.filter(timestamp__date__gte=date_from, timestamp__date__lte=date_to)


def user_usage_rows(date_from, date_to):
    """
    全ユーザーの利用状況（最終ログイン・期間内のログイン回数・操作数など）を返す。

    ユーザーごとに SQL を発行すると遅くなるので、ログの種類ごとに 1 回ずつ
    「ユーザー別に集計する SQL」（GROUP BY）を実行し、Python 側で突き合わせる。
    """
    logins = {
        r['user_id']: r for r in _in_range(LoginLog.objects, date_from, date_to)
        .filter(user__isnull=False).values('user_id')
        .annotate(
            login_count=Count('id', filter=Q(event=LoginLog.Event.LOGIN)),
            failed_count=Count('id', filter=Q(event=LoginLog.Event.FAILED)),
        )
    }
    # 最終ログインは「期間に関係なく、これまでで最後」の日時を出す
    last_login = dict(
        LoginLog.objects.filter(event=LoginLog.Event.LOGIN, user__isnull=False)
        .values('user_id').annotate(last=Max('timestamp')).values_list('user_id', 'last')
    )
    operations = {
        r['user_id']: r for r in _in_range(AccessLog.objects, date_from, date_to)
        .filter(user__isnull=False).values('user_id')
        .annotate(total=Count('id'), writes=Count('id', filter=~Q(method='GET')), last=Max('timestamp'))
    }
    changes = dict(
        _in_range(AuditLog.objects, date_from, date_to).filter(user__isnull=False)
        .values('user_id').annotate(n=Count('id')).values_list('user_id', 'n')
    )

    rows = []
    for user in User.objects.select_related('employee').order_by('email'):
        employee = getattr(user, 'employee', None)
        login = logins.get(user.id, {})
        op = operations.get(user.id, {})
        rows.append({
            'user_id':         str(user.id),
            'full_name':       user_display_name(user),
            'email':           user.email,
            'employee_number': employee.employee_number if employee else '',
            'department':      employee.department if employee else '',
            'role':            user.get_role_display(),
            'is_active':       user.is_active,
            'last_login_at':   last_login.get(user.id),
            'last_access_at':  op.get('last'),
            'login_count':     login.get('login_count', 0),
            'failed_count':    login.get('failed_count', 0),
            'operation_count': op.get('total', 0),
            'write_count':     op.get('writes', 0),
            'change_count':    changes.get(user.id, 0),
        })
    return rows


class UserUsageView(APIView):
    """
    GET /api/v1/system-logs/users/          社員別の利用状況
    GET /api/v1/system-logs/users/?file_type=csv|xlsx   同じ内容をダウンロード
    """
    permission_classes = [IsAdmin]

    def get(self, request):
        date_from, date_to = _date_range(request)
        rows = user_usage_rows(date_from, date_to)
        file_type = request.query_params.get('file_type')
        if file_type:
            headers = ['社員番号', '氏名', 'メールアドレス', '部署', 'ロール', '有効',
                       '最終ログイン', '最終操作', 'ログイン回数', 'ログイン失敗', '操作数', 'うち登録・更新・削除', 'データ変更数']
            data = [[
                r['employee_number'], r['full_name'], r['email'], r['department'], r['role'],
                '有効' if r['is_active'] else '無効',
                _local(r['last_login_at']), _local(r['last_access_at']),
                r['login_count'], r['failed_count'], r['operation_count'], r['write_count'], r['change_count'],
            ] for r in rows]
            return build_download('user_usage', headers, data, file_type)
        return Response({'date_from': date_from, 'date_to': date_to, 'users': rows})


class LockedAccountsView(APIView):
    """
    GET  /api/v1/system-logs/locked-accounts/   現在ロック中のアカウント一覧
    POST /api/v1/system-logs/locked-accounts/   ロックを解除する  body: { "email": "..." }

    ロックは時間が経てば自動で解けるが、本人から連絡があったときに管理者がすぐ解除できるようにする。
    """
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response({
            'max_failures': lockout.MAX_FAILURES,
            'lock_minutes': lockout.LOCK_MINUTES,
            'accounts': lockout.locked_accounts(),
        })

    def post(self, request):
        email = str(request.data.get('email', '')).strip()
        if not email:
            return Response({'error': 'メールアドレスを指定してください'}, status=400)
        if not lockout.locked_until(email):
            return Response({'error': 'このアカウントはロックされていません'}, status=400)
        # 「解除」を履歴に残す。これ以降の失敗から数え直しになる（誰が解除したかも記録）
        LoginLog.record(
            event=LoginLog.Event.UNLOCK, request=request, email=email,
            user=User.objects.filter(email__iexact=email).first(),
            note=f'解除者: {request.user.email}',
        )
        return Response({'message': f'{email} のロックを解除しました'})


class SummaryView(APIView):
    """
    GET /api/v1/system-logs/summary/?date_from=&date_to=
    ダッシュボードのグラフ用に、期間内のログを集計して返す。
    """
    permission_classes = [IsAdmin]

    def get(self, request):
        date_from, date_to = _date_range(request)
        logins  = _in_range(LoginLog.objects, date_from, date_to)
        access  = _in_range(AccessLog.objects, date_from, date_to)
        changes = _in_range(AuditLog.objects, date_from, date_to)

        # ── 日別の推移（データが無い日も 0 として並べる。歯抜けだとグラフの横軸がずれるため） ──
        def per_day(queryset, **annotations):
            return {
                r['day']: r for r in queryset.annotate(day=TruncDate('timestamp'))
                .values('day').annotate(**annotations)
            }
        login_by_day = per_day(
            logins,
            login=Count('id', filter=Q(event=LoginLog.Event.LOGIN)),
            failed=Count('id', filter=Q(event=LoginLog.Event.FAILED)),
            users=Count('user', distinct=True, filter=Q(event=LoginLog.Event.LOGIN)),
        )
        access_by_day = per_day(
            access,
            views=Count('id', filter=Q(method='GET')),
            writes=Count('id', filter=~Q(method='GET')),
        )
        daily = []
        day = date_from
        while day <= date_to:
            lg, ac = login_by_day.get(day, {}), access_by_day.get(day, {})
            daily.append({
                'date': day.isoformat(),
                'login': lg.get('login', 0), 'failed': lg.get('failed', 0), 'login_users': lg.get('users', 0),
                'views': ac.get('views', 0), 'writes': ac.get('writes', 0),
            })
            day += timedelta(days=1)

        # ── 時間帯別のログイン回数（0〜23 時） ──
        by_hour = dict(
            logins.filter(event=LoginLog.Event.LOGIN)
            .annotate(hour=ExtractHour('timestamp')).values('hour')
            .annotate(n=Count('id')).values_list('hour', 'n')
        )
        hourly = [{'hour': h, 'count': by_hour.get(h, 0)} for h in range(24)]

        # ── 機能別の操作数（多い順に上位 10 件） ──
        by_resource = [
            {'resource': r['resource'], 'label': resource_label(r['resource']), 'count': r['n']}
            for r in access.exclude(resource='').values('resource').annotate(n=Count('id')).order_by('-n')[:10]
        ]

        # ── 社員別の操作数（多い順に上位 10 人） ──
        users = sorted(user_usage_rows(date_from, date_to), key=lambda r: r['operation_count'], reverse=True)
        by_user = [
            {'user_id': r['user_id'], 'label': r['full_name'], 'count': r['operation_count']}
            for r in users[:10] if r['operation_count'] > 0
        ]

        # ── データ変更の内訳（作成・更新・削除・復元） ──
        by_action = [
            {'action': r['action'], 'label': AuditLog.Action(r['action']).label, 'count': r['n']}
            for r in changes.values('action').annotate(n=Count('id')).order_by('-n')
        ]

        return Response({
            'date_from': date_from,
            'date_to':   date_to,
            'kpi': {
                'login_count':     logins.filter(event=LoginLog.Event.LOGIN).count(),
                'failed_count':    logins.filter(event=LoginLog.Event.FAILED).count(),
                'active_users':    access.filter(user__isnull=False).values('user').distinct().count(),
                'total_users':     User.objects.filter(is_active=True).count(),
                'operation_count': access.count(),
                'error_count':     access.filter(status_code__gte=400).count(),
                'change_count':    changes.count(),
            },
            'daily':       daily,
            'hourly':      hourly,
            'by_resource': by_resource,
            'by_user':     by_user,
            'by_action':   by_action,
        })
