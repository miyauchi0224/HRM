"""
finance/calc.py
===============
PL（損益計算書）・BS（貸借対照表）の「計算だけ」を行う純粋関数（pure function）群。

純粋関数 = DB やネットワークに触れず、引数だけで結果が決まる関数。
DB から読む処理（services.py）と分けておくことで、DB なしで単体テストできる。

用語
----
- PL (Profit and Loss statement) : 損益計算書。一定期間の「売上 − 費用 = 利益」を表す。
- BS (Balance Sheet)             : 貸借対照表。ある時点の「資産 = 負債 + 純資産」を表す。
- 会計年度 (fiscal year)         : 4月〜翌年3月を1年とする区切り。2026年度 = 2026/4〜2027/3。
- 減価償却 (depreciation)        : 高額な資産の購入費を、使う年数（耐用年数）に分けて費用にすること。
"""

# 会計年度の開始月（4月始まり）。会社の決算期が違う場合はここを変える。
FISCAL_START_MONTH = 4


# ─────────────────────────────────────────────────────────────────────────────
# 期間の計算
# ─────────────────────────────────────────────────────────────────────────────

def ym_index(year, month):
    """(年, 月) を通し番号に変換する。月同士の引き算・大小比較を簡単にするため。"""
    return year * 12 + (month - 1)


def fiscal_year_of(year, month):
    """その年月が属する会計年度を返す。例: 2027年3月 → 2026年度"""
    return year if month >= FISCAL_START_MONTH else year - 1


