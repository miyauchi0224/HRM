'use client'
import { TrendLineChart, type LineSeries } from '@/components/charts'
import { formatYenCompact, formatYen } from '../lib'

/**
 * TrendChart = 金額の推移を見るための折れ線グラフ。
 *
 * 描画は共通グラフ部品（Recharts 製の TrendLineChart）に任せ、ここでは
 * 「金額（円）としての書式」だけを指定している。
 *
 * - 縦軸は1本だけ（すべて「円」）。単位の違う値を1つのグラフに混ぜない。
 * - 縦軸の目盛りは「万」「億」の短い表記、吹き出しは「¥1,234,567」の正確な表記。
 * - 色だけに頼らない: 凡例（系列名）を表示し、同じ数値は下の表でも確認できる。
 */

export type Series = LineSeries

type Props = {
  title: string
  labels: string[]     // 横軸（期間）のラベル
  series: Series[]     // 系列（最大3本を想定）
}

export default function TrendChart({ title, labels, series }: Props) {
  return (
    <TrendLineChart
      title={title}
      labels={labels}
      series={series}
      formatValue={formatYen}
      formatTick={formatYenCompact}
      yAxisWidth={56}
      height={260}
    />
  )
}
