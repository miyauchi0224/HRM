'use client'
import { useState } from 'react'
import { formatYenCompact, formatYen } from '../lib'

/**
 * TrendChart = 推移を見るための折れ線グラフ（SVG で自作。追加ライブラリ不要）。
 *
 * 設計のポイント
 * - 縦軸は1本だけ（すべて「円」）。単位の違う値を1つのグラフに混ぜない。
 * - マウスを乗せると縦線（クロスヘア）がいちばん近い月に吸着し、全系列の値を1つの吹き出しに出す。
 * - 色だけに頼らない: 凡例（系列名）を必ず表示し、同じ数値は下の表でも確認できる。
 * - キーボードでも読める: グラフにフォーカスして ←→ キーで月を移動できる。
 */

export type Series = { name: string; color: string; values: number[] }

type Props = {
  title: string
  labels: string[]     // 横軸（期間）のラベル
  series: Series[]     // 系列（最大3本を想定）
}

// 描画領域（viewBox 内の座標）。SVG は幅100%で伸縮する。
const W = 720, H = 260
const PAD = { top: 16, right: 20, bottom: 30, left: 56 }
const GRID = '#e5e7eb'        // 目盛り線（控えめな灰色）
const TEXT_SUB = '#6b7280'    // 補助テキスト

/** 目盛りが「きりのいい数字」になるように、最小・最大・刻み幅を決める */
function niceScale(min: number, max: number) {
  if (min === max) max = min + 1
  const rough = (max - min) / 4
  const pow = Math.pow(10, Math.floor(Math.log10(rough)))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= rough) ?? rough
  const lo = Math.floor(min / step) * step
  const hi = Math.ceil(max / step) * step
  const ticks: number[] = []
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(v)
  return { lo, hi, ticks }
}

export default function TrendChart({ title, labels, series }: Props) {
  const [hover, setHover] = useState<number | null>(null)   // マウスが指している期間の番号

  const n = labels.length
  const all = series.flatMap((s) => s.values)
  if (n === 0 || all.length === 0) {
    return (
      <div className="bg-white rounded-xl border shadow-sm p-5">
        <h3 className="text-sm font-semibold text-gray-800">{title}</h3>
        <p className="text-sm text-gray-400 py-10 text-center">表示できるデータがありません</p>
      </div>
    )
  }

  // 0 を必ず含める（利益がマイナスの月も正しい位置に描くため）
  const { lo, hi, ticks } = niceScale(Math.min(0, ...all), Math.max(0, ...all))
  const plotW = W - PAD.left - PAD.right
  const plotH = H - PAD.top - PAD.bottom
  const x = (i: number) => PAD.left + (n === 1 ? plotW / 2 : (plotW * i) / (n - 1))
  const y = (v: number) => PAD.top + plotH * (1 - (v - lo) / (hi - lo))

  // マウス位置から、いちばん近い期間の番号を求める
  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect()
    const px = ((e.clientX - rect.left) / rect.width) * W
    const i = n === 1 ? 0 : Math.round(((px - PAD.left) / plotW) * (n - 1))
    setHover(Math.max(0, Math.min(n - 1, i)))
  }
  // ←→ キーで期間を移動（キーボード操作用）
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowRight') setHover((h) => Math.min(n - 1, (h ?? -1) + 1))
    else if (e.key === 'ArrowLeft') setHover((h) => Math.max(0, (h ?? n) - 1))
    else if (e.key === 'Escape') setHover(null)
  }

  // 横軸ラベルは混み合わないよう、多いときは1つおきに表示
  const labelStep = n > 8 ? 2 : 1

  return (
    <div className="bg-white rounded-xl border shadow-sm p-5">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
        <h3 className="text-sm font-semibold text-gray-800">{title}</h3>
        {/* 凡例: 色 + 系列名（色だけで見分けさせない） */}
        <ul className="flex flex-wrap gap-4 text-xs text-gray-600">
          {series.map((s) => (
            <li key={s.name} className="flex items-center gap-1.5">
              <span className="inline-block w-4 h-0.5 rounded" style={{ background: s.color }} />
              {s.name}
            </li>
          ))}
        </ul>
      </div>

      <div className="relative">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="w-full h-auto outline-none focus-visible:ring-2 focus-visible:ring-blue-400 rounded"
          role="img"
          aria-label={`${title}（折れ線グラフ。左右キーで期間を移動できます。同じ数値は表でも確認できます）`}
          tabIndex={0}
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
          onKeyDown={onKey}
          onBlur={() => setHover(null)}
        >
          {/* 目盛り線と縦軸の数値 */}
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)}
                    stroke={t === 0 ? '#9ca3af' : GRID} strokeWidth={1} />
              <text x={PAD.left - 8} y={y(t)} textAnchor="end" dominantBaseline="middle"
                    fontSize={11} fill={TEXT_SUB}>{formatYenCompact(t)}</text>
            </g>
          ))}

          {/* 横軸ラベル */}
          {labels.map((label, i) => (i % labelStep === 0 || i === n - 1) && (
            <text key={label} x={x(i)} y={H - 8} textAnchor="middle" fontSize={11} fill={TEXT_SUB}>{label}</text>
          ))}

          {/* クロスヘア（マウスが指している期間の縦線） */}
          {hover !== null && (
            <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + plotH} stroke="#9ca3af" strokeWidth={1} />
          )}

          {/* 折れ線（太さ2px）と点 */}
          {series.map((s) => (
            <g key={s.name}>
              <polyline
                fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round"
                points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}
              />
              {s.values.map((v, i) => (i === hover || i === n - 1 || n === 1) && (
                // 白い縁取り（2px）で、線と重なっても点が見えるようにする
                <circle key={i} cx={x(i)} cy={y(v)} r={4} fill={s.color} stroke="#ffffff" strokeWidth={2} />
              ))}
            </g>
          ))}
        </svg>

        {/* 吹き出し: 指している期間の全系列の値をまとめて表示 */}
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
                <span className="font-semibold text-gray-900">{formatYen(s.values[hover])}</span>
                <span className="text-gray-500">{s.name}</span>
              </p>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
