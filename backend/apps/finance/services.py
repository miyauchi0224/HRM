"""
finance/services.py
===================
DB からデータを読み込み、calc.py の純粋関数に渡して PL・BS を組み立てる。

データの出どころ
----------------
PL（損益計算書）
  - 手入力の取引              … FinanceEntry（売上・原価・その他の費用など）
  - 経費申請（承認済・精算済）… expense.ExpenseRequest → 販管費（勘定科目名ごと）【自動】
  - 給与明細（確定済）        … salary.Payslip の支給合計 → 販管費「給与手当」【自動】
  - 資産台帳の減価償却費      … assets.Asset（耐用年数つき）→ 販管費「減価償却費」【自動】
BS（貸借対照表）
  - 手入力の月末残高          … BalanceItem（現金預金・借入金・資本金など）
  - 資産台帳の帳簿価額        … assets.Asset → 固定資産「有形固定資産（資産台帳）」【自動】
"""
import calendar
from datetime import date

from django.db.models import Sum
from django.utils import timezone

from apps.assets.models import Asset
from apps.expense.models import ExpenseRequest
from apps.salary.models import Payslip

from . import calc
from .models import BalanceItem, FinanceEntry

# 自動集計で使う科目名
SUBJECT_PAYROLL      = '給与手当'
SUBJECT_DEPRECIATION = '減価償却費'
SUBJECT_ASSET_LEDGER = '有形固定資産（資産台帳）'


def current_ym():
    """今日の (年, 月)"""
    today = timezone.localdate()
    return (today.year, today.month)


def current_fiscal_year():
    return calc.fiscal_year_of(*current_ym())


def build_periods(fiscal_year, unit, years=5):
    """
    表の「列」になる期間のリストを作る。

    unit='month' : 指定年度の12か月（月次）
    unit='year'  : 指定年度までの直近 years 年度（年次）
    """
    now_idx = calc.ym_index(*current_ym())
    periods = []
    if unit == 'year':
        for fy in range(fiscal_year - years + 1, fiscal_year + 1):
            months = calc.fiscal_months(fy)
            periods.append({'key': str(fy), 'label': f'{fy}年度', 'months': months})
    else:
        for y, m in calc.fiscal_months(fiscal_year):
            periods.append({'key': f'{y}-{m:02d}', 'label': f'{y}/{m}', 'months': [(y, m)]})
    for p in periods:
        # まだ始まっていない期間（未来）かどうか。画面で薄く表示し、グラフからは除く。
        p['is_future'] = calc.ym_index(*p['months'][0]) > now_idx
    return periods


def _load_assets():
    """減価償却・帳簿価額の計算対象になる資産を [(購入金額, (購入年, 購入月), 耐用年数), ...] で返す"""
    assets = []
    qs = (Asset.objects
          .filter(purchase_price__gt=0)
          .exclude(status=Asset.Status.DISPOSED)   # 廃棄済みは対象外（廃棄日を持たないための簡易扱い）
          .values('purchase_price', 'purchase_date', 'created_at', 'useful_life_years'))
    for a in qs:
        # 購入日が未入力の資産は、台帳に登録した日を購入日とみなす
        d = a['purchase_date'] or timezone.localtime(a['created_at']).date()
        assets.append((a['purchase_price'], (d.year, d.month), a['useful_life_years']))
    return assets


