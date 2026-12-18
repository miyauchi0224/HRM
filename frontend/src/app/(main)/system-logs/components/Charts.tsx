'use client'
/**
 * システムログ画面のグラフ部品（SVG で自作。追加ライブラリ不要）。
 *
 *   - LineChart   … 日ごとの推移を見る折れ線グラフ
 *   - ColumnChart … 時間帯ごとの件数を見る縦棒グラフ
 *   - RankedBars  … 多い順に並べて比べる横棒グラフ
 *
 * 共通の設計ルール
 *   - 縦軸は 1 本だけ。単位や桁が違う値は別々のグラフに分ける。
 *   - 色だけに頼らない: 系列が 2 つ以上なら凡例を出す。同じ数値は表（各タブ）でも確認できる。
 *   - マウスを乗せる / キーボードの ←→ で、その位置の値を吹き出しに表示する。
 *   - 文字は常に文字用の色（灰・黒）。系列の色は線や棒だけに使う。
 */
import { useState } from 'react'

// 色（色覚の多様性に配慮して検証済みの並び。順番を入れ替えないこと）
export const SERIES_COLORS = { blue: '#257de0', orange: '#f47230' }
const GRID = '#e7e7e7'       // 目盛り線（控えめ）
const AXIS = '#c2c2c2'       // 基準線（0 の線）
const TEXT_SUB = '#666666'   // 軸ラベルなどの補助テキスト

const number = new Intl.NumberFormat('ja-JP')
export const formatCount = (v: number) => number.format(v)

/** 目盛りが「きりのいい数字」になるように、0 からの上限と刻みを決める */
function niceScale(max: number) {
  if (max <= 0) return { hi: 4, ticks: [0, 1, 2, 3, 4] }
  const rough = max / 4
  const pow = Math.pow(10, Math.floor(Math.log10(rough)))
  // 件数なので刻みは 1 未満にしない
  const step = Math.max(1, [1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= rough) ?? rough)
  const hi = Math.ceil(max / step) * step
  const ticks: number[] = []
  for (let v = 0; v <= hi + step / 2; v += step) ticks.push(v)
  return { hi, ticks }
}

function ChartCard({ title, note, legend, children }: {
  title: string; note?: string; legend?: React.ReactNode; children: React.ReactNode
}) {
  return (
    <div className="bg-white rounded-xl border shadow-sm p-5">
      <div className="flex flex-wrap items-start justify-between gap-2 mb-2">
        <div>
          <h3 className="text-sm font-semibold text-gray-800">{title}</h3>
          {note && <p className="text-xs text-gray-500 mt-0.5">{note}</p>}
        </div>
        {legend}
      </div>
      {children}
    </div>
  )
}

function Empty() {
  return <p className="text-sm text-gray-400 py-10 text-center">この期間のデータはありません</p>
}

// ─────────────────────────────────────────────────────────────────────────────
// 折れ線グラフ
// ─────────────────────────────────────────────────────────────────────────────

export type LineSeries = { name: string; color: string; values: number[] }

