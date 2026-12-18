"""
finance/views.py
================
経営管理（PL・BS）の API。

  GET/POST          /api/v1/finance/entries/        取引（売上・費用）の一覧・登録
  GET/PATCH/DELETE  /api/v1/finance/entries/{id}/
  GET/POST          /api/v1/finance/balances/       月末残高（BS）の一覧・登録
  GET/PATCH/DELETE  /api/v1/finance/balances/{id}/
  GET               /api/v1/finance/reports/pl/     PL（損益計算書）
  GET               /api/v1/finance/reports/bs/     BS（貸借対照表）

レポートの共通パラメータ
  fiscal_year : 会計年度（省略時は今年度）
  unit        : month（月次・既定） / year（年次）
  years       : 年次のときに何年度ぶん並べるか（既定5、最大10）
  export=csv  : CSV ファイルとしてダウンロード
"""
import csv
import io
from datetime import date

from django.http import HttpResponse
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounts.permissions import IsAccounting
from apps.common.mixins import SoftDeleteViewSetMixin

from . import calc, services
from .models import BalanceItem, FinanceEntry
from .permissions import IsFinanceViewer
from .serializers import BalanceItemSerializer, FinanceEntrySerializer

WRITE_METHODS = ('POST', 'PUT', 'PATCH', 'DELETE')


def _int_param(request, name, default, min_value, max_value):
    """クエリパラメータを整数として読む。不正な値は 400 エラーにする。"""
    raw = request.query_params.get(name)
    if raw in (None, ''):
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValidationError({name: '整数で指定してください。'})
    if not min_value <= value <= max_value:
        raise ValidationError({name: f'{min_value}〜{max_value} の範囲で指定してください。'})
    return value


class _FinanceBaseViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    """取引・残高で共通の設定（閲覧=管理職以上 / 登録・編集・削除=経理以上）"""
    pagination_class = None   # 年度で絞り込むため件数は限られる。集計画面で全件ほしいのでページ分割しない

    def get_permissions(self):
        if self.request.method in WRITE_METHODS:
            return [IsAccounting()]
        return [IsFinanceViewer()]

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)


class FinanceEntryViewSet(_FinanceBaseViewSet):
    queryset = FinanceEntry.objects.all()
    serializer_class = FinanceEntrySerializer

    def get_queryset(self):
        qs = super().get_queryset()
        # 一覧のときだけ会計年度で絞り込む（詳細・更新・削除は ID で特定するので絞らない）
        if self.action == 'list':
            fiscal_year = _int_param(self.request, 'fiscal_year', services.current_fiscal_year(), 1900, 2999)
            months = calc.fiscal_months(fiscal_year)
            (sy, sm), (ey, em) = months[0], months[-1]
            # 例: 2026年度 → 2026-04-01 以上 2027-04-01 未満
            next_month = date(ey + em // 12, em % 12 + 1, 1)
            qs = qs.filter(date__gte=date(sy, sm, 1), date__lt=next_month)
            category = self.request.query_params.get('category')
            if category:
                qs = qs.filter(category=category)
        return qs


class BalanceItemViewSet(_FinanceBaseViewSet):
    queryset = BalanceItem.objects.all()
    serializer_class = BalanceItemSerializer


class ReportViewSet(viewsets.ViewSet):
    """PL・BS の集計レポート（読み取り専用）"""
    permission_classes = [IsFinanceViewer]

    def _respond(self, request, builder, filename):
        fiscal_year = _int_param(request, 'fiscal_year', services.current_fiscal_year(), 1900, 2999)
        years = _int_param(request, 'years', 5, 1, 10)
        unit = request.query_params.get('unit', 'month')
        if unit not in ('month', 'year'):
            raise ValidationError({'unit': 'month または year を指定してください。'})

        report = builder(fiscal_year, unit, years)

        # ※ DRF は ?format= を特別扱いするため、CSV 出力の指定には export を使う
        if request.query_params.get('export') == 'csv':
            buf = io.StringIO()
            csv.writer(buf).writerows(calc.rows_to_csv_lines(report['periods'], report['rows']))
            # utf-8-sig（BOM付き）にすると Excel で開いても文字化けしない
            response = HttpResponse(buf.getvalue().encode('utf-8-sig'), content_type='text/csv; charset=utf-8')
            response['Content-Disposition'] = f'attachment; filename="{filename}_{fiscal_year}_{unit}.csv"'
            return response
        return Response(report)

    @action(detail=False, methods=['get'], url_path='pl')
    def pl(self, request):
        """GET /api/v1/finance/reports/pl/ — 損益計算書"""
        return self._respond(request, services.build_pl_report, 'pl')

    @action(detail=False, methods=['get'], url_path='bs')
    def bs(self, request):
        """GET /api/v1/finance/reports/bs/ — 貸借対照表"""
        return self._respond(request, services.build_bs_report, 'bs')
