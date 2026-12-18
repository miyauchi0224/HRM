from rest_framework.routers import DefaultRouter
from .views import BalanceItemViewSet, FinanceEntryViewSet, ReportViewSet

router = DefaultRouter()
router.register('entries',  FinanceEntryViewSet, basename='finance-entry')
router.register('balances', BalanceItemViewSet,  basename='finance-balance')
router.register('reports',  ReportViewSet,       basename='finance-report')

urlpatterns = router.urls
