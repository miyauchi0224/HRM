'use client'
/**
 * 「あなたの承認待ち」パネル（電子稟議ページ用）
 *
 * いま自分の承認番になっている稟議を表示する。
 * 代理承認（他の承認者の代わりに処理する案件）には「（○○の代理）」のラベルを付ける。
 */
import { Bell, UserCheck } from 'lucide-react'

/** 承認待ちの 1 件。my_step に「誰の番として処理するか」が入っている */
export interface PendingForMeItem {
  id: string
  title: string
  applicant_name: string
  amount: number | null
  my_step: {
    step_id: string
    order: number
    is_proxy: boolean        // true = 代理として処理する
    approver: string
    approver_name: string    // 本来の承認者（代理の場合は委任元）
  }
}

export default function PendingForMePanel<T extends PendingForMeItem>({ items, onSelect }: {
  items: T[]
  onSelect: (item: T) => void
}) {
  // 承認待ちが無いときは何も表示しない（画面をすっきりさせる）
  if (items.length === 0) return null

  const proxyCount = items.filter((i) => i.my_step.is_proxy).length

  return (
    <div className="bg-yellow-50 border border-yellow-200 rounded-xl p-4 mb-6">
      <p className="flex items-center gap-2 text-sm font-semibold text-yellow-800 mb-3">
        <Bell size={16} />
        あなたの承認待ち {items.length}件
        {proxyCount > 0 && (
          <span className="text-xs font-medium bg-purple-100 text-purple-700 px-2 py-0.5 rounded-full">
            うち代理 {proxyCount}件
          </span>
        )}
      </p>
      <ul className="space-y-2">
        {items.map((item) => (
          <li key={item.id} className="flex items-center justify-between gap-3 bg-white rounded-lg border border-yellow-100 px-3 py-2">
            <div className="min-w-0">
              <p className="text-sm font-medium text-gray-800 truncate">
                {item.title}
                {item.amount != null && (
                  <span className="ml-2 text-xs text-gray-600">¥{item.amount.toLocaleString()}</span>
                )}
              </p>
              <p className="text-xs text-gray-500 flex items-center gap-2 flex-wrap">
                <span>起案者: {item.applicant_name}</span>
                {item.my_step.is_proxy && (
                  <span className="flex items-center gap-1 text-purple-700 bg-purple-50 border border-purple-200 px-1.5 py-0.5 rounded-full">
                    <UserCheck size={11} />
                    （{item.my_step.approver_name}の代理）
                  </span>
                )}
              </p>
            </div>
            <button
              onClick={() => onSelect(item)}
              data-help="この申請の内容を確認し、承認または却下する画面を開きます。"
              className="shrink-0 text-xs bg-green-100 text-green-700 px-3 py-1.5 rounded-lg hover:bg-green-200"
            >承認/却下</button>
          </li>
        ))}
      </ul>
    </div>
  )
}
