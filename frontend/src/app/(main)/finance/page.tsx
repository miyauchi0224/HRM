'use client'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Download, Landmark } from 'lucide-react'
import { clsx } from 'clsx'
import api from '@/lib/api'
import { useAuthStore } from '@/lib/store'
import TrendChart from './components/TrendChart'
import ReportTable from './components/ReportTable'
import EntryPanel from './components/EntryPanel'
import BalancePanel from './components/BalancePanel'
import { currentFiscalYear, formatYen, rowValues, type Report } from './lib'

/**
 * 経営管理（PL・BS）画面
 *
 * - 概要・推移 : 主要な数字（KPI）と、売上・利益・資産の推移グラフ
 * - PL         : 損益計算書（売上 − 費用 = 利益）
 * - BS         : 貸借対照表（資産 = 負債 + 純資産）
 * - 取引入力   : 売上・費用の登録（PLの元データ）
 * - 残高入力   : 現金預金・借入金などの月末残高の登録（BSの元データ）
 *
 * 閲覧は管理職以上、入力は経理以上。月次（年度内の12か月）と年次（直近5年度）を切り替えられる。
 */

type Tab = 'overview' | 'pl' | 'bs' | 'entries' | 'balances'
type Unit = 'month' | 'year'

const TABS: { key: Tab; label: string; help: string }[] = [
  { key: 'overview', label: '概要・推移', help: '売上・利益・資産の主な数字と、推移のグラフを表示します。' },
  { key: 'pl',       label: 'PL（損益計算書）', help: '売上から費用を引いて、どれだけ利益が出たかを期間ごとに表示します。' },
  { key: 'bs',       label: 'BS（貸借対照表）', help: '各期間の終わりの時点で、会社が持つ資産・負債・純資産を表示します。' },
  { key: 'entries',  label: '取引入力',   help: '売上や費用を登録・編集します。PLの元データになります。' },
  { key: 'balances', label: '残高入力',   help: '現金預金や借入金などの月末残高を登録・編集します。BSの元データになります。' },
]

// グラフの系列色（色覚の多様性に配慮して検証済みの並び。順番を入れ替えないこと）
const COLOR = { blue: '#257de0', orange: '#f47230', aqua: '#00b894' }

const VIEWER_ROLES = ['manager', 'hr', 'accounting', 'admin']
const EDITOR_ROLES = ['accounting', 'hr', 'admin']

