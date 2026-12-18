"""
finance/tests.py
================
経営管理（PL・BS）のテスト。

- TestCalc*      : calc.py の純粋関数（DB 不要）
- Test*API       : 権限・CRUD・集計レポート（DB 使用）
"""
from datetime import date

import pytest
from rest_framework import status

from conftest import EmployeeFactory, ExpenseRequestFactory, UserFactory
from apps.assets.models import Asset
from apps.finance import calc
from apps.finance.models import BalanceItem, FinanceEntry
from apps.salary.models import Payslip

ENTRY_BASE   = '/api/v1/finance/entries/'
BALANCE_BASE = '/api/v1/finance/balances/'
PL_URL       = '/api/v1/finance/reports/pl/'
BS_URL       = '/api/v1/finance/reports/bs/'


@pytest.fixture
def accounting_client(api_client):
    """経理として認証済みの APIクライアント"""
    user = UserFactory(role='accounting', roles=['accounting'])
    EmployeeFactory(user=user)
    api_client.force_authenticate(user=user)
    return api_client


def rows_by_key(response):
    """レポートの rows を {key: values} に変換する（テストで値を取り出しやすくするため）"""
    return {r['key']: r['values'] for r in response.data['rows']}


# ─────────────────────────────────────────────────────────────────────────────
# 純粋関数のテスト（DB 不要）
# ─────────────────────────────────────────────────────────────────────────────

class TestCalcPeriods:
    def test_fiscal_year_starts_in_april(self):
        assert calc.fiscal_year_of(2026, 4) == 2026
        assert calc.fiscal_year_of(2027, 3) == 2026

    def test_fiscal_months(self):
        months = calc.fiscal_months(2026)
        assert len(months) == 12
        assert months[0] == (2026, 4)
        assert months[-1] == (2027, 3)