export function LineChart({ title, note, labels, series }: {
  title: string; note?: string
  labels: string[]         // 横軸（日付）のラベル
  series: LineSeries[]     // 系列（最大 2 本を想定）
}) {
  const [hover, setHover] = useState<number | null>(null)   // マウスが指している日の番号
  const W = 720, H = 240
  const PAD = { top: 14, right: 16, bottom: 28, left: 44 }

  const n = labels.length
  const all = series.flatMap((s) => s.values)
  if (n === 0 || all.every((v) => v === 0)) {
    return <ChartCard title={title} note={note}><Empty /></ChartCard>
  }

  const { hi, ticks } = niceScale(Math.max(...all))
  const plotW = W - PAD.left - PAD.right
  const plotH = H - PAD.top - PAD.bottom
  const x = (i: number) => PAD.left + (n === 1 ? plotW / 2 : (plotW * i) / (n - 1))
  const y = (v: number) => PAD.top + plotH * (1 - v / hi)

  // マウス位置から、いちばん近い日の番号を求める（線そのものを狙わなくてよい）
  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const px = ((e.clientX - rect.left) / rect.width) * W
    const i = n === 1 ? 0 : Math.round(((px - PAD.left) / plotW) * (n - 1))
    setHover(Math.max(0, Math.min(n - 1, i)))
  }
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowRight') setHover((h) => Math.min(n - 1, (h ?? -1) + 1))
    else if (e.key === 'ArrowLeft') setHover((h) => Math.max(0, (h ?? n) - 1))
    else if (e.key === 'Escape') setHover(null)
  }

  // 横軸ラベルは混み合わないよう、6 個程度に間引く
  const labelStep = Math.max(1, Math.ceil(n / 6))

  return (
    <ChartCard
      title={title}
      note={note}
      legend={series.length > 1 && (
        <ul className="flex flex-wrap gap-4 text-xs text-gray-600">
          {series.map((s) => (
            <li key={s.name} className="flex items-center gap-1.5">
              <span className="inline-block w-4 h-0.5 rounded" style={{ background: s.color }} />
              {s.name}
            </li>
          ))}
        </ul>
      )}
    >
      <div className="relative">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="w-full h-auto outline-none focus-visible:ring-2 focus-visible:ring-blue-400 rounded"
          role="img"
          aria-label={`${title}（折れ線グラフ。左右キーで日付を移動できます）`}
          tabIndex={0}
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
          onKeyDown={onKey}
          onBlur={() => setHover(null)}
        >
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} stroke={t === 0 ? AXIS : GRID} strokeWidth={1} />
              <text x={PAD.left - 8} y={y(t)} textAnchor="end" dominantBaseline="middle" fontSize={11} fill={TEXT_SUB}>
                {formatCount(t)}
              </text>
            </g>
          ))}
          {labels.map((label, i) => i % labelStep === 0 && (
            <text key={label} x={x(i)} y={H - 8} textAnchor="middle" fontSize={11} fill={TEXT_SUB}>{label}</text>
          ))}
          {hover !== null && (
            <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + plotH} stroke="#9ca3af" strokeWidth={1} />
          )}
          {series.map((s) => (
            <g key={s.name}>
              <polyline
                fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
                points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}
              />
              {s.values.map((v, i) => (i === hover || n === 1) && (
                // 白い縁取り（2px）で、線と重なっても点が見えるようにする
                <circle key={i} cx={x(i)} cy={y(v)} r={4} fill={s.color} stroke="#ffffff" strokeWidth={2} />
              ))}
            </g>
          ))}
        </svg>

        {hover !== null && (
          <div
            className="absolute top-2 pointer-events-none bg-white border border-gray-200 rounded-lg shadow-md px-3 py-2 text-xs z-10"
            style={{
              left: `${(x(hover) / W) * 100}%`,
              // 右半分にあるときは左側に出して、はみ出しを防ぐ
              transform: hover > (n - 1) / 2 ? 'translateX(calc(-100% - 10px))' : 'translateX(10px)',
            }}
          >
            <p className="text-gray-500 mb-1">{labels[hover]}</p>
            {series.map((s) => (
              <p key={s.name} className="flex items-center gap-2 whitespace-nowrap">
                <span className="inline-block w-3 h-0.5 rounded" style={{ background: s.color }} />
                <span className="font-semibold text-gray-900">{formatCount(s.values[hover])}</span>
                <span className="text-gray-500">{s.name}</span>
              </p>
            ))}
          </div>
        )}
      </div>
    </ChartCard>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 縦棒グラフ（系列は 1 つ）
// ─────────────────────────────────────────────────────────────────────────────

