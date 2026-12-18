"""
expense/ai_views.py
===================
経費の領収書読み取り API。

POST /api/v1/expense/receipt-read/   （multipart/form-data、項目名 file）
  → 読み取り結果（候補）の JSON を返すだけで、経費申請は保存しない。
"""
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsNotCustomer
from apps.ai_assistant.services import AIServiceError, get_user_anthropic_client
from .receipt_ai import read_receipt, validate_receipt_file


class ReceiptReadView(APIView):
    """領収書（画像・PDF）を AI で読み取り、申請フォームの入力候補を返す"""
    permission_classes = [IsNotCustomer]
    # MultiPartParser: ファイル付きフォーム（multipart）を受け取るための DRF の部品
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        try:
            # ① ファイル検証 → ② 本人の API キー確認 → ③ AI 呼び出しの順。
            #    キー未登録でもファイルの誤りは先に伝えられるよう、検証を先に行う。
            data, media_type = validate_receipt_file(request.FILES.get('file'))
            client = get_user_anthropic_client(request.user)
            result = read_receipt(client, data, media_type)
        except AIServiceError as e:
            return Response(e.as_response_data(), status=e.http_status)
        return Response(result)
