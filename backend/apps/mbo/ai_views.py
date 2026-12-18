"""
mbo/ai_views.py
===============
日報から月報の下書きを作成する API。

POST /api/v1/mbo/report-draft/
  リクエスト: { "month": "2026-12", "goal_id": "<目標のUUID>（省略可）" }
  → 下書きの JSON を返すだけで、月報は保存しない。
"""
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsNotCustomer
from apps.ai_assistant.services import AIServiceError, get_user_anthropic_client
from .models import MBOGoal
from .report_draft_ai import collect_materials, generate_draft, parse_month


class MonthlyReportDraftView(APIView):
    """対象月の本人の日報などを材料に、AI が月報の下書きを作る"""
    permission_classes = [IsNotCustomer]

    def post(self, request):
        # 社員情報が無いユーザー（システム用アカウントなど）は日報を持たない
        employee = getattr(request.user, 'employee', None)
        if employee is None:
            return Response({'error': '社員情報が登録されていないため利用できません。', 'code': 'no_employee'},
                            status=status.HTTP_400_BAD_REQUEST)

        try:
            month_start = parse_month(request.data.get('month'))

            # 目標は「本人の目標」だけを受け付ける（上司であっても他人の目標では作らない）
            goal = None
            goal_id = request.data.get('goal_id')
            if goal_id:
                try:
                    goal = MBOGoal.objects.filter(id=goal_id, employee=employee).first()
                except (DjangoValidationError, ValueError):
                    goal = None  # UUID として不正な文字列
                if goal is None:
                    return Response({'error': '目標が見つかりません。', 'code': 'goal_not_found'},
                                    status=status.HTTP_404_NOT_FOUND)

            # 日報が 0 件ならここで止める（API キーが未登録でも先に分かるようにする）
            materials = collect_materials(employee, month_start, goal)
            client = get_user_anthropic_client(request.user)
            result = generate_draft(client, materials)
        except AIServiceError as e:
            return Response(e.as_response_data(), status=e.http_status)
        return Response(result)
