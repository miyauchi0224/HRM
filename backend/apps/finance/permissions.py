from rest_framework.permissions import IsAuthenticated


class IsFinanceViewer(IsAuthenticated):
    """
    経営数値（PL・BS）を閲覧できる人。
    管理職以上（manager / hr / accounting / admin）のみ許可。
    登録・編集・削除は views 側でさらに IsAccounting（経理以上）に絞る。
    """
    message = '経営数値の閲覧には管理職以上の権限が必要です。'

    def has_permission(self, request, view):
        return super().has_permission(request, view) and request.user.is_manager
