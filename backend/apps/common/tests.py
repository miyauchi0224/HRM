"""
common/tests.py
===============
システム管理者向けログ（ログイン履歴・API 操作ログ・データ変更履歴）のテスト。
"""
import pytest
from rest_framework import status
from rest_framework.test import APIClient

from conftest import EmployeeFactory, UserFactory
from apps.common import lockout
from apps.common.middleware import resource_of, should_log
from apps.common.models import AccessLog, AuditLog, LoginLog

LOGIN_URL = '/api/v1/auth/login/'
BASE      = '/api/v1/system-logs/'
PASSWORD  = 'TestPass1234!'   # conftest.UserFactory が設定するパスワード


class AdminUserFactory(UserFactory):
    """システム管理者ロールのユーザー"""
    role  = 'admin'
    roles = ['admin']


@pytest.fixture
def admin_client(db):
    """システム管理者として認証済みの APIクライアント"""
    admin = EmployeeFactory(user=AdminUserFactory(), last_name='管理', first_name='者')
    client = APIClient()
    client.force_authenticate(user=admin.user)
    return client


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 記録対象の判定（DB を使わない）
# ─────────────────────────────────────────────────────────────────────────────

class TestShouldLog:
    def test_api_requests_are_logged(self):
        assert should_log('GET', '/api/v1/attendance/')
        assert should_log('POST', '/api/v1/chat/rooms/1/messages/')

    def test_noise_is_skipped(self):
        assert not should_log('GET', '/admin/')                    # API 以外
        assert not should_log('OPTIONS', '/api/v1/attendance/')    # ブラウザの事前確認
        assert not should_log('GET', '/api/v1/health/')
        assert not should_log('POST', '/api/v1/auth/refresh/')
        assert not should_log('GET', '/api/v1/chat/rooms/')        # 数秒おきの自動再取得
        assert not should_log('GET', '/api/v1/system-logs/summary/')

    def test_resource_of(self):
        assert resource_of('/api/v1/attendance/clock-in/') == 'attendance'
        assert resource_of('/api/v1/') == ''


# ─────────────────────────────────────────────────────────────────────────────
# ▌ ログイン履歴の記録
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestLoginLogRecording:
    def test_success_is_recorded(self, api_client):
        user = UserFactory(email='taro@example.com')
        res = api_client.post(LOGIN_URL, {'email': 'taro@example.com', 'password': PASSWORD},
                              format='json', HTTP_USER_AGENT='pytest-browser')
        assert res.status_code == status.HTTP_200_OK
        log = LoginLog.objects.get()
        assert (log.user, log.event, log.email) == (user, 'login', 'taro@example.com')
        assert log.user_agent == 'pytest-browser'
        assert log.ip_address == '127.0.0.1'

    def test_failure_is_recorded(self, api_client):
        user = UserFactory(email='taro@example.com')
        res = api_client.post(LOGIN_URL, {'email': 'taro@example.com', 'password': 'wrong'}, format='json')
        assert res.status_code == status.HTTP_401_UNAUTHORIZED
        log = LoginLog.objects.get()
        assert (log.user, log.event) == (user, 'failed')

    def test_failure_of_unknown_account_keeps_email(self, api_client):
        api_client.post(LOGIN_URL, {'email': 'nobody@example.com', 'password': 'x'}, format='json')
        log = LoginLog.objects.get()
        assert (log.user, log.event, log.email) == (None, 'failed', 'nobody@example.com')

    def test_logout_is_recorded(self, auth_client, employee_user):
        auth_client.post('/api/v1/auth/logout/', {'refresh_token': 'invalid'}, format='json')
        log = LoginLog.objects.get()
        assert (log.user, log.event) == (employee_user.user, 'logout')


