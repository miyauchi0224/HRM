from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
# 注意: '' （社員本体）より先に登録する。後ろに書くと 'personnel-changes' が
# 社員ID（<pk>）として解釈されてしまい、404 になる。
router.register('personnel-changes', views.PersonnelChangeViewSet, basename='personnel-change')
router.register('retirements', views.RetirementProcedureViewSet, basename='retirement')
router.register('', views.EmployeeViewSet, basename='employee')

urlpatterns = [path('', include(router.urls))]
