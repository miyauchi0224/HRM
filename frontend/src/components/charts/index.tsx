'use client'
/**
 * 共通グラフ部品（Recharts 製）
 *
 * Recharts = React 用の定番グラフライブラリ。<LineChart> の中に <Line> や <XAxis> などの
 * 部品を並べるだけでグラフになる（座標計算や目盛りの計算はライブラリがやってくれる）。
 *
 *   - TrendLineChart … 時間の推移を見る折れ線グラフ
 *   - ColumnChart    … 区分ごとの量を見る縦棒グラフ
 *   - RankedBarChart … 多い順に並べて比べる横棒グラフ
 *
 * どの画面からも同じ見た目で使えるよう、色・線の太さ・吹き出しのデザインはここで統一している。
 *
 * 共通の設計ルール
 *   - 縦軸は 1 本だけ。単位や桁が違う値は別々のグラフに分ける。
 *   - 色だけに頼らない: 系列が 2 つ以上なら凡例を出す。同じ数値は表でも確認できるようにする。
 *   - 文字は常に文字用の色（灰・黒）。系列の色は線や棒だけに使う。
 */
import {
  Bar, BarChart, CartesianGrid, LabelList, Legend, Line, LineChart,
  ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'

// 系列の色（色覚の多様性に配慮して検証済みの並び。順番を入れ替えないこと）
export const CHART_COLORS = { blue: '#257de0', orange: '#f47230', aqua: '#00b894' }

const GRID = '#e7e7e7'        // 目盛り線（控えめ）
const AXIS = '#c2c2c2'        // 軸の線
const TEXT_SUB = '#666666'    // 軸ラベルなどの補助テキスト
const TICK = { fontSize: 11, fill: TEXT_SUB }

const countFormat = new Intl.NumberFormat('ja-JP')
/** 件数を 3 桁区切りにする（例: 12345 → '12,345'） */
export const formatCount = (v: number) => countFormat.format(v)

type Formatter = (v: number) => string

// ── 共通の枠・吹き出し ──────────────────────────────────────────────────────

function ChartCard({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <div className="bg-white rounded-xl border shadow-sm p-5">
      <h3 className="text-sm font-semibold text-gray-800">{title}</h3>
      {note && <p className="text-xs text-gray-500 mt-0.5">{note}</p>}
      <div className="mt-3">{children}</div>
    </div>
  )
}

function Empty() {
  return <p className="text-sm text-gray-400 py-10 text-center">表示できるデータがありません</p>
}

/**
 * 吹き出し（ツールチップ）の中身。Recharts がマウス位置のデータを props で渡してくれる。
 * 値を太字で先に、系列名を後ろに置く（読む人が知りたいのは数値のほうなので）。
 */
function TooltipBox({ active, payload, label, formatValue, formatLabel, hideName }: {
  active?: boolean
  payload?: readonly { name?: unknown; value?: unknown; color?: string }[]
  label?: unknown
  formatValue: Formatter
  formatLabel?: (label: string) => string
  hideName?: boolean
}) {
  if (!active || !payload?.length) return null
  return (
    <div className="bg-white border border-gray-200 rounded-lg shadow-md px-3 py-2 text-xs">
      <p className="text-gray-500 mb-1">{formatLabel ? formatLabel(String(label)) : String(label)}</p>
      {payload.map((entry) => (
        <p key={String(entry.name)} className="flex items-center gap-2 whitespace-nowrap">
          {!hideName && <span className="inline-block w-3 h-0.5 rounded" style={{ background: entry.color }} />}
          <span className="font-semibold text-gray-900">{formatValue(Number(entry.value))}</span>
          {!hideName && <span className="text-gray-500">{String(entry.name)}</span>}
        </p>
      ))}
    </div>
  )
}

/** 凡例の文字を文字用の色にする（Recharts の初期設定は系列の色で文字を塗るため、読みにくい） */
const legendText = (value: string) => <span className="text-xs text-gray-600">{value}</span>

// ─────────────────────────────────────────────────────────────────────────────
// 折れ線グラフ
// ─────────────────────────────────────────────────────────────────────────────

export type LineSeries = { name: string; color: string; values: number[] }

export function TrendLineChart({
  title, note, labels, series, formatValue = formatCount, formatTick = formatValue, yAxisWidth = 44, height = 240,
}: {
  title: string
  note?: string
  labels: string[]          // 横軸（日付や月）のラベル
  series: LineSeries[]      // 系列（色の見分けやすさのため最大 3 本まで）
  formatValue?: Formatter   // 吹き出しの数値の書式
  formatTick?: Formatter    // 縦軸の目盛りの書式（短い表記にしたいとき）
  yAxisWidth?: number
  height?: number
}) {
  const hasData = labels.length > 0 && series.some((s) => s.values.some((v) => v !== 0))
  if (!hasData) return <ChartCard title={title} note={note}><Empty /></ChartCard>

  // Recharts は「1 行 = 横軸の 1 点」の形のデータを受け取る
  // 例: [{ label: '12/1', ログイン成功: 5, ログイン失敗: 0 }, ...]
  const data = labels.map((label, i) => ({
    label,
    ...Object.fromEntries(series.map((s) => [s.name, s.values[i] ?? 0])),
  }))
  // 件数のグラフでは目盛りに小数を出さない（「1.5 回」は意味がないため）
  const integerOnly = series.every((s) => s.values.every(Number.isInteger))
  const hasNegative = series.some((s) => s.values.some((v) => v < 0))

  return (
    <ChartCard title={title} note={note}>
      {/* ResponsiveContainer = 親の幅に合わせてグラフを伸縮させる入れ物 */}
      <ResponsiveContainer width="100%" height={height}>
        <LineChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis dataKey="label" tick={TICK} tickLine={false} axisLine={{ stroke: AXIS }} minTickGap={24} />
          <YAxis
            width={yAxisWidth} tick={TICK} tickLine={false} axisLine={false}
            tickFormatter={formatTick} allowDecimals={!integerOnly}
          />
          {/* cursor = マウス位置を示す縦線。線そのものを狙わなくても、近い点の値が出る */}
          <Tooltip cursor={{ stroke: '#9ca3af', strokeWidth: 1 }} content={<TooltipBox formatValue={formatValue} />} />
          {/* マイナスの値（赤字など）があるときは、0 の位置に基準線を引く */}
          {hasNegative && <ReferenceLine y={0} stroke="#9ca3af" strokeWidth={1} />}
          {series.length > 1 && (
            <Legend verticalAlign="top" align="right" iconType="plainline" height={28} formatter={legendText} />
          )}
          {series.map((s) => (
            <Line
              key={s.name} type="linear" dataKey={s.name} stroke={s.color} strokeWidth={2}
              dot={false}
              // マウスが指している点だけ表示。白い縁取りで線と重なっても見えるようにする
              activeDot={{ r: 4, stroke: '#ffffff', strokeWidth: 2 }}
              isAnimationActive={false}
            />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 縦棒グラフ（系列は 1 つ）
// ─────────────────────────────────────────────────────────────────────────────

export function ColumnChart({ title, note, labels, values, unit, tooltipLabel, height = 240 }: {
  title: string
  note?: string
  labels: string[]                           // 横軸のラベル（例: '0'〜'23'）
  values: number[]
  unit: string                               // 吹き出しの単位（例: '回'）
  tooltipLabel?: (label: string) => string   // 吹き出しの見出し（例: '9 時台'）
  height?: number
}) {
  if (labels.length === 0 || values.every((v) => v === 0)) {
    return <ChartCard title={title} note={note}><Empty /></ChartCard>
  }
  const data = labels.map((label, i) => ({ label, value: values[i] ?? 0 }))

  return (
    <ChartCard title={title} note={note}>
      <ResponsiveContainer width="100%" height={height}>
        <BarChart data={data} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis dataKey="label" tick={TICK} tickLine={false} axisLine={{ stroke: AXIS }} />
          <YAxis width={44} tick={TICK} tickLine={false} axisLine={false} tickFormatter={formatCount} allowDecimals={false} />
          <Tooltip
            cursor={{ fill: '#f3f4f6' }}
            content={<TooltipBox formatValue={(v) => `${formatCount(v)} ${unit}`} formatLabel={tooltipLabel} hideName />}
          />
          {/* 棒は細く（最大 24px）。上の角だけ丸め、下は基準線にぴったり付ける */}
          <Bar dataKey="value" name={unit} fill={CHART_COLORS.blue} maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 横棒グラフ（多い順のランキング）
// ─────────────────────────────────────────────────────────────────────────────

export function RankedBarChart({ title, note, items, unit }: {
  title: string
  note?: string
  items: { label: string; count: number }[]   // 多い順に並んでいること
  unit: string
}) {
  if (items.length === 0) return <ChartCard title={title} note={note}><Empty /></ChartCard>

  return (
    <ChartCard title={title} note={note}>
      {/* 項目数に合わせて高さを決める（1 項目あたり 28px） */}
      <ResponsiveContainer width="100%" height={items.length * 28 + 16}>
        {/* layout="vertical" = 棒を横向きにする指定（項目名が長くても読みやすい） */}
        <BarChart data={items} layout="vertical" margin={{ top: 0, right: 56, bottom: 0, left: 0 }}>
          <XAxis type="number" hide />
          <YAxis
            type="category" dataKey="label" width={132}
            tick={{ fontSize: 12, fill: '#374151' }} tickLine={false} axisLine={false}
          />
          <Tooltip
            cursor={{ fill: '#f3f4f6' }}
            content={<TooltipBox formatValue={(v) => `${formatCount(v)} ${unit}`} hideName />}
          />
          <Bar dataKey="count" name={unit} fill={CHART_COLORS.blue} maxBarSize={14} radius={[0, 4, 4, 0]} isAnimationActive={false}>
            {/* 棒の先に数値を出す。吹き出しを見なくても値が読める */}
            <LabelList
              dataKey="count" position="right" fontSize={12} fill="#111827"
              formatter={(v: unknown) => formatCount(Number(v))}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  )
}