export default function FinancePage() {
  const user = useAuthStore((s) => s.user)
  const role = user?.role ?? ''
  const canView = VIEWER_ROLES.includes(role)
  const canEdit = EDITOR_ROLES.includes(role)

  const [tab, setTab] = useState<Tab>('overview')
  const [unit, setUnit] = useState<Unit>('month')
  const [fiscalYear, setFiscalYear] = useState(currentFiscalYear())

  // PL・BS の集計レポートを取得（年度や単位を変えると queryKey が変わり、自動で取り直される）
  const fetchReport = (kind: 'pl' | 'bs') => () =>
    api.get(`/api/v1/finance/reports/${kind}/?fiscal_year=${fiscalYear}&unit=${unit}`).then((r) => r.data as Report)
  const { data: pl, isLoading: plLoading } = useQuery({
    queryKey: ['finance-report', 'pl', fiscalYear, unit], queryFn: fetchReport('pl'), enabled: canView,
  })
  const { data: bs, isLoading: bsLoading } = useQuery({
    queryKey: ['finance-report', 'bs', fiscalYear, unit], queryFn: fetchReport('bs'), enabled: canView,
  })

  if (!canView) {
    return (
      <div className="p-6 flex items-center justify-center min-h-96">
        <div className="text-center text-gray-400">
          <Landmark size={48} className="mx-auto mb-3 opacity-30" />
          <p>経営管理（PL・BS）は管理職以上が利用できます</p>
        </div>
      </div>
    )
  }

  // 表示中のレポートを CSV でダウンロードする
  const downloadCsv = async (kind: 'pl' | 'bs') => {
    const res = await api.get(
      `/api/v1/finance/reports/${kind}/?fiscal_year=${fiscalYear}&unit=${unit}&export=csv`,
      { responseType: 'blob' },
    )
    const url = URL.createObjectURL(res.data)
    const a = document.createElement('a')
    a.href = url
    a.download = `${kind}_${fiscalYear}_${unit}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  const isReportTab = tab === 'overview' || tab === 'pl' || tab === 'bs'

  return (
    <div className="p-6 max-w-7xl mx-auto">
      {/* ヘッダー */}
      <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
        <div className="flex items-center gap-3">
          <Landmark className="text-blue-600" size={28} />
          <div>
            <h1 className="text-2xl font-bold text-gray-800">経営管理（PL・BS）</h1>
            <p className="text-sm text-gray-500">売上・経費・資産を集計し、月次・年次の推移を確認できます</p>
          </div>
        </div>

        {/* 絞り込み: 会計年度と集計単位（グラフと表の両方に効く） */}
        {tab !== 'balances' && (
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center border rounded-lg bg-white">
              <button onClick={() => setFiscalYear((y) => y - 1)} aria-label="前の年度"
                      data-help="1つ前の会計年度に切り替えます。"
                      className="p-2 text-gray-500 hover:bg-gray-50 rounded-l-lg"><ChevronLeft size={16} /></button>
              <span className="px-3 text-sm font-medium text-gray-800 tabular-nums"
                    data-help="会計年度は4月〜翌年3月です。例: 2026年度 = 2026年4月〜2027年3月">
                {fiscalYear}年度
              </span>
              <button onClick={() => setFiscalYear((y) => y + 1)} aria-label="次の年度"
                      data-help="1つ後の会計年度に切り替えます。"
                      className="p-2 text-gray-500 hover:bg-gray-50 rounded-r-lg"><ChevronRight size={16} /></button>
            </div>
            {isReportTab && (
              <div className="flex border rounded-lg bg-white overflow-hidden text-sm">
                {([['month', '月次', '選んだ年度の12か月を、月ごとに並べて表示します。'],
                   ['year', '年次', '選んだ年度までの直近5年度を、年度ごとに並べて表示します。']] as const).map(([key, label, help]) => (
                  <button key={key} onClick={() => setUnit(key)} data-help={help} aria-pressed={unit === key}
                          className={clsx('px-4 py-2', unit === key ? 'bg-blue-600 text-white' : 'text-gray-600 hover:bg-gray-50')}>
                    {label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* タブ */}
      <div className="flex flex-wrap gap-1 border-b mb-5">
        {TABS.map((t) => (
          <button key={t.key} onClick={() => setTab(t.key)} data-help={t.help}
                  className={clsx('px-4 py-2 text-sm border-b-2 -mb-px',
                    tab === t.key ? 'border-blue-600 text-blue-700 font-semibold' : 'border-transparent text-gray-500 hover:text-gray-800')}>
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'overview' && <Overview pl={pl} bs={bs} unit={unit} fiscalYear={fiscalYear} loading={plLoading || bsLoading} />}

      {(tab === 'pl' || tab === 'bs') && (() => {
        const report = tab === 'pl' ? pl : bs
        return (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs text-gray-500">
                {tab === 'pl'
                  ? '「自動」の付いた科目は、経費申請（承認済・精算済）・給与明細（確定済）・資産の減価償却費から集計しています。'
                  : '各期間の終わりの時点の残高です。利益剰余金等は「資産合計 − 負債合計 − 資本金等」の差額で求めています。'}
              </p>
              <button onClick={() => downloadCsv(tab)}
                      data-help="表示中の表を、Excelで開けるCSVファイルとしてダウンロードします。"
                      className="flex items-center gap-1 border border-gray-300 text-gray-700 px-3 py-2 rounded-lg hover:bg-gray-50 text-sm bg-white">
                <Download size={14} /> CSV
              </button>
            </div>
            {report ? <ReportTable report={report} /> : <p className="text-sm text-gray-400 py-10 text-center">読み込み中...</p>}
          </div>
        )
      })()}

      {tab === 'entries' && <EntryPanel fiscalYear={fiscalYear} canEdit={canEdit} />}
      {tab === 'balances' && <BalancePanel canEdit={canEdit} />}
    </div>
  )
}

/** 概要タブ: 主要な数字（KPI）と推移グラフ */
function Overview({ pl, bs, unit, fiscalYear, loading }: {
  pl?: Report; bs?: Report; unit: Unit; fiscalYear: number; loading: boolean
}) {
  if (loading || !pl || !bs) return <p className="text-sm text-gray-400 py-10 text-center">読み込み中...</p>

  // まだ始まっていない期間（未来）は、グラフと合計から除く
  const idx = pl.periods.map((p, i) => (p.is_future ? -1 : i)).filter((i) => i >= 0)
  const pick = (values: number[]) => idx.map((i) => values[i] ?? 0)
  const labels = idx.map((i) => pl.periods[i].label)

  const sales     = pick(rowValues(pl, 'sales'))
  const operating = pick(rowValues(pl, 'operating_profit'))
  const net       = pick(rowValues(pl, 'net_income'))
  const costs     = sales.map((s, i) => s - operating[i])   // 費用 = 売上原価 + 販管費
  const assets      = pick(rowValues(bs, 'total_assets'))
  const liabilities = pick(rowValues(bs, 'total_liabilities'))
  const netAssets   = pick(rowValues(bs, 'net_assets'))

  // KPI: 月次なら年度累計、年次なら選んだ年度（＝最後の列）の値。BS は直近時点の値。
  const sum = (a: number[]) => a.reduce((x, y) => x + y, 0)
  const last = (a: number[]) => (a.length ? a[a.length - 1] : 0)
  const total = unit === 'month' ? sum : last
  const kSales = total(sales), kOp = total(operating), kNet = total(net)
  const kAssets = last(assets), kNetAssets = last(netAssets)
  const pct = (a: number, b: number) => (b ? `${((a / b) * 100).toFixed(1)}%` : '-')
  const scope = unit === 'month' ? `${fiscalYear}年度 累計` : `${fiscalYear}年度`

  const tiles = [
    { label: '売上高',     value: formatYen(kSales),     sub: scope,
      help: '商品やサービスを売って得た金額の合計です。' },
    { label: '営業利益',   value: formatYen(kOp),        sub: `営業利益率 ${pct(kOp, kSales)}`,
      help: '本業のもうけです。売上高 − 売上原価 − 販売費及び一般管理費 で求めます。営業利益率は売上高に対する割合です。' },
    { label: '当期純利益', value: formatYen(kNet),       sub: scope,
      help: '営業外の収益・費用や税金まで差し引いた、最終的な利益です。' },
    { label: '純資産',     value: formatYen(kNetAssets), sub: `自己資本比率 ${pct(kNetAssets, kAssets)}`,
      help: '資産から負債を引いた、返済のいらない会社の持ち分です。自己資本比率（純資産 ÷ 資産合計）が高いほど財務が安定しています。' },
  ]

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {tiles.map((t) => (
          <div key={t.label} data-help={t.help} className="bg-white rounded-xl border shadow-sm p-4">
            <p className="text-xs text-gray-500">{t.label}</p>
            <p className="text-2xl font-bold text-gray-900 mt-1 tabular-nums">{t.value}</p>
            <p className="text-xs text-gray-500 mt-1">{t.sub}</p>
          </div>
        ))}
      </div>

      <TrendChart
        title="売上高・費用・営業利益の推移"
        labels={labels}
        series={[
          { name: '売上高', color: COLOR.blue, values: sales },
          { name: '費用（原価＋販管費）', color: COLOR.orange, values: costs },
          { name: '営業利益', color: COLOR.aqua, values: operating },
        ]}
      />
      <TrendChart
        title="資産・負債・純資産の推移（各期間の終わりの時点）"
        labels={labels}
        series={[
          { name: '資産合計', color: COLOR.blue, values: assets },
          { name: '負債合計', color: COLOR.orange, values: liabilities },
          { name: '純資産', color: COLOR.aqua, values: netAssets },
        ]}
      />
      <p className="text-xs text-gray-500">グラフと同じ数値は「PL」「BS」タブの表で確認できます。</p>
    </div>
  )
}
