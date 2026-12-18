from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views, views_closing, views_cost

router = DefaultRouter()
router.register('projects',              views.ProjectViewSet,            basename='project')
router.register('project-tasks',         views.ProjectTaskViewSet,        basename='project-task')
router.register('modification-requests', views.AttendanceModRequestViewSet, basename='attendance-mod')
# 月締め・原価管理（'' で登録している AttendanceViewSet より前に書くこと。
# 後ろに書くと 'closings' などが勤怠レコードの ID として解釈されてしまう）
router.register('closings',              views_closing.MonthlyClosingViewSet,   basename='attendance-closing')
router.register('project-costs',         views_cost.ProjectCostViewSet,         basename='project-cost')
router.register('hourly-rates',          views_cost.EmployeeHourlyRateViewSet,  basename='hourly-rate')
router.register('',                      views.AttendanceViewSet,          basename='attendance')

urlpatterns = [path('', include(router.urls))]
