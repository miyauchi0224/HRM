from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import MBOGoalViewSet, MBOReportViewSet, DailyReportViewSet
from .ai_views import MonthlyReportDraftView

router = DefaultRouter()
router.register('goals',    MBOGoalViewSet,    basename='mbo-goal')
router.register('reports',  MBOReportViewSet,  basename='mbo-report')
router.register('daily',    DailyReportViewSet, basename='daily-report')

urlpatterns = [
    # 日報から月報の下書きを AI で作成（下書きを返すだけで保存はしない）
    path('report-draft/', MonthlyReportDraftView.as_view(), name='mbo-report-draft'),
] + router.urls
