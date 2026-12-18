from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import AccountItemViewSet, ExpenseRequestViewSet
from .ai_views import ReceiptReadView

router = DefaultRouter()
router.register('account-items', AccountItemViewSet, basename='account-item')
router.register('requests',      ExpenseRequestViewSet, basename='expense-request')

urlpatterns = [
    # 領収書の AI 読み取り（候補を返すだけで保存はしない）
    path('receipt-read/', ReceiptReadView.as_view(), name='expense-receipt-read'),
] + router.urls
