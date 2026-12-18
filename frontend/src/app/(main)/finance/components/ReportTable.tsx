'use client'
import { clsx } from 'clsx'
import { formatYen, type Report } from '../lib'

/**
 * ReportTable = PL・BS を「科目 × 期間」の表で表示する。
 * 行の種類（kind）ごとに見た目を変えて、小計・利益・合計を見分けやすくしている。
 */
export default function ReportTable({ report }: { report: Report }) {
  const { periods, rows } = report
  // 金額がすべて 0 の内訳行は出さない（小計・利益・合計は 0 でも出す）
  const visible = rows.filter((r) => r.kind !== 'detail' || r.values.some((v) => v !== 0))

  return (
    <div className="bg-white rounded-xl border shadow-sm overflow-x-auto">
      <table className="min-w-full text-sm border-collapse">
        <thead>
          <tr className="bg-gray-50 text-gray-600">
            {/* sticky = 横スクロールしても科目名の列を左端に固定する */}
            <th className="sticky left-0 z-10 bg-gray-50 text-left font-medium px-4 py-2 min-w-[15rem]">科目</th>
            {periods.map((p) => (
              <th key={p.key} className={clsx('text-right font-medium px-3 py-2 whitespace-nowrap', p.is_future && 'text-gray-300')}>
                {p.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {visible.map((row) => {
            if (row.kind === 'heading') {
              return (
                <tr key={row.key} className="bg-gray-100">
                  <td className="sticky left-0 z-10 bg-gray-100 px-4 py-1.5 font-semibold text-gray-700">{row.label}</td>
                  <td colSpan={periods.length} />
                </tr>
              )
            }
            const strong = row.kind === 'profit' || row.kind === 'total'
            const bg = strong ? 'bg-blue-50' : 'bg-white'
            return (
              <tr key={row.key} className={clsx('border-t border-gray-100', bg)}>
                <td className={clsx(
                  'sticky left-0 z-10 px-4 py-1.5 whitespace-nowrap', bg,
                  row.kind === 'detail' ? 'pl-9 text-gray-600' : 'text-gray-900',
                  (strong || row.kind === 'section') && 'font-semibold',
                )}>
                  {row.label}
                  {row.auto && (
                    <span
                      data-help="経費申請・給与明細・資産台帳など、他の機能のデータから自動で集計した科目です。"
                      className="ml-2 text-[10px] font-normal px-1.5 py-0.5 rounded bg-gray-100 text-gray-500 border border-gray-200"
                    >自動</span>
                  )}
                </td>
                {row.values.map((v, i) => (
                  <td key={periods[i].key} className={clsx(
                    // tabular-nums = 数字の幅をそろえて、桁を縦に比較しやすくする
                    'text-right px-3 py-1.5 whitespace-nowrap tabular-nums',
                    periods[i].is_future ? 'text-gray-300' : row.kind === 'detail' ? 'text-gray-600' : 'text-gray-900',
                    (strong || row.kind === 'section') && 'font-semibold',
                  )}>
                    {v === 0 && row.kind === 'detail' ? '-' : formatYen(v)}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