def fiscal_months(fiscal_year):
    """会計年度に含まれる12か月を [(年, 月), ...] で返す。例: 2026 → (2026,4)…(2027,3)"""
    months = []
    for i in range(12):
        m0 = FISCAL_START_MONTH - 1 + i          # 0始まりの月番号（12以上なら翌年）
        months.append((fiscal_year + m0 // 12, m0 % 12 + 1))
    return months


# ─────────────────────────────────────────────────────────────────────────────
# 減価償却（定額法・月割り）
# ─────────────────────────────────────────────────────────────────────────────

def accumulated_depreciation(price, purchase_ym, life_years, at_ym):
    """
    at_ym の月末時点での「減価償却累計額」（これまでに費用にした合計）を返す。

    定額法: 毎月 同じ額（購入金額 ÷ 耐用年数の月数）を費用にする。購入月を1か月目と数える。
    端数は「累計額」を整数に切り捨てて求めることで、合計が購入金額とぴったり一致する。
    耐用年数が未設定（None / 0）の資産は償却しない（= 0 を返す）。
    """
    if not price or not life_years:
        return 0
    elapsed = ym_index(*at_ym) - ym_index(*purchase_ym) + 1   # 経過月数（購入月 = 1）
    if elapsed <= 0:
        return 0                                              # まだ購入前
    total_months = life_years * 12
    if elapsed >= total_months:
        return price                                          # 償却済み
    return price * elapsed // total_months


def monthly_depreciation(price, purchase_ym, life_years, at_ym):
    """at_ym の1か月分の減価償却費（= 今月末の累計 − 前月末の累計）"""
    idx = ym_index(*at_ym) - 1
    prev_ym = (idx // 12, idx % 12 + 1)
    return (accumulated_depreciation(price, purchase_ym, life_years, at_ym)
            - accumulated_depreciation(price, purchase_ym, life_years, prev_ym))


def book_value(price, purchase_ym, life_years, at_ym):
    """at_ym の月末時点の帳簿価額（= 購入金額 − 減価償却累計額）。購入前は 0。"""
    if not price or ym_index(*at_ym) < ym_index(*purchase_ym):
        return 0
    return price - accumulated_depreciation(price, purchase_ym, life_years, at_ym)


# ─────────────────────────────────────────────────────────────────────────────
# 集計データの足し合わせ
# ─────────────────────────────────────────────────────────────────────────────

def add_amount(bucket, category, subject, amount):
    """bucket = {区分: {科目名: 金額}} に金額を足し込む（0 は無視）"""
    if not amount:
        return
    subjects = bucket.setdefault(category, {})
    subjects[subject] = subjects.get(subject, 0) + amount


def merge_buckets(buckets):
    """複数の bucket を1つに合算する（月別 → 年度合計を作るときに使う）"""
    merged = {}
    for bucket in buckets:
        for category, subjects in bucket.items():
            for subject, amount in subjects.items():
                add_amount(merged, category, subject, amount)
    return merged


def resolve_balances(snapshots, at_index):
    """
    BS残高の「繰り越し」を解決する。

    snapshots : [(ym_index, 区分, 名称, 金額), ...]  … 手入力された月末残高
    at_index  : 知りたい時点（ym_index）

    各（区分, 名称）について、at_index 以前で最も新しい残高を採用する。
    → 毎月入力しなくても、最後に入力した残高が翌月以降も引き継がれる。
    """
    latest = {}
    for idx, category, name, amount in sorted(snapshots, key=lambda s: s[0]):
        if idx <= at_index:
            latest[(category, name)] = amount
    bucket = {}
    for (category, name), amount in latest.items():
        add_amount(bucket, category, name, amount)
    return bucket


# ─────────────────────────────────────────────────────────────────────────────
# 表（行）の組み立て
# ─────────────────────────────────────────────────────────────────────────────
# 行の形式: {'key', 'label', 'kind', 'values', 'auto'}
#   kind = heading（見出し） / section（区分の小計） / detail（科目の内訳）
#        / profit（利益） / total（合計） / derived（差額で算出）
#   values = 期間ごとの金額リスト（列の順番は periods と同じ）

PL_SECTIONS = [
    ('sales',          '売上高'),
    ('cogs',           '売上原価'),
    ('sga',            '販売費及び一般管理費'),
    ('non_op_income',  '営業外収益'),
    ('non_op_expense', '営業外費用'),
    ('extra_income',   '特別利益'),
    ('extra_loss',     '特別損失'),
    ('tax',            '法人税等'),
]

BS_SECTIONS = [
    ('current_asset',     '流動資産'),
    ('fixed_asset',       '固定資産'),
    ('current_liability', '流動負債'),
    ('fixed_liability',   '固定負債'),
    ('capital',           '資本金等'),
]


def _section_rows(period_data, category, label, auto_subjects):
    """1区分ぶんの行（小計1行 + 科目の内訳行）を作る"""
    totals = [sum(p.get(category, {}).values()) for p in period_data]
    rows = [{'key': category, 'label': label, 'kind': 'section', 'values': totals, 'auto': False}]

    # 科目名を「最初に現れた順」で集める（dict は挿入順を保持する）
    subjects = {}
    for p in period_data:
        for subject in p.get(category, {}):
            subjects.setdefault(subject, True)
    for subject in subjects:
        rows.append({
            'key':    f'{category}:{subject}',
            'label':  subject,
            'kind':   'detail',
            'values': [p.get(category, {}).get(subject, 0) for p in period_data],
            'auto':   (category, subject) in auto_subjects,   # 他機能から自動集計した科目か
        })
    return rows, totals


def _calc_row(key, label, kind, values):
    return {'key': key, 'label': label, 'kind': kind, 'values': values, 'auto': False}


def build_pl_rows(period_data, auto_subjects=frozenset()):
    """
    PL（損益計算書）の行を組み立てる。

    period_data   : 期間ごとの {区分: {科目名: 金額}} のリスト
    auto_subjects : 自動集計した (区分, 科目名) の集合（画面で「自動」バッジを付けるため）

    利益の計算式
      売上総利益       = 売上高 − 売上原価
      営業利益         = 売上総利益 − 販売費及び一般管理費
      経常利益         = 営業利益 + 営業外収益 − 営業外費用
      税引前当期純利益 = 経常利益 + 特別利益 − 特別損失
      当期純利益       = 税引前当期純利益 − 法人税等
    """
    sec, tot = {}, {}
    for category, label in PL_SECTIONS:
        sec[category], tot[category] = _section_rows(period_data, category, label, auto_subjects)

    n = len(period_data)
    gross     = [tot['sales'][i] - tot['cogs'][i] for i in range(n)]
    operating = [gross[i] - tot['sga'][i] for i in range(n)]
    ordinary  = [operating[i] + tot['non_op_income'][i] - tot['non_op_expense'][i] for i in range(n)]
    pretax    = [ordinary[i] + tot['extra_income'][i] - tot['extra_loss'][i] for i in range(n)]
    net       = [pretax[i] - tot['tax'][i] for i in range(n)]

    return (
        sec['sales'] + sec['cogs']
        + [_calc_row('gross_profit', '売上総利益', 'profit', gross)]
        + sec['sga']
        + [_calc_row('operating_profit', '営業利益', 'profit', operating)]
        + sec['non_op_income'] + sec['non_op_expense']
        + [_calc_row('ordinary_profit', '経常利益', 'profit', ordinary)]
        + sec['extra_income'] + sec['extra_loss']
        + [_calc_row('pretax_profit', '税引前当期純利益', 'profit', pretax)]
        + sec['tax']
        + [_calc_row('net_income', '当期純利益', 'profit', net)]
    )


def build_bs_rows(period_data, auto_subjects=frozenset()):
    """
    BS（貸借対照表）の行を組み立てる。

    簡易BSのため、純資産は「資産合計 − 負債合計」の差額で求める。
      純資産合計         = 資産合計 − 負債合計
      利益剰余金等（差額）= 純資産合計 − 資本金等
    こうすることで「資産 = 負債 + 純資産」が常に成り立つ（貸借が必ず一致する）。
    """
    sec, tot = {}, {}
    for category, label in BS_SECTIONS:
        sec[category], tot[category] = _section_rows(period_data, category, label, auto_subjects)

    n = len(period_data)
    assets      = [tot['current_asset'][i] + tot['fixed_asset'][i] for i in range(n)]
    liabilities = [tot['current_liability'][i] + tot['fixed_liability'][i] for i in range(n)]
    net_assets  = [assets[i] - liabilities[i] for i in range(n)]
    retained    = [net_assets[i] - tot['capital'][i] for i in range(n)]

    return (
        [_calc_row('h_assets', '資産の部', 'heading', [])]
        + sec['current_asset'] + sec['fixed_asset']
        + [_calc_row('total_assets', '資産合計', 'total', assets)]
        + [_calc_row('h_liabilities', '負債の部', 'heading', [])]
        + sec['current_liability'] + sec['fixed_liability']
        + [_calc_row('total_liabilities', '負債合計', 'total', liabilities)]
        + [_calc_row('h_net_assets', '純資産の部', 'heading', [])]
        + sec['capital']
        + [_calc_row('retained_earnings', '利益剰余金等（差額で算出）', 'derived', retained)]
        + [_calc_row('net_assets', '純資産合計', 'total', net_assets)]
        + [_calc_row('total_liabilities_net_assets', '負債・純資産合計', 'total',
                     [liabilities[i] + net_assets[i] for i in range(n)])]
    )


def rows_to_csv_lines(periods, rows):
    """表の行を CSV 用の2次元リストに変換する（内訳行は全角スペースで字下げ）"""
    lines = [['科目'] + [p['label'] for p in periods]]
    for row in rows:
        if row['kind'] == 'heading':
            lines.append([f'【{row["label"]}】'] + [''] * len(periods))
        else:
            indent = '　' if row['kind'] == 'detail' else ''
            lines.append([indent + row['label']] + list(row['values']))
    return lines