# ─────────────────────────────────────────────────────────────────────────────
# ▌ API 操作ログ・データ変更履歴の記録
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestAccessAndAuditRecording:
    def test_api_request_is_recorded_with_user(self, auth_client, employee_user):
        auth_client.get('/api/v1/attendance/projects/?secret=1')
        log = AccessLog.objects.get()
        assert log.user == employee_user.user
        assert (log.method, log.resource, log.status_code) == ('GET', 'attendance', 200)
        assert log.path == '/api/v1/attendance/projects/'   # クエリ文字列は保存しない

    def test_anonymous_request_is_recorded_without_user(self, api_client):
        api_client.get('/api/v1/attendance/projects/')
        log = AccessLog.objects.get()
        assert (log.user, log.status_code) == (None, 401)

    def test_audit_log_gets_the_operating_user(self, auth_client, employee_user):
        """データを変更したユーザーが AuditLog に残る（以前は常に空だった）"""
        AuditLog.objects.all().delete()
        res = auth_client.post('/api/v1/attendance/projects/',
                               {'code': 'PJ-LOG', 'name': 'ログ確認'}, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        log = AuditLog.objects.get(model_name='project')
        assert (log.user, log.action, log.ip_address) == (employee_user.user, 'create', '127.0.0.1')

    def test_user_does_not_leak_outside_request(self, auth_client):
        """リクエストが終わったら「現在のユーザー」は空に戻る"""
        from apps.common.middleware import get_current_request, get_current_user
        auth_client.get('/api/v1/attendance/projects/')
        assert get_current_request() is None
        assert get_current_user() is None


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 管理者向け API
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestSystemLogsAPI:
    ENDPOINTS = ['login-logs/', 'access-logs/', 'audit-logs/', 'users/', 'summary/',
                 'login-logs/export/', 'access-logs/export/', 'audit-logs/export/']

    @pytest.mark.parametrize('endpoint', ENDPOINTS)
    def test_admin_only(self, endpoint, api_client, auth_client, hr_client):
        """未ログインは 401、管理者以外（一般社員・人事）は 403"""
        assert APIClient().get(BASE + endpoint).status_code == status.HTTP_401_UNAUTHORIZED
        assert auth_client.get(BASE + endpoint).status_code == status.HTTP_403_FORBIDDEN

    def test_hr_is_forbidden(self, hr_client):
        assert hr_client.get(BASE + 'login-logs/').status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.parametrize('endpoint', ENDPOINTS)
    def test_admin_can_read(self, endpoint, admin_client):
        assert admin_client.get(BASE + endpoint).status_code == status.HTTP_200_OK

    def test_logs_cannot_be_modified(self, admin_client):
        log = LoginLog.objects.create(email='a@example.com', event='login')
        assert admin_client.post(BASE + 'login-logs/', {}).status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert admin_client.delete(f'{BASE}login-logs/{log.id}/').status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_login_log_list_and_filters(self, admin_client):
        yamada = EmployeeFactory(last_name='山田', first_name='太郎')
        LoginLog.objects.create(user=yamada.user, email=yamada.user.email, event='login')
        LoginLog.objects.create(email='x@example.com', event='failed')

        res = admin_client.get(BASE + 'login-logs/')
        assert res.data['count'] == 2

        res = admin_client.get(BASE + 'login-logs/?event=failed')
        assert [r['email'] for r in res.data['results']] == ['x@example.com']

        res = admin_client.get(BASE + f'login-logs/?user={yamada.user.id}')
        assert [r['user_name'] for r in res.data['results']] == ['山田 太郎']

        res = admin_client.get(BASE + 'login-logs/?q=山田')
        assert res.data['count'] == 1

        # 期間外（未来の日付から）を指定すると 0 件
        res = admin_client.get(BASE + 'login-logs/?date_from=2999-01-01')
        assert res.data['count'] == 0

    def test_access_log_result_filter(self, admin_client):
        AccessLog.objects.create(method='GET', path='/api/v1/a/', resource='a', status_code=200)
        AccessLog.objects.create(method='POST', path='/api/v1/b/', resource='b', status_code=403)
        res = admin_client.get(BASE + 'access-logs/?result=error')
        assert [r['path'] for r in res.data['results']] == ['/api/v1/b/']
        assert res.data['results'][0]['method_label'] == '登録・実行'

    def test_csv_export(self, admin_client):
        yamada = EmployeeFactory(last_name='山田', first_name='太郎')
        LoginLog.objects.create(user=yamada.user, email=yamada.user.email, event='login')
        LoginLog.objects.create(email='x@example.com', event='failed')

        res = admin_client.get(BASE + 'login-logs/export/?file_type=csv&event=login')
        assert res['Content-Type'].startswith('text/csv')
        assert 'login_logs.csv' in res['Content-Disposition']
        text = res.content.decode('utf-8-sig')          # 先頭の BOM を取り除いて読む
        lines = text.strip().splitlines()
        assert lines[0].startswith('日時,氏名,メールアドレス,種別')
        assert len(lines) == 2                           # 見出し + 絞り込まれた 1 件
        assert '山田 太郎' in lines[1] and 'ログイン成功' in lines[1]

    def test_xlsx_export(self, admin_client):
        import io
        import openpyxl
        AccessLog.objects.create(method='GET', path='/api/v1/a/', resource='attendance', status_code=200)
        res = admin_client.get(BASE + 'access-logs/export/?file_type=xlsx')
        assert 'access_logs.xlsx' in res['Content-Disposition']
        rows = list(openpyxl.load_workbook(io.BytesIO(res.content)).active.iter_rows(values_only=True))
        assert rows[0][0] == '日時'
        assert rows[1][3] == '出退勤・プロジェクト'

    def test_user_usage(self, admin_client):
        yamada = EmployeeFactory(last_name='山田', first_name='太郎')
        LoginLog.objects.create(user=yamada.user, event='login')
        LoginLog.objects.create(user=yamada.user, event='login')
        LoginLog.objects.create(user=yamada.user, event='failed')
        AccessLog.objects.create(user=yamada.user, method='GET', path='/x', status_code=200)
        AccessLog.objects.create(user=yamada.user, method='POST', path='/x', status_code=201)

        res = admin_client.get(BASE + 'users/')
        row = next(r for r in res.data['users'] if r['user_id'] == str(yamada.user.id))
        assert (row['login_count'], row['failed_count']) == (2, 1)
        assert (row['operation_count'], row['write_count']) == (2, 1)
        assert row['last_login_at'] is not None

        res = admin_client.get(BASE + 'users/?file_type=csv')
        assert '山田 太郎' in res.content.decode('utf-8-sig')

    def test_summary(self, admin_client):
        yamada = EmployeeFactory(last_name='山田', first_name='太郎')
        LoginLog.objects.create(user=yamada.user, event='login')
        LoginLog.objects.create(email='x@example.com', event='failed')
        AccessLog.objects.create(user=yamada.user, method='GET', path='/api/v1/attendance/',
                                 resource='attendance', status_code=200)
        AccessLog.objects.create(user=yamada.user, method='POST', path='/api/v1/attendance/',
                                 resource='attendance', status_code=400)

        res = admin_client.get(BASE + 'summary/')
        kpi = res.data['kpi']
        assert (kpi['login_count'], kpi['failed_count']) == (1, 1)
        assert (kpi['operation_count'], kpi['error_count'], kpi['active_users']) == (2, 1, 1)

        # 既定は直近 30 日。データが無い日も 0 で埋まっている
        assert len(res.data['daily']) == 30
        today = res.data['daily'][-1]
        assert (today['login'], today['failed'], today['views'], today['writes']) == (1, 1, 1, 1)
        assert len(res.data['hourly']) == 24
        assert sum(h['count'] for h in res.data['hourly']) == 1
        assert res.data['by_resource'][0] == {'resource': 'attendance', 'label': '出退勤・プロジェクト', 'count': 2}
        assert res.data['by_user'][0]['label'] == '山田 太郎'


# ─────────────────────────────────────────────────────────────────────────────
# ▌ ログイン連続失敗時のアカウントロック
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestAccountLockout:
    EMAIL = 'taro@example.com'
    # ロックまでの失敗回数。数字を直接書かず設定値を使うことで、回数を変えてもテストを直さずに済む
    N = lockout.MAX_FAILURES

    def _login(self, client, password):
        return client.post(LOGIN_URL, {'email': self.EMAIL, 'password': password}, format='json')

    def _fail(self, client, times):
        return [self._login(client, 'wrong') for _ in range(times)]

    def test_locked_after_max_failures(self, api_client):
        UserFactory(email=self.EMAIL)
        responses = self._fail(api_client, self.N)
        # 規定回数の1つ手前までは通常の認証エラー、規定回数ちょうどでロックを知らせる
        assert [r.status_code for r in responses[:-1]] == [401] * (self.N - 1)
        assert responses[-1].status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert responses[-1].data['code'] == 'account_locked'
        assert '分後' in responses[-1].data['detail']

    def test_correct_password_is_rejected_while_locked(self, api_client):
        UserFactory(email=self.EMAIL)
        self._fail(api_client, self.N)
        res = self._login(api_client, PASSWORD)
        assert res.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert 'access' not in res.data
        # ロック中の試行は「失敗」ではなく「ロック中の拒否」として記録（ロックが延び続けないように）
        assert LoginLog.objects.filter(event='locked').count() == 1
        assert LoginLog.objects.filter(event='failed').count() == self.N

    def test_success_resets_the_counter(self, api_client):
        UserFactory(email=self.EMAIL)
        self._fail(api_client, self.N - 1)
        assert self._login(api_client, PASSWORD).status_code == status.HTTP_200_OK
        # 成功で数え直しになるので、もう一度（規定回数 − 1）回失敗してもロックされない
        assert [r.status_code for r in self._fail(api_client, self.N - 1)] == [401] * (self.N - 1)

    def test_lock_expires_automatically(self, api_client):
        from datetime import timedelta
        from django.utils import timezone
        UserFactory(email=self.EMAIL)
        self._fail(api_client, self.N)
        assert lockout.locked_until(self.EMAIL) is not None
        # ロック時間 + 1 分後の時刻で判定すると、ロックは解けている
        later = timezone.now() + timedelta(minutes=lockout.LOCK_MINUTES + 1)
        assert lockout.locked_until(self.EMAIL, now=later) is None

    def test_slow_failures_do_not_lock(self, api_client):
        """間隔の空いた失敗（10 分おきに規定回数）は、15 分の幅に収まらないので連続失敗とみなさない"""
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.now()
        for minutes_ago in range(0, self.N * 10, 10):
            log = LoginLog.objects.create(email=self.EMAIL, event='failed')
            LoginLog.objects.filter(pk=log.pk).update(timestamp=now - timedelta(minutes=minutes_ago))
        assert lockout.locked_until(self.EMAIL) is None

    def test_unknown_email_is_locked_too(self, api_client):
        """未登録のアドレスでも同じ動きにする（登録済みかどうかを外から判別できないように）"""
        responses = self._fail(api_client, self.N)
        assert responses[-1].status_code == status.HTTP_429_TOO_MANY_REQUESTS

    def test_other_accounts_are_not_affected(self, api_client):
        UserFactory(email=self.EMAIL)
        UserFactory(email='hanako@example.com')
        self._fail(api_client, self.N)
        res = api_client.post(LOGIN_URL, {'email': 'hanako@example.com', 'password': PASSWORD}, format='json')
        assert res.status_code == status.HTTP_200_OK

    def test_admin_can_list_and_unlock(self, api_client, admin_client):
        UserFactory(email=self.EMAIL)
        self._fail(api_client, self.N)

        res = admin_client.get(BASE + 'locked-accounts/')
        assert [a['email'] for a in res.data['accounts']] == [self.EMAIL]

        res = admin_client.post(BASE + 'locked-accounts/', {'email': self.EMAIL}, format='json')
        assert res.status_code == status.HTTP_200_OK
        log = LoginLog.objects.get(event='unlock')
        assert '解除者' in log.note

        # 解除後はすぐログインでき、一覧からも消える
        assert self._login(APIClient(), PASSWORD).status_code == status.HTTP_200_OK
        assert admin_client.get(BASE + 'locked-accounts/').data['accounts'] == []

    def test_unlock_requires_admin_and_a_locked_account(self, auth_client, admin_client):
        assert auth_client.get(BASE + 'locked-accounts/').status_code == status.HTTP_403_FORBIDDEN
        assert auth_client.post(BASE + 'locked-accounts/', {'email': self.EMAIL}).status_code == status.HTTP_403_FORBIDDEN
        res = admin_client.post(BASE + 'locked-accounts/', {'email': self.EMAIL}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
