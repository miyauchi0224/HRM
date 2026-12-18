from rest_framework.routers import DefaultRouter
from .views import LeaveBalanceViewSet, LeaveRequestViewSet
from .obligation_views import LeaveObligationViewSet

router = DefaultRouter()
router.register('balances', LeaveBalanceViewSet, basename='leave-balance')
router.register('requests', LeaveRequestViewSet, basename='leave-request')
# 年5日取得チェック（/api/v1/leave/obligation/...）
router.register('obligation', LeaveObligationViewSet, basename='leave-obligation')

urlpatterns = router.urls