export function ColumnChart({ title, note, labels, values, unit, tooltipLabel }: {
  title: string; note?: string
  labels: string[]                      // 横軸のラベル（例: '0'〜'23'）
  values: number[]
  unit: string                          // 吹き出しの単位（例: '回'）
  tooltipLabel: (label: string) => string   // 吹き出しの見出し（例: '9 時台'）
}) {
  const [hover, setHover] = useState<number | null>(null)
  const W = 720, H = 240
  const PAD = { top: 14, right: 16, bottom: 28, left: 44 }

  const n = labels.length
  if (n === 0 || values.every((v) => v === 0)) {
    return <ChartCard title={title} note={note}><Empty /></ChartCard>
  }

  const { hi, ticks } = niceScale(Math.max(...values))
  const plotW = W - PAD.left - PAD.right
  const plotH = H - PAD.top - PAD.bottom
  const band = plotW / n                       // 棒 1 本ぶんの枠の幅
  const barW = Math.min(24, band - 2)          // 棒は細く（最大 24px）、隣とは 2px 以上あける
  const y = (v: number) => PAD.top + plotH * (1 - v / hi)
  const baseline = y(0)
  const labelStep = Math.max(1, Math.ceil(n / 12))

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowRight') setHover((h) => Math.min(n - 1, (h ?? -1) + 1))
    else if (e.key === 'ArrowLeft') setHover((h) => Math.max(0, (h ?? n) - 1))
    else if (e.key === 'Escape') setHover(null)
  }

  /** 上の角だけ丸い棒（下は基準線にぴったり付ける） */
  const barPath = (cx: number, top: number) => {
    const left = cx - barW / 2, right = cx + barW / 2
    const r = Math.min(4, (baseline - top) / 2, barW / 2)
    return `M${left},${baseline} V${top + r} Q${left},${top} ${left + r},${top} H${right - r} Q${right},${top} ${right},${top + r} V${baseline} Z`
  }

  return (
    <ChartCard title={title} note={note}>
      <div className="relative">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="w-full h-auto outline-none focus-visible:ring-2 focus-visible:ring-blue-400 rounded"
          role="img"
          aria-label={`${title}（縦棒グラフ。左右キーで移動できます）`}
          tabIndex={0}
          onPointerLeave={() => setHover(null)}
          onKeyDown={onKey}
          onBlur={() => setHover(null)}
        >
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} stroke={t === 0 ? AXIS : GRID} strokeWidth={1} />
              <text x={PAD.left - 8} y={y(t)} textAnchor="end" dominantBaseline="middle" fontSize={11} fill={TEXT_SUB}>
                {formatCount(t)}
              </text>
            </g>
          ))}
          {labels.map((label, i) => {
            const cx = PAD.left + band * (i + 0.5)
            return (
              <g key={label}>
                {values[i] > 0 && (
                  <path d={barPath(cx, y(values[i]))} fill={SERIES_COLORS.blue} opacity={hover === null || hover === i ? 1 : 0.45} />
                )}
                {i % labelStep === 0 && (
                  <text x={cx} y={H - 8} textAnchor="middle" fontSize={11} fill={TEXT_SUB}>{label}</text>
                )}
                {/* 透明な当たり判定（棒より広い枠全体）。値が 0 の時間帯でも読める */}
                <rect
                  x={PAD.left + band * i} y={PAD.top} width={band} height={plotH}
                  fill="transparent" onPointerEnter={() => setHover(i)}
                />
              </g>
            )
          })}
        </svg>

        {hover !== null && (
          <div
            className="absolute top-2 pointer-events-none bg-white border border-gray-200 rounded-lg shadow-md px-3 py-2 text-xs z-10 whitespace-nowrap"
            style={{
              left: `${((PAD.left + band * (hover + 0.5)) / W) * 100}%`,
              transform: hover > (n - 1) / 2 ? 'translateX(calc(-100% - 14px))' : 'translateX(14px)',
            }}
          >
            <p className="text-gray-500 mb-0.5">{tooltipLabel(labels[hover])}</p>
            <p className="font-semibold text-gray-900">{formatCount(values[hover])} {unit}</p>
          </div>
        )}
      </div>
    </ChartCard>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 横棒グラフ（多い順のランキング）
// ─────────────────────────────────────────────────────────────────────────────

export function RankedBars({ title, note, items, unit }: {
  title: string; note?: string
  items: { label: string; count: number }[]   // 多い順に並んでいること
  unit: string
}) {
  if (items.length === 0) {
    return <ChartCard title={title} note={note}><Empty /></ChartCard>
  }
  const max = Math.max(...items.map((i) => i.count), 1)

  return (
    <ChartCard title={title} note={note}>
      {/* 名前・棒・数値を 1 行に並べる。数値は棒の先に必ず表示するので、色や長さだけに頼らない */}
      <ul className="space-y-2 mt-3">
        {items.map((item) => (
          <li
            key={item.label}
            className="grid grid-cols-[9rem_1fr_auto] items-center gap-3 text-xs group"
            title={`${item.label}: ${formatCount(item.count)} ${unit}`}
          >
            <span className="truncate text-gray-700">{item.label}</span>
            <span className="h-3 block">
              <span
                className="block h-3 rounded-r transition-opacity group-hover:opacity-80"
                style={{ width: `${Math.max(1, (item.count / max) * 100)}%`, background: SERIES_COLORS.blue }}
              />
            </span>
            <span className="tabular-nums text-gray-900 font-medium">{formatCount(item.count)}</span>
          </li>
        ))}
      </ul>
    </ChartCard>
  )
}
