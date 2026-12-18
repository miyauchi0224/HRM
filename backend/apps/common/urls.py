from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

# システム管理者向けログ API（config/urls.py で /api/v1/system-logs/ に割り当て）
router = DefaultRouter()
router.register('login-logs',  views.LoginLogViewSet,  basename='login-log')
router.register('access-logs', views.AccessLogViewSet, basename='access-log')
router.register('audit-logs',  views.AuditLogViewSet,  basename='audit-log')

urlpatterns = [
    path('summary/', views.SummaryView.as_view(),   name='system-logs-summary'),
    path('users/',   views.UserUsageView.as_view(), name='system-logs-users'),
    path('locked-accounts/', views.LockedAccountsView.as_view(), name='system-logs-locked-accounts'),
    path('', include(router.urls)),
]
