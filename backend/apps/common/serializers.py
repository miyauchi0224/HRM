"""
common/serializers.py
=====================
システム管理者向けログ API のシリアライザー（モデル → JSON の変換）。

画面でそのまま表示できるよう、ユーザー名や「機能」「操作」の日本語名も一緒に返す。
"""
from rest_framework import serializers

from .models import AccessLog, AuditLog, LoginLog

# API のパス（/api/v1/<ここ>/…）やアプリ名 → 画面に出す機能名
RESOURCE_LABELS = {
    'auth': '認証・アカウント', 'accounts': '認証・アカウント',
    'employees': '社員情報', 'attendance': '出退勤・プロジェクト', 'leave': '有給・休暇',
    'mbo': '目標管理', 'salary': '給与', 'expense': '経費', 'skills': '資格',
    'notifications': '通知', 'todo': 'TODO／日報', 'intra': 'イントラ', 'approval': '電子稟議',
    'chat': 'チャット', 'recruitment': '採用管理', 'assets': '資産管理', 'evaluation': '360度評価',
    'learning': '研修・e-Learning', 'analytics': '分析ダッシュボード', 'ai': 'AIアシスタント',
    'ai_assistant': 'AIアシスタント', 'onboarding': 'オンボーディング', 'documents': 'ドキュメント',
    'stress-check': 'ストレスチェック', 'stress_check': 'ストレスチェック',
    'calendar': 'カレンダー', 'calendar_sync': 'カレンダー', 'compliance': 'コンプライアンス',
    'finance': '経営管理', 'system-logs': 'システムログ', 'common': '共通',
}

# HTTP メソッド → 利用者にとっての「操作」
METHOD_LABELS = {'GET': '閲覧', 'POST': '登録・実行', 'PUT': '更新', 'PATCH': '更新', 'DELETE': '削除'}


def resource_label(resource):
    """機能の日本語名。対応表に無いものはそのまま返す。"""
    return RESOURCE_LABELS.get(resource, resource)


def user_display_name(user):
    """ユーザーの表示名。社員情報があれば氏名、無ければメールアドレス。"""
    if user is None:
        return ''
    employee = getattr(user, 'employee', None)
    return employee.full_name if employee else user.email


class _UserFieldsMixin(serializers.Serializer):
    """ログ共通: 操作したユーザーの ID・氏名・メールアドレスを付ける"""
    user_id    = serializers.SerializerMethodField()
    user_name  = serializers.SerializerMethodField()
    user_email = serializers.SerializerMethodField()

    def get_user_id(self, obj):
        return str(obj.user_id) if obj.user_id else None

    def get_user_name(self, obj):
        return user_display_name(obj.user)

    def get_user_email(self, obj):
        return obj.user.email if obj.user else ''


class LoginLogSerializer(_UserFieldsMixin, serializers.ModelSerializer):
    event_label = serializers.CharField(source='get_event_display', read_only=True)

    class Meta:
        model  = LoginLog
        fields = ['id', 'timestamp', 'user_id', 'user_name', 'user_email', 'email',
                  'event', 'event_label', 'ip_address', 'user_agent', 'note']


class AccessLogSerializer(_UserFieldsMixin, serializers.ModelSerializer):
    resource_label = serializers.SerializerMethodField()
    method_label   = serializers.SerializerMethodField()

    class Meta:
        model  = AccessLog
        fields = ['id', 'timestamp', 'user_id', 'user_name', 'user_email',
                  'method', 'method_label', 'path', 'resource', 'resource_label',
                  'status_code', 'duration_ms', 'ip_address']

    def get_resource_label(self, obj):
        return resource_label(obj.resource)

    def get_method_label(self, obj):
        return METHOD_LABELS.get(obj.method, obj.method)


class AuditLogSerializer(_UserFieldsMixin, serializers.ModelSerializer):
    action_label   = serializers.CharField(source='get_action_display', read_only=True)
    resource_label = serializers.SerializerMethodField()

    class Meta:
        model  = AuditLog
        fields = ['id', 'timestamp', 'user_id', 'user_name', 'user_email',
                  'action', 'action_label', 'app_label', 'resource_label', 'model_name',
                  'object_id', 'object_repr', 'changes', 'ip_address']

    def get_resource_label(self, obj):
        return resource_label(obj.app_label)
