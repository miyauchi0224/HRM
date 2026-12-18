'use client'
/**
 * プロジェクト原価管理パネル（プロジェクト管理ページの「原価」タブ）
 *
 * 原価 = ここでは人件費のこと。作業時間（勤怠で入力したプロジェクト別の分数）× 社員の時間単価 で計算する。
 *
 * 画面の構成:
 *   1. 期間の絞り込み・CSV ダウンロード
 *   2. プロジェクト別の一覧表（作業時間・人件費・予算・消化率・残額・粗利）
 *   3. 行をクリックしたプロジェクトの詳細（月別推移グラフ・社員別内訳）
 *   4. 予算・受注額の編集、時間単価の設定（権限がある人だけ）
 *
 * 見られる範囲はサーバーが決める（can_view_amount などのフラグで返ってくる）:
 *   - 管理職以上 … 金額まで見える        - 経理以上 … 社員別の金額と単価も見える
 *   - プロジェクトの主・従管理者 … 自分のプロジェクトの作業時間だけ（金額は「—」）
 */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { AlertTriangle, Coins, Download, Pencil, Settings2, X } from 'lucide-react'
import { CHART_COLORS, ColumnChart, TrendLineChart } from '@/components/charts'
import RateEditor from './RateEditor'

// ── 型定義（API のレスポンス形） ───────────────────────────────────────────

interface CostRow {
  project_id: string
  code: string
  name: string
  is_active: boolean
  minutes: number
  hours: number
  // 以下は金額。見る権限が無いときは null で返ってくる
  labor_cost: number | null
  budget_amount: number | null
  contract_amount: number | null
  consumption_rate: number | null   // 消化率（%）= 人件費 ÷ 予算
  remaining: number | null          // 残額 = 予算 − 人件費
  over_budget: boolean | null
  gross_profit: number | null       // 粗利 = 受注額 − 人件費
  gross_margin: number | null       // 粗利率（%）
  unpriced_minutes: number | null   // 単価が未設定だった作業時間（分）
  estimated_minutes: number | null  // 等級からの概算単価で計算した作業時間（分）
}

interface CostSummary {
  can_view_amount: boolean
  can_view_breakdown: boolean
  can_edit_budget: boolean
  projects: CostRow[]
  totals: {
    minutes: number
    hours: number
    labor_cost?: number
    budget_amount?: number
    contract_amount?: number
    unpriced_minutes?: number
    over_budget_count?: number
  }
}

interface CostDetail {
  can_view_amount: boolean
  can_view_breakdown: boolean
  summary: CostRow
  monthly: { year_month: string; minutes: number; hours: number; labor_cost: number | null; cumulative_cost: number | null }[]
  members: {
    employee_id: string; employee_number: string; full_name: string; department: string
    minutes: number; hours: number
    labor_cost: number | null; average_rate: number | null; rate_source: 'table' | 'grade' | 'none' | null
  }[]
}

// ── 表示用の小さな関数 ─────────────────────────────────────────────────────

const yen = (v: number | null | undefined) => (v == null ? '—' : `¥${v.toLocaleString('ja-JP')}`)
const hours = (v: number) => `${v.toLocaleString('ja-JP', { maximumFractionDigits: 1 })}h`
/** グラフの縦軸用の短い金額表記（例: 1,250,000 → '125万'） */
const yenTick = (v: number) => (Math.abs(v) >= 10000 ? `${Math.round(v / 10000).toLocaleString('ja-JP')}万` : `${v}`)

