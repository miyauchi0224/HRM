from django.contrib import admin
from .models import AccessLog, AuditLog, LoginLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ['timestamp', 'user', 'action', 'model_name', 'object_id', 'object_repr', 'ip_address']
    list_filter  = ['action', 'app_label', 'model_name']
    search_fields = ['user__email', 'object_repr', 'object_id']
    readonly_fields = ['timestamp', 'user', 'action', 'app_label', 'model_name', 'object_id', 'object_repr', 'changes', 'ip_address']
    ordering = ['-timestamp']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class _ReadOnlyLogAdmin(admin.ModelAdmin):
    """ログは改ざん防止のため、管理サイトからも追加・変更・削除できないようにする"""
    ordering = ['-timestamp']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(LoginLog)
class LoginLogAdmin(_ReadOnlyLogAdmin):
    list_display  = ['timestamp', 'email', 'event', 'ip_address']
    list_filter   = ['event']
    search_fields = ['email', 'ip_address']


@admin.register(AccessLog)
class AccessLogAdmin(_ReadOnlyLogAdmin):
    list_display  = ['timestamp', 'user', 'method', 'path', 'status_code', 'duration_ms']
    list_filter   = ['method', 'resource']
    search_fields = ['user__email', 'path']