def _load_pl_month_buckets(months):
    """
    月ごとの {区分: {科目名: 金額}} を読み込む。

    戻り値: ({(年, 月): bucket}, 自動集計した (区分, 科目名) の集合)
    """
    first, last = months[0], months[-1]
    start = date(first[0], first[1], 1)
    end = date(last[0], last[1], calendar.monthrange(last[0], last[1])[1])   # 月末日
    buckets = {ym: {} for ym in months}
    auto = set()

    # 1) 手入力の取引 — DB 側で「年・月・区分・科目」ごとに合計する（GROUP BY）
    entries = (FinanceEntry.objects
               .filter(date__range=(start, end))
               .values('date__year', 'date__month', 'category', 'subject')
               .annotate(total=Sum('amount'))
               .order_by('subject'))
    for r in entries:
        ym = (r['date__year'], r['date__month'])
        if ym in buckets:
            calc.add_amount(buckets[ym], r['category'], r['subject'], r['total'])

    # 2) 経費申請（承認済・精算済のみ）→ 販管費
    expenses = (ExpenseRequest.objects
                .filter(status__in=[ExpenseRequest.Status.APPROVED, ExpenseRequest.Status.SETTLED],
                        expense_date__range=(start, end))
                .values('expense_date__year', 'expense_date__month', 'account_item__name')
                .annotate(total=Sum('amount'))
                .order_by('account_item__name'))
    for r in expenses:
        ym = (r['expense_date__year'], r['expense_date__month'])
        subject = r['account_item__name'] or '経費'
        if ym in buckets:
            calc.add_amount(buckets[ym], 'sga', subject, r['total'])
            auto.add(('sga', subject))

    # 3) 給与明細（確定済のみ）の支給合計 → 販管費「給与手当」
    payslips = (Payslip.objects
                .filter(status=Payslip.Status.CONFIRMED, year__gte=first[0], year__lte=last[0])
                .values('year', 'month')
                .annotate(total=Sum('gross_salary'))
                .order_by())
    for r in payslips:
        ym = (r['year'], r['month'])
        if ym in buckets:
            calc.add_amount(buckets[ym], 'sga', SUBJECT_PAYROLL, r['total'])
            auto.add(('sga', SUBJECT_PAYROLL))

    # 4) 資産台帳の減価償却費 → 販管費「減価償却費」（未来の月には計上しない）
    assets = _load_assets()
    now_idx = calc.ym_index(*current_ym())
    for ym in months:
        if calc.ym_index(*ym) > now_idx:
            continue
        dep = sum(calc.monthly_depreciation(price, p_ym, life, ym) for price, p_ym, life in assets)
        if dep:
            calc.add_amount(buckets[ym], 'sga', SUBJECT_DEPRECIATION, dep)
            auto.add(('sga', SUBJECT_DEPRECIATION))

    return buckets, auto


def _serialize_periods(periods):
    """API レスポンス用に、内部用の months を除いた期間リストを返す"""
    return [{'key': p['key'], 'label': p['label'], 'is_future': p['is_future']} for p in periods]


def build_pl_report(fiscal_year, unit='month', years=5):
    """PL（損益計算書）のレポートを作る"""
    periods = build_periods(fiscal_year, unit, years)
    all_months = [ym for p in periods for ym in p['months']]
    month_buckets, auto = _load_pl_month_buckets(all_months)

    # 期間（月 または 年度）ごとに月別データを合算する
    period_data = [calc.merge_buckets(month_buckets[ym] for ym in p['months']) for p in periods]
    return {
        'report':      'pl',
        'fiscal_year': fiscal_year,
        'unit':        unit,
        'periods':     _serialize_periods(periods),
        'rows':        calc.build_pl_rows(period_data, auto),
    }


def build_bs_report(fiscal_year, unit='month', years=5):
    """BS（貸借対照表）のレポートを作る。各期間の「期末時点」の残高を並べる。"""
    periods = build_periods(fiscal_year, unit, years)
    now_idx = calc.ym_index(*current_ym())

    # 手入力の残高を全件読み込む（繰り越し計算のため、過去分もすべて必要）
    last = periods[-1]['months'][-1]
    snapshots = [
        (calc.ym_index(y, m), category, name, amount)
        for y, m, category, name, amount in
        BalanceItem.objects.filter(year__lte=last[0]).values_list('year', 'month', 'category', 'name', 'amount')
    ]
    assets = _load_assets()
    auto = set()

    period_data = []
    for p in periods:
        end_ym = p['months'][-1]
        # 進行中の年度は「今月末」時点で集計する（未来の残高を先取りしないため）
        if not p['is_future'] and calc.ym_index(*end_ym) > now_idx:
            end_ym = current_ym()
        bucket = calc.resolve_balances(snapshots, calc.ym_index(*end_ym))

        # 資産台帳の帳簿価額（購入金額 − 減価償却累計額）を固定資産に加える
        ledger = sum(calc.book_value(price, p_ym, life, end_ym) for price, p_ym, life in assets)
        if ledger:
            calc.add_amount(bucket, 'fixed_asset', SUBJECT_ASSET_LEDGER, ledger)
            auto.add(('fixed_asset', SUBJECT_ASSET_LEDGER))
        period_data.append(bucket)

    return {
        'report':      'bs',
        'fiscal_year': fiscal_year,
        'unit':        unit,
        'periods':     _serialize_periods(periods),
        'rows':        calc.build_bs_rows(period_data, auto),
    }