class TestCalcDepreciation:
    def test_monthly_amount(self):
        # 120,000円 ÷ 4年（48か月）= 月 2,500円
        assert calc.monthly_depreciation(120000, (2026, 4), 4, (2026, 4)) == 2500

    def test_no_depreciation_before_purchase(self):
        assert calc.monthly_depreciation(120000, (2026, 4), 4, (2026, 3)) == 0
        assert calc.book_value(120000, (2026, 4), 4, (2026, 3)) == 0

    def test_book_value_after_one_year(self):
        assert calc.accumulated_depreciation(120000, (2026, 4), 4, (2027, 3)) == 30000
        assert calc.book_value(120000, (2026, 4), 4, (2027, 3)) == 90000

    def test_fully_depreciated(self):
        assert calc.book_value(120000, (2026, 4), 4, (2040, 1)) == 0

    def test_without_useful_life_keeps_purchase_price(self):
        assert calc.book_value(120000, (2026, 4), None, (2030, 3)) == 120000

    def test_rounding_sums_to_purchase_price(self):
        # 割り切れない金額でも、全期間の償却費の合計は購入金額と一致する
        total = 0
        for i in range(40):
            idx = calc.ym_index(2026, 1) + i
            total += calc.monthly_depreciation(100000, (2026, 1), 3, (idx // 12, idx % 12 + 1))
        assert total == 100000


class TestCalcRows:
    def test_pl_profits(self):
        data = [{
            'sales': {'受託開発': 1000}, 'cogs': {'外注費': 300},
            'sga': {'給与手当': 200, '地代家賃': 100},
            'non_op_income': {'受取利息': 10}, 'non_op_expense': {'支払利息': 20},
            'extra_loss': {'固定資産除却損': 5}, 'tax': {'法人税等': 100},
        }, {}]
        rows = {r['key']: r for r in calc.build_pl_rows(data, {('sga', '給与手当')})}
        assert rows['gross_profit']['values'] == [700, 0]
        assert rows['operating_profit']['values'] == [400, 0]
        assert rows['ordinary_profit']['values'] == [390, 0]
        assert rows['pretax_profit']['values'] == [385, 0]
        assert rows['net_income']['values'] == [285, 0]
        assert rows['sga:給与手当']['auto'] is True
        assert rows['sga:地代家賃']['auto'] is False

    def test_bs_carry_forward_and_balance(self):
        snapshots = [
            (calc.ym_index(2026, 4), 'current_asset', '現金預金', 500),
            (calc.ym_index(2026, 6), 'current_asset', '現金預金', 800),
            (calc.ym_index(2026, 4), 'fixed_liability', '長期借入金', 300),
            (calc.ym_index(2026, 4), 'capital', '資本金', 100),
        ]
        may = calc.resolve_balances(snapshots, calc.ym_index(2026, 5))   # 4月の残高を繰り越す
        jun = calc.resolve_balances(snapshots, calc.ym_index(2026, 6))   # 6月の入力で上書き
        assert may['current_asset']['現金預金'] == 500
        assert jun['current_asset']['現金預金'] == 800
        assert calc.resolve_balances(snapshots, calc.ym_index(2026, 3)) == {}

        rows = {r['key']: r for r in calc.build_bs_rows([may, jun])}
        assert rows['total_assets']['values'] == [500, 800]
        assert rows['net_assets']['values'] == [200, 500]
        assert rows['retained_earnings']['values'] == [100, 400]
        # 貸借一致: 資産合計 = 負債・純資産合計
        assert rows['total_liabilities_net_assets']['values'] == rows['total_assets']['values']

    def test_csv_lines(self):
        rows = calc.build_pl_rows([{'sales': {'受託開発': 1000}}])
        lines = calc.rows_to_csv_lines([{'label': '2026/4'}], rows)
        assert lines[0] == ['科目', '2026/4']
        assert lines[1] == ['売上高', 1000]
        assert lines[2] == ['　受託開発', 1000]


# ─────────────────────────────────────────────────────────────────────────────
# API のテスト
# ─────────────────────────────────────────────────────────────────────────────

ENTRY_PAYLOAD = {
    'date': '2026-05-20', 'category': 'sales', 'subject': '受託開発',
    'amount': 1000000, 'counterparty': '株式会社サンプル',
}


@pytest.mark.django_db
class TestFinanceEntryAPI:
    def test_unauthenticated_returns_401(self, api_client):
        assert api_client.get(ENTRY_BASE).status_code == status.HTTP_401_UNAUTHORIZED

    def test_employee_cannot_view(self, auth_client):
        assert auth_client.get(ENTRY_BASE).status_code == status.HTTP_403_FORBIDDEN

    def test_manager_can_view_but_not_create(self, manager_client):
        assert manager_client.get(ENTRY_BASE).status_code == status.HTTP_200_OK
        res = manager_client.post(ENTRY_BASE, ENTRY_PAYLOAD, format='json')
        assert res.status_code == status.HTTP_403_FORBIDDEN

    def test_accounting_can_create(self, accounting_client):
        res = accounting_client.post(ENTRY_BASE, ENTRY_PAYLOAD, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        entry = FinanceEntry.objects.get(id=res.data['id'])
        assert entry.created_by is not None
        assert '受託開発' in str(entry)

    def test_list_is_filtered_by_fiscal_year(self, accounting_client):
        FinanceEntry.objects.create(date=date(2026, 5, 20), category='sales', subject='A', amount=100)
        FinanceEntry.objects.create(date=date(2027, 3, 31), category='sales', subject='B', amount=100)
        FinanceEntry.objects.create(date=date(2027, 4, 1), category='sales', subject='C', amount=100)
        res = accounting_client.get(ENTRY_BASE, {'fiscal_year': 2026})
        assert sorted(e['subject'] for e in res.data) == ['A', 'B']

    def test_delete_is_soft_delete(self, accounting_client):
        entry = FinanceEntry.objects.create(date=date(2026, 5, 20), category='sales', subject='A', amount=100)
        res = accounting_client.delete(f'{ENTRY_BASE}{entry.id}/')
        assert res.status_code == status.HTTP_204_NO_CONTENT
        assert not FinanceEntry.objects.filter(id=entry.id).exists()          # 通常の検索では見えない
        assert FinanceEntry.all_objects.filter(id=entry.id).exists()          # DB には残っている


@pytest.mark.django_db
class TestBalanceItemAPI:
    PAYLOAD = {'year': 2026, 'month': 4, 'category': 'current_asset', 'name': '現金預金', 'amount': 5000000}

    def test_create_and_reject_duplicate(self, accounting_client):
        res = accounting_client.post(BALANCE_BASE, self.PAYLOAD, format='json')
        assert res.status_code == status.HTTP_201_CREATED
        # 同じ年月・区分・名称は二重登録できない
        res = accounting_client.post(BALANCE_BASE, self.PAYLOAD, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_update_amount(self, accounting_client):
        item = BalanceItem.objects.create(**self.PAYLOAD)
        res = accounting_client.patch(f'{BALANCE_BASE}{item.id}/', {'amount': 6000000}, format='json')
        assert res.status_code == status.HTTP_200_OK
        item.refresh_from_db()
        assert item.amount == 6000000

    def test_invalid_month(self, accounting_client):
        res = accounting_client.post(BALANCE_BASE, {**self.PAYLOAD, 'month': 13}, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_employee_forbidden(self, auth_client):
        assert auth_client.get(BALANCE_BASE).status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestReportAPI:
    def test_employee_forbidden(self, auth_client):
        assert auth_client.get(PL_URL).status_code == status.HTTP_403_FORBIDDEN
        assert auth_client.get(BS_URL).status_code == status.HTTP_403_FORBIDDEN

    def test_pl_monthly_includes_auto_sources(self, manager_client):
        # 手入力: 2026年5月の売上と家賃
        FinanceEntry.objects.create(date=date(2026, 5, 20), category='sales', subject='受託開発', amount=1000000)
        FinanceEntry.objects.create(date=date(2026, 5, 31), category='sga', subject='地代家賃', amount=100000)
        # 自動: 承認済みの経費は集計され、申請中の経費は集計されない
        ExpenseRequestFactory(status='approved', amount=3000, expense_date=date(2026, 5, 10))
        ExpenseRequestFactory(status='pending', amount=9999, expense_date=date(2026, 5, 11))
        # 自動: 確定済みの給与明細は集計され、計算中のものは集計されない
        Payslip.objects.create(employee=EmployeeFactory(), year=2026, month=5,
                               gross_salary=300000, status='confirmed')
        Payslip.objects.create(employee=EmployeeFactory(), year=2026, month=5,
                               gross_salary=777777, status='draft')

        res = manager_client.get(PL_URL, {'fiscal_year': 2026, 'unit': 'month'})
        assert res.status_code == status.HTTP_200_OK
        assert len(res.data['periods']) == 12
        assert res.data['periods'][1]['key'] == '2026-05'

        rows = rows_by_key(res)
        may = 1   # 4月始まりなので 5月は2列目
        assert rows['sales'][may] == 1000000
        assert rows['sga'][may] == 100000 + 3000 + 300000
        assert rows['sga:給与手当'][may] == 300000
        assert rows['operating_profit'][may] == 1000000 - 403000
        assert rows['sales'][0] == 0   # 4月は取引なし

    def test_pl_yearly(self, manager_client):
        FinanceEntry.objects.create(date=date(2026, 5, 20), category='sales', subject='A', amount=100)
        FinanceEntry.objects.create(date=date(2027, 3, 31), category='sales', subject='A', amount=200)
        FinanceEntry.objects.create(date=date(2025, 4, 1), category='sales', subject='A', amount=50)
        res = manager_client.get(PL_URL, {'fiscal_year': 2026, 'unit': 'year', 'years': 3})
        assert [p['key'] for p in res.data['periods']] == ['2024', '2025', '2026']
        assert rows_by_key(res)['sales'] == [0, 50, 300]

    def test_bs_includes_asset_ledger_and_balances(self, manager_client):
        BalanceItem.objects.create(year=2026, month=4, category='current_asset', name='現金預金', amount=500000)
        BalanceItem.objects.create(year=2026, month=4, category='fixed_liability', name='長期借入金', amount=200000)
        BalanceItem.objects.create(year=2026, month=4, category='capital', name='資本金', amount=100000)
        # 120,000円・耐用年数4年 → 2026年4月末の帳簿価額は 117,500円
        Asset.objects.create(asset_number='PC-T01', name='ノートPC', purchase_price=120000,
                             purchase_date=date(2026, 4, 1), useful_life_years=4)

        res = manager_client.get(BS_URL, {'fiscal_year': 2026, 'unit': 'month'})
        assert res.status_code == status.HTTP_200_OK
        rows = rows_by_key(res)
        assert rows['fixed_asset'][0] == 117500
        assert rows['total_assets'][0] == 617500
        assert rows['total_liabilities'][0] == 200000
        assert rows['net_assets'][0] == 417500
        assert rows['retained_earnings'][0] == 317500
        # 5月は現金預金が繰り越され、固定資産はさらに 2,500円 減る
        assert rows['current_asset'][1] == 500000
        assert rows['fixed_asset'][1] == 115000

    def test_csv_export(self, manager_client):
        FinanceEntry.objects.create(date=date(2026, 5, 20), category='sales', subject='受託開発', amount=100)
        res = manager_client.get(PL_URL, {'fiscal_year': 2026, 'export': 'csv'})
        assert res.status_code == status.HTTP_200_OK
        assert res['Content-Type'].startswith('text/csv')
        body = res.content.decode('utf-8-sig')
        assert '売上高' in body
        assert '受託開発' in body

    def test_invalid_params_return_400(self, manager_client):
        assert manager_client.get(PL_URL, {'unit': 'week'}).status_code == status.HTTP_400_BAD_REQUEST
        assert manager_client.get(PL_URL, {'fiscal_year': 'abc'}).status_code == status.HTTP_400_BAD_REQUEST