const RATE_SOURCE_LABEL: Record<string, string> = {
  table: '単価テーブル',
  grade: '等級から概算',
  none:  '単価未設定あり',
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

/**
 * 消化率の表示（数値 ＋ 横棒）。
 * 棒は 100% で満杯。予算を超えたら色を変えるが、色だけに頼らず「超過」の文字とアイコンも出す。
 */
function ConsumptionCell({ row }: { row: CostRow }) {
  if (row.consumption_rate == null) return <span className="text-gray-400">—</span>
  const over = !!row.over_budget
  const near = !over && row.consumption_rate >= 80   // 80% を超えたら注意
  return (
    <div className="min-w-[120px]">
      <div className="flex items-center justify-end gap-1.5">
        {over && (
          <span className="inline-flex items-center gap-0.5 text-[11px] font-semibold text-red-700 bg-red-50 border border-red-200 rounded px-1">
            <AlertTriangle size={11} /> 超過
          </span>
        )}
        {near && <span className="text-[11px] font-medium text-orange-700">注意</span>}
        <span className={`font-mono ${over ? 'font-semibold text-red-700' : 'text-gray-800'}`}>
          {row.consumption_rate.toFixed(1)}%
        </span>
      </div>
      <div className="mt-1 h-1.5 w-full bg-gray-200 rounded-full overflow-hidden" aria-hidden>
        <div
          className={`h-full rounded-full ${over ? 'bg-red-600' : near ? 'bg-orange-500' : 'bg-blue-500'}`}
          style={{ width: `${Math.min(100, row.consumption_rate)}%` }}
        />
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// メイン
// ─────────────────────────────────────────────────────────────────────────────

export default function CostPanel() {
  const qc = useQueryClient()
  // 期間（YYYY-MM）。空 = 全期間。予算との比較は全期間で見るのが基本なので、初期値は空にしている
  const [from, setFrom] = useState('')
  const [to, setTo]     = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [budgetTarget, setBudgetTarget] = useState<CostRow | null>(null)   // 予算編集中のプロジェクト
  const [showRates, setShowRates] = useState(false)

  // URL のクエリ文字列（?from=...&to=...）を組み立てる
  const params = new URLSearchParams()
  if (from) params.set('from', from)
  if (to)   params.set('to', to)
  const query = params.toString() ? `?${params.toString()}` : ''

  const { data, isLoading, error } = useQuery<CostSummary>({
    queryKey: ['project-costs', from, to],
    queryFn: () => api.get(`/api/v1/attendance/project-costs/${query}`).then((r) => r.data),
  })

  const { data: detail } = useQuery<CostDetail>({
    queryKey: ['project-costs', 'detail', selectedId, from, to],
    queryFn: () => api.get(`/api/v1/attendance/project-costs/${selectedId}/${query}`).then((r) => r.data),
    enabled: !!selectedId,
  })

  const downloadCsv = async (breakdown: boolean) => {
    const p = new URLSearchParams(params)
    if (breakdown) p.set('breakdown', 'members')
    const qs = p.toString() ? `?${p.toString()}` : ''
    const res = await api.get(`/api/v1/attendance/project-costs/export-csv/${qs}`, { responseType: 'blob' })
    downloadBlob(res.data, breakdown ? 'project_costs_members.csv' : 'project_costs.csv')
  }

  if (isLoading) return <p className="text-sm text-gray-400">読み込み中...</p>
  if (error || !data) {
    const message = (error as any)?.response?.data?.error ?? '原価データを取得できませんでした'
    return <p className="text-sm text-red-600">{message}</p>
  }

  const { projects, totals, can_view_amount: canAmount, can_view_breakdown: canBreakdown } = data
  const unpricedHours = (totals.unpriced_minutes ?? 0) / 60

  return (
    <div className="space-y-4 max-w-7xl">
      {/* ── 見出し・期間・ダウンロード ── */}
      <div className="flex flex-wrap items-end gap-3">
        <div className="mr-auto">
          <h1 className="text-lg font-bold text-gray-800 flex items-center gap-2">
            <Coins size={20} className="text-blue-500" /> プロジェクト原価管理
          </h1>
          <p className="text-xs text-gray-500 mt-0.5">
            人件費 = 勤怠で入力したプロジェクト別の作業時間 × 社員の時間単価。予算と比べて使いすぎていないか確認できます。
          </p>
        </div>
        <label className="text-xs text-gray-600">
          <span className="block mb-1">開始月</span>
          <input type="month" value={from} onChange={(e) => setFrom(e.target.value)}
                 className="px-2 py-1.5 border border-gray-300 rounded-lg text-sm bg-white" />
        </label>
        <label className="text-xs text-gray-600">
          <span className="block mb-1">終了月</span>
          <input type="month" value={to} onChange={(e) => setTo(e.target.value)}
                 className="px-2 py-1.5 border border-gray-300 rounded-lg text-sm bg-white" />
        </label>
        {(from || to) && (
          <button onClick={() => { setFrom(''); setTo('') }}
                  data-help="期間の絞り込みをやめて、全期間の集計に戻します。"
                  className="px-3 py-1.5 text-sm text-blue-600 hover:underline">
            全期間に戻す
          </button>
        )}
        {canAmount && (
          <button onClick={() => downloadCsv(false)}
                  data-help="下の一覧表と同じ内容を CSV（Excel で開ける表形式のファイル）でダウンロードします。"
                  className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-300 bg-white rounded-lg text-sm text-gray-700 hover:bg-gray-50">
            <Download size={14} /> CSV
          </button>
        )}
        {canBreakdown && (
          <>
            <button onClick={() => downloadCsv(true)}
                    data-help="プロジェクト × 社員ごとの作業時間と人件費を CSV でダウンロードします（経理・人事のみ）。"
                    className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-300 bg-white rounded-lg text-sm text-gray-700 hover:bg-gray-50">
              <Download size={14} /> 社員別CSV
            </button>
            <button onClick={() => setShowRates(true)}
                    data-help="社員ごとの時間単価（1 時間あたりのコスト）を登録・変更します（経理・人事のみ）。"
                    className="flex items-center gap-1.5 px-3 py-1.5 bg-blue-600 hover:bg-blue-700 text-white rounded-lg text-sm font-medium">
              <Settings2 size={14} /> 時間単価の設定
            </button>
          </>
        )}
      </div>

      {/* ── 権限・単価についての注意書き ── */}
      {!canAmount && (
        <p className="text-xs text-gray-600 bg-white border border-gray-200 rounded-lg px-3 py-2">
          自分が主管理者・従管理者になっているプロジェクトの作業時間を表示しています。
          人件費・予算などの金額は管理職以上の権限がある人にだけ表示されます。
        </p>
      )}
      {canAmount && unpricedHours > 0 && (
        <p className="flex items-start gap-2 text-sm text-orange-900 bg-orange-50 border border-orange-200 rounded-lg px-3 py-2">
          <AlertTriangle size={16} className="mt-0.5 flex-shrink-0" />
          <span>
            時間単価が未設定の社員の作業が {hours(unpricedHours)} あります。この分は人件費 0 円として集計されています。
            {canBreakdown ? '「時間単価の設定」から登録してください。' : '経理・人事の担当者に単価の登録を依頼してください。'}
          </span>
        </p>
      )}

      {/* ── 合計 ── */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <StatTile label="作業時間の合計" value={hours(totals.hours)} />
        {canAmount && (
          <>
            <StatTile label="人件費の合計" value={yen(totals.labor_cost)} />
            <StatTile label="予算の合計" value={yen(totals.budget_amount)} />
            <StatTile
              label="予算超過のプロジェクト"
              value={`${totals.over_budget_count ?? 0}件`}
              alert={(totals.over_budget_count ?? 0) > 0}
            />
          </>
        )}
      </div>

      {/* ── プロジェクト別一覧 ── */}
      <div className="bg-white rounded-xl border border-gray-200 overflow-x-auto">
        <table className="w-full text-sm whitespace-nowrap">
          <thead className="bg-gray-50">
            <tr className="text-gray-500 text-xs">
              <th className="text-left px-4 py-3 font-medium">件番</th>
              <th className="text-left px-4 py-3 font-medium">プロジェクト名</th>
              <th className="text-right px-4 py-3 font-medium">作業時間</th>
              {canAmount && (
                <>
                  <th className="text-right px-4 py-3 font-medium">人件費</th>
                  <th className="text-right px-4 py-3 font-medium">予算</th>
                  <th className="text-right px-4 py-3 font-medium">消化率</th>
                  <th className="text-right px-4 py-3 font-medium">残額</th>
                  <th className="text-right px-4 py-3 font-medium">受注額</th>
                  <th className="text-right px-4 py-3 font-medium">粗利（率）</th>
                  <th className="px-2 py-3" />
                </>
              )}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {projects.map((row) => (
              <tr
                key={row.project_id}
                onClick={() => setSelectedId(row.project_id)}
                data-help="クリックすると、下に月別の推移と社員別の内訳を表示します。"
                className={`cursor-pointer hover:bg-gray-50 ${selectedId === row.project_id ? 'bg-blue-50' : ''}`}
              >
                <td className="px-4 py-3 font-medium text-blue-700">{row.code}</td>
                <td className="px-4 py-3 text-gray-800 max-w-[260px] truncate">
                  {row.name}
                  {!row.is_active && <span className="ml-2 text-[11px] text-gray-500 border border-gray-300 rounded px-1">終了</span>}
                </td>
                <td className="px-4 py-3 text-right font-mono text-gray-800">{hours(row.hours)}</td>
                {canAmount && (
                  <>
                    <td className="px-4 py-3 text-right font-mono text-gray-800">
                      {yen(row.labor_cost)}
                      {(row.unpriced_minutes ?? 0) > 0 && (
                        <span className="block text-[11px] font-sans text-orange-700">単価未設定あり</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-gray-600">{yen(row.budget_amount)}</td>
                    <td className="px-4 py-3 text-right"><ConsumptionCell row={row} /></td>
                    <td className={`px-4 py-3 text-right font-mono ${row.over_budget ? 'font-semibold text-red-700' : 'text-gray-600'}`}>
                      {yen(row.remaining)}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-gray-600">{yen(row.contract_amount)}</td>
                    <td className={`px-4 py-3 text-right font-mono ${(row.gross_profit ?? 0) < 0 ? 'font-semibold text-red-700' : 'text-gray-600'}`}>
                      {yen(row.gross_profit)}
                      {row.gross_margin != null && <span className="text-xs text-gray-500 ml-1">({row.gross_margin.toFixed(1)}%)</span>}
                      {(row.gross_profit ?? 0) < 0 && <span className="block text-[11px] font-sans">赤字</span>}
                    </td>
                    <td className="px-2 py-3">
                      {data.can_edit_budget && (
                        <button
                          onClick={(e) => { e.stopPropagation(); setBudgetTarget(row) }}
                          aria-label={`${row.code} の予算・受注額を編集`}
                          data-help="このプロジェクトの予算額・受注額を入力・変更します。"
                          className="p-1.5 text-gray-400 hover:text-blue-600 hover:bg-blue-50 rounded"
                        >
                          <Pencil size={14} />
                        </button>
                      )}
                    </td>
                  </>
                )}
              </tr>
            ))}
            {projects.length === 0 && (
              <tr>
                <td colSpan={canAmount ? 10 : 3} className="px-4 py-10 text-center text-gray-400">
                  {canAmount ? '表示できるプロジェクトがありません' : '管理者になっているプロジェクトがありません'}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {canAmount && (
        <p className="text-xs text-gray-500">
          消化率 = 人件費 ÷ 予算。粗利 = 受注額 − 人件費（外注費・経費は含みません）。
          期間を絞り込んだ場合、人件費はその期間の分だけになります（予算は全期間分のまま）。
        </p>
      )}

      {/* ── 選択したプロジェクトの詳細 ── */}
      {selectedId && detail && detail.summary.project_id === selectedId && (
        <CostDetailView detail={detail} />
      )}

      {/* ── 予算・受注額の編集ダイアログ ── */}
      {budgetTarget && (
        <BudgetDialog
          row={budgetTarget}
          onClose={() => setBudgetTarget(null)}
          onSaved={() => {
            setBudgetTarget(null)
            qc.invalidateQueries({ queryKey: ['project-costs'] })
          }}
        />
      )}

      {/* ── 時間単価の設定ダイアログ（経理以上） ── */}
      {showRates && (
        <RateEditor
          onClose={() => {
            setShowRates(false)
            // 単価が変わると人件費も変わるので、集計を取り直す
            qc.invalidateQueries({ queryKey: ['project-costs'] })
          }}
        />
      )}
    </div>
  )
}

// ── 合計の数字タイル ──

function StatTile({ label, value, alert }: { label: string; value: string; alert?: boolean }) {
  return (
    <div className={`rounded-xl border p-4 ${alert ? 'bg-red-50 border-red-200' : 'bg-white border-gray-200'}`}>
      <p className="text-xs text-gray-500">{label}</p>
      <p className={`text-xl font-bold mt-1 flex items-center gap-1.5 ${alert ? 'text-red-700' : 'text-gray-800'}`}>
        {alert && <AlertTriangle size={18} />}
        {value}
      </p>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 詳細（月別推移グラフ ＋ 社員別内訳）
// ─────────────────────────────────────────────────────────────────────────────

function CostDetailView({ detail }: { detail: CostDetail }) {
  const { summary, monthly, members } = detail
  const canAmount    = detail.can_view_amount
  const canBreakdown = detail.can_view_breakdown
  const labels = monthly.map((m) => m.year_month.replace('-', '/'))

  // 累計人件費と予算を同じグラフに重ねる（どちらも単位は円なので縦軸は 1 本でよい）
  const cumulativeSeries = [
    { name: '累計人件費', color: CHART_COLORS.blue, values: monthly.map((m) => m.cumulative_cost ?? 0) },
    ...(summary.budget_amount
      ? [{ name: '予算', color: CHART_COLORS.orange, values: monthly.map(() => summary.budget_amount as number) }]
      : []),
  ]

  return (
    <div className="space-y-4">
      <h2 className="font-semibold text-gray-700">
        <span className="text-blue-700 mr-2">{summary.code}</span>{summary.name} の詳細
      </h2>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {canAmount ? (
          <>
            <TrendLineChart
              title="累計人件費の推移"
              note={summary.budget_amount ? '青い線が橙の線（予算）を超えると予算超過です' : '予算が未設定のため、累計人件費だけを表示しています'}
              labels={labels}
              series={cumulativeSeries}
              formatValue={(v) => `¥${v.toLocaleString('ja-JP')}`}
              formatTick={yenTick}
              yAxisWidth={56}
            />
            {/* 桁が大きいので万円単位で表示する（正確な金額は下の表で確認できる） */}
            <ColumnChart
              title="月別の人件費（万円）"
              labels={labels}
              values={monthly.map((m) => Math.round((m.labor_cost ?? 0) / 1000) / 10)}
              unit="万円"
            />
          </>
        ) : (
          <ColumnChart
            title="月別の作業時間"
            labels={labels}
            values={monthly.map((m) => Math.round(m.hours * 10) / 10)}
            unit="時間"
          />
        )}
      </div>

      {/* グラフと同じ数値を表でも確認できるようにする */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-white rounded-xl border border-gray-200 overflow-x-auto">
          <h3 className="text-sm font-semibold text-gray-800 px-4 pt-4 pb-2">月別の内訳</h3>
          <table className="w-full text-sm whitespace-nowrap">
            <thead className="bg-gray-50">
              <tr className="text-gray-500 text-xs">
                <th className="text-left px-4 py-2 font-medium">月</th>
                <th className="text-right px-4 py-2 font-medium">作業時間</th>
                {canAmount && <th className="text-right px-4 py-2 font-medium">人件費</th>}
                {canAmount && <th className="text-right px-4 py-2 font-medium">累計</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {monthly.map((m) => (
                <tr key={m.year_month}>
                  <td className="px-4 py-2 text-gray-700">{m.year_month.replace('-', '/')}</td>
                  <td className="px-4 py-2 text-right font-mono">{hours(m.hours)}</td>
                  {canAmount && <td className="px-4 py-2 text-right font-mono">{yen(m.labor_cost)}</td>}
                  {canAmount && <td className="px-4 py-2 text-right font-mono">{yen(m.cumulative_cost)}</td>}
                </tr>
              ))}
              {monthly.length === 0 && (
                <tr><td colSpan={canAmount ? 4 : 2} className="px-4 py-6 text-center text-gray-400">作業記録がありません</td></tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="bg-white rounded-xl border border-gray-200 overflow-x-auto">
          <h3 className="text-sm font-semibold text-gray-800 px-4 pt-4 pb-2">
            社員別の内訳
            {!canBreakdown && canAmount && (
              <span className="ml-2 text-xs font-normal text-gray-500">（社員別の金額は経理・人事のみ表示）</span>
            )}
          </h3>
          <table className="w-full text-sm whitespace-nowrap">
            <thead className="bg-gray-50">
              <tr className="text-gray-500 text-xs">
                <th className="text-left px-4 py-2 font-medium">氏名</th>
                <th className="text-left px-4 py-2 font-medium">部署</th>
                <th className="text-right px-4 py-2 font-medium">作業時間</th>
                {canBreakdown && <th className="text-right px-4 py-2 font-medium">人件費</th>}
                {canBreakdown && <th className="text-right px-4 py-2 font-medium">平均単価</th>}
                {canBreakdown && <th className="text-left px-4 py-2 font-medium">単価の種類</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {members.map((m) => (
                <tr key={m.employee_id}>
                  <td className="px-4 py-2 text-gray-800">{m.full_name}</td>
                  <td className="px-4 py-2 text-gray-600">{m.department}</td>
                  <td className="px-4 py-2 text-right font-mono">{hours(m.hours)}</td>
                  {canBreakdown && <td className="px-4 py-2 text-right font-mono">{yen(m.labor_cost)}</td>}
                  {canBreakdown && <td className="px-4 py-2 text-right font-mono">{yen(m.average_rate)}/h</td>}
                  {canBreakdown && (
                    <td className={`px-4 py-2 text-xs ${m.rate_source === 'none' ? 'font-semibold text-orange-800' : 'text-gray-600'}`}>
                      {m.rate_source === 'none' && <AlertTriangle size={12} className="inline mr-1 -mt-0.5" />}
                      {RATE_SOURCE_LABEL[m.rate_source ?? 'table']}
                    </td>
                  )}
                </tr>
              ))}
              {members.length === 0 && (
                <tr><td colSpan={canBreakdown ? 6 : 3} className="px-4 py-6 text-center text-gray-400">作業記録がありません</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 予算・受注額の編集ダイアログ
// ─────────────────────────────────────────────────────────────────────────────

function BudgetDialog({ row, onClose, onSaved }: { row: CostRow; onClose: () => void; onSaved: () => void }) {
  // 入力欄は文字列で持つ（空欄 = 未設定 を表現するため）
  const [budget, setBudget]     = useState(row.budget_amount?.toString() ?? '')
  const [contract, setContract] = useState(row.contract_amount?.toString() ?? '')
  const [error, setError]       = useState('')

  const saveMut = useMutation({
    mutationFn: () => api.patch(`/api/v1/attendance/project-costs/${row.project_id}/budget/`, {
      // 空欄は null（未設定）として送る
      budget_amount:   budget.trim() === '' ? null : Number(budget),
      contract_amount: contract.trim() === '' ? null : Number(contract),
    }),
    onSuccess: onSaved,
    onError: (e: any) => {
      const data = e.response?.data
      setError(data?.error ?? (data ? Object.values(data).flat().join(' ') : '保存に失敗しました'))
    },
  })

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-md p-6" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between mb-4">
          <div>
            <h3 className="font-semibold text-gray-800">予算・受注額の編集</h3>
            <p className="text-xs text-gray-500 mt-0.5">{row.code} {row.name}</p>
          </div>
          <button onClick={onClose} aria-label="閉じる" className="p-1 text-gray-400 hover:bg-gray-100 rounded">
            <X size={18} />
          </button>
        </div>

        <div className="space-y-4">
          <label className="block text-sm text-gray-700">
            <span className="block mb-1 font-medium">予算額（円）</span>
            <input type="number" min={0} step={1000} value={budget} onChange={(e) => setBudget(e.target.value)}
                   placeholder="未設定" className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
            <span className="block mt-1 text-xs text-gray-500">このプロジェクトで使ってよい人件費の上限です。空欄にすると未設定になります。</span>
          </label>
          <label className="block text-sm text-gray-700">
            <span className="block mb-1 font-medium">受注額（円・任意）</span>
            <input type="number" min={0} step={1000} value={contract} onChange={(e) => setContract(e.target.value)}
                   placeholder="未設定" className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
            <span className="block mt-1 text-xs text-gray-500">お客様から受け取る金額です。入力すると粗利（受注額 − 人件費）が表示されます。</span>
          </label>
        </div>

        {error && <p className="mt-3 text-sm text-red-600">{error}</p>}

        <div className="flex justify-end gap-2 mt-6">
          <button onClick={onClose} className="px-4 py-2 text-sm text-gray-600 hover:bg-gray-100 rounded-lg">キャンセル</button>
          <button onClick={() => saveMut.mutate()} disabled={saveMut.isPending}
                  className="px-4 py-2 text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 rounded-lg">
            {saveMut.isPending ? '保存中...' : '保存'}
          </button>
        </div>
      </div>
    </div>
  )
}
