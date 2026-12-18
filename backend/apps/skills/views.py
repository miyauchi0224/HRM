import csv
import io
from datetime import date, timedelta
from django.http import FileResponse, HttpResponse
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser
from apps.accounts.permissions import IsNotCustomer
from rest_framework.response import Response

from .models import Skill
from .serializers import SkillSerializer
from . import services
from apps.common.mixins import SoftDeleteViewSetMixin


class SkillViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    serializer_class   = SkillSerializer
    permission_classes = [IsNotCustomer]

    def get_queryset(self):
        user = self.request.user
        qs   = Skill.objects.select_related('employee')
        if user.is_manager:
            emp_id = self.request.query_params.get('employee_id')
            if emp_id:
                return qs.filter(employee_id=emp_id)
            return qs
        return qs.filter(employee__user=user)

    def perform_create(self, serializer):
        serializer.save(employee=self.request.user.employee)

    @action(detail=False, methods=['get'], url_path='expiry-alert')
    def expiry_alert(self, request):
        """
        GET /api/v1/skills/expiry-alert/
        有効期限が90日以内のスキル・資格一覧を返す
        """
        threshold = date.today() + timedelta(days=90)
        qs = Skill.objects.filter(
            expiry_date__isnull=False,
            expiry_date__lte=threshold,
            expiry_date__gte=date.today(),
        )
        if not request.user.is_manager:
            qs = qs.filter(employee__user=request.user)

        # ※ 以前はここで通知も送っていたが、画面を開くたびに同じ通知が重複するため廃止。
        #    通知は notify_skill_expiry（管理コマンド）と notify-expiry API に一本化した。
        return Response(SkillSerializer(qs, many=True, context={'request': request}).data)

    @action(detail=False, methods=['post'], url_path='notify-expiry')
    def notify_expiry(self, request):
        """
        POST /api/v1/skills/notify-expiry/
        資格の期限通知（90日前・30日前・期限切れ）を手動実行する。人事のみ。
        管理コマンド notify_skill_expiry と同じ処理。body: {"dry_run": true}（省略可）
        """
        if not request.user.is_hr:
            return Response({'error': '人事担当以上の権限が必要です'}, status=status.HTTP_403_FORBIDDEN)
        dry_run = request.data.get('dry_run') in (True, 'true', '1', 1)
        return Response(services.send_expiry_notifications(dry_run=dry_run))

    # ----- 技術者検索 -----
    def _search_engineers(self, request):
        """クエリパラメータを読み取り、技術者検索を実行する（一覧と CSV の共通処理）"""
        params = request.query_params
        # ?skill_name=技術士,RCCM でも ?skill_name=技術士&skill_name=RCCM でも受け付ける
        terms = services.split_terms(params.getlist('skill_name'))
        conditions = {
            'terms':      terms,
            'category':   params.get('category', '').strip(),
            'level':      params.get('level', '').strip(),
            'department': params.get('department', '').strip(),
            'valid_only': params.get('valid_only') in ('true', '1'),
        }
        return conditions, services.search_engineers(**conditions)

    @action(detail=False, methods=['get'], url_path='engineer-search')
    def engineer_search(self, request):
        """
        GET /api/v1/skills/engineer-search/?skill_name=技術士,RCCM&category=certificate&level=&department=&valid_only=true
        資格から技術者（社員）を探す。管理職以上のみ。
        資格名は部分一致、複数指定は AND 検索（すべて持つ社員だけ）。
        """
        if not request.user.is_manager:
            return Response({'error': '管理職以上の権限が必要です'}, status=status.HTTP_403_FORBIDDEN)
        conditions, results = self._search_engineers(request)
        return Response({'conditions': conditions, 'count': len(results), 'results': results})

    @action(detail=False, methods=['get'], url_path='engineer-search/export')
    def engineer_search_export(self, request):
        """
        GET /api/v1/skills/engineer-search/export/?（検索と同じ条件）
        技術者検索の結果を CSV でダウンロードする。1 行 = 1 資格（社員の情報は各行に繰り返す）。
        """
        if not request.user.is_manager:
            return Response({'error': '管理職以上の権限が必要です'}, status=status.HTTP_403_FORBIDDEN)
        _conditions, results = self._search_engineers(request)

        status_label = {'none': '期限なし', 'valid': '有効', 'expiring': 'まもなく期限', 'expired': '期限切れ'}
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['社員番号', '氏名', '部署', '役職', '資格名', 'カテゴリ', 'レベル',
                         '発行機関', '取得日', '有効期限', '期限の状態', '検索条件に一致'])
        for emp in results:
            for s in emp['skills']:
                writer.writerow([
                    emp['employee_number'], emp['employee_name'], emp['department'], emp['position'],
                    s['skill_name'], s['category_display'], s['level'], s['organizer'],
                    s['certified_date'] or '', s['expiry_date'] or '',
                    status_label[s['expiry_status']], '○' if s['matched'] else '',
                ])
        # 先頭に BOM（\ufeff）を付ける: Excel で開いたときの文字化け防止
        response = HttpResponse('\ufeff' + output.getvalue(), content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="engineer_search.csv"'
        return response

    @action(detail=True, methods=['post'], url_path='upload-certificate',
            parser_classes=[MultiPartParser, FormParser])
    def upload_certificate(self, request, pk=None):
        """
        POST /api/v1/skills/{id}/upload-certificate/
        資格の認定証ファイルをアップロード（既存ファイルは上書き）
        """
        skill = self.get_object()
        file = request.FILES.get('file')
        if not file:
            return Response({'error': 'ファイルが指定されていません'}, status=status.HTTP_400_BAD_REQUEST)

        # 既存ファイルがあれば削除
        if skill.certificate_file:
            skill.certificate_file.delete(save=False)

        skill.certificate_file = file
        skill.save(update_fields=['certificate_file'])
        return Response(SkillSerializer(skill, context={'request': request}).data)

    @action(detail=True, methods=['get'], url_path='download-certificate')
    def download_certificate(self, request, pk=None):
        """
        GET /api/v1/skills/{id}/download-certificate/
        認定証ファイルをダウンロード
        """
        skill = self.get_object()
        if not skill.certificate_file:
            return Response({'error': '認定証ファイルが登録されていません'}, status=status.HTTP_404_NOT_FOUND)
        import os
        file_name = os.path.basename(skill.certificate_file.name)
        response = FileResponse(skill.certificate_file.open('rb'))
        response['Content-Disposition'] = f'attachment; filename="{file_name}"'
        return response
