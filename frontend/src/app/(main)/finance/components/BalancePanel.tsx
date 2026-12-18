'use client'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import api from '@/lib/api'
import { BALANCE_CATEGORIES, errorMessage, formatYen } from '../lib'

/**
 * BalancePanel = 月末残高（現金預金・借入金・資本金など）の入力と一覧。BS（貸借対照表）の元データになる。
 * 入力した残高は、次に同じ名称の残高を入力するまで翌月以降に繰り越される。
 * PC などの固定資産は「資産管理」の台帳から自動で集計されるので、ここには入力しない。
 */

type Balance = {
  id: string; year: number; month: number; category: string; category_label: string
  name: string; amount: number; note: string
}

const thisMonth = () => new Date().toISOString().slice(0, 7)   // 例: "2026-12"
const emptyForm = () => ({ ym: thisMonth(), category: 'current_asset', name: '', amount: '', note: '' })

export default function BalancePanel({ canEdit }: { canEdit: boolean }) {
  const qc = useQueryClient()
  const [form, setForm] = useState(emptyForm())
  const [editingId, setEditingId] = useState<string | null>(null)   // null = 新規登録モード
  const [error, setError] = useState('')

  const { data: balances = [], isLoading } = useQuery<Balance[]>({
    queryKey: ['finance-balances'],
    queryFn: () => api.get('/api/v1/finance/balances/').then((r) => r.data.results ?? r.data),
  })

  // 登録・更新・削除のあと、一覧と集計レポート（BS）を取り直す
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['finance-balances'] })
    qc.invalidateQueries({ queryKey: ['finance-report'] })
  }

  const saveMut = useMutation({
    mutationFn: () => {
      // <input type="month"> の値 "2026-04" を 年 と 月 に分ける
      const [year, month] = form.ym.split('-').map(Number)
      const payload = { year, month, category: form.category, name: form.name.trim(), amount: Number(form.amount), note: form.note }
      return editingId
        ? api.patch(`/api/v1/finance/balances/${editingId}/`, payload)
        : api.post('/api/v1/finance/balances/', payload)
    },
    onSuccess: () => { refresh(); setForm(emptyForm()); setEditingId(null); setError('') },
    onError: (e) => setError(errorMessage(e)),
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/finance/balances/${id}/`),
    onSuccess: refresh,
    onError: (e) => setError(errorMessage(e)),
  })

  const startEdit = (b: Balance) => {
    setEditingId(b.id)
    setForm({ ym: `${b.year}-${String(b.month).padStart(2, '0')}`, category: b.category,
              name: b.name, amount: String(b.amount), note: b.note })
  }

  const examples = BALANCE_CATEGORIES.find((c) => c.value === form.category)?.examples ?? []
  const valid = form.ym && form.name.trim() && form.amount !== '' && Number(form.amount) >= 0
  const input = 'border rounded-lg px-3 py-2 text-sm w-full'

  return (
    <div className="space-y-4">
      {canEdit && (
        <div className="bg-white rounded-xl border shadow-sm p-5">
          <h3 className="text-sm font-semibold text-gray-800 mb-1">{editingId ? '残高を編集' : '月末残高を登録'}</h3>
          <p className="text-xs text-gray-500 mb-3">
            入力した残高は翌月以降に繰り越されます。金額が変わった月だけ入力してください。
            PCなどの資産は「資産管理」の台帳から自動で集計されます。
          </p>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <label className="text-xs text-gray-600">年月（月末時点）
              <input type="month" className={input} value={form.ym} onChange={(e) => setForm({ ...form, ym: e.target.value })} />
            </label>
            <label className="text-xs text-gray-600">区分
              <select className={input} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {BALANCE_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
              </select>
            </label>
            <label className="text-xs text-gray-600">名称
              <input className={input} list="finance-balance-examples" placeholder={`例: ${examples[0] ?? ''}`}
                     value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
              <datalist id="finance-balance-examples">
                {examples.map((s) => <option key={s} value={s} />)}
              </datalist>
            </label>
            <label className="text-xs text-gray-600">残高（円）
              <input type="number" min={0} className={input} value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />
            </label>
            <label className="text-xs text-gray-600 col-span-2 md:col-span-4">備考
              <input className={input} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
            </label>
          </div>
          {error && <p className="text-sm text-red-600 mt-3">{error}</p>}
          <div className="flex gap-2 mt-4">
            <button
              onClick={() => saveMut.mutate()}
              disabled={!valid || saveMut.isPending}
              data-help={editingId
                ? '入力した内容でこの残高を更新します。BSの集計にもすぐ反映されます。'
                : '入力した月末残高を登録します。その月以降のBSに反映されます。完済などで残高がなくなったら 0 を登録します。'}
              className="flex items-center gap-1 bg-blue-600 text-white px-4 py-2 rounded-lg text-sm hover:bg-blue-700 disabled:opacity-50"
            >
              <Plus size={14} /> {editingId ? '更新' : '登録'}
            </button>
            {editingId && (
              <button onClick={() => { setEditingId(null); setForm(emptyForm()); setError('') }}
                      className="border text-gray-700 px-4 py-2 rounded-lg text-sm hover:bg-gray-50">
                編集をやめる
              </button>
            )}
          </div>
        </div>
      )}

      <div className="bg-white rounded-xl border shadow-sm overflow-x-auto">
        <table className="min-w-full text-sm">
          <thead className="bg-gray-50 text-gray-600">
            <tr>
              <th className="text-left font-medium px-4 py-2">年月</th>
              <th className="text-left font-medium px-3 py-2">区分</th>
              <th className="text-left font-medium px-3 py-2">名称</th>
              <th className="text-right font-medium px-3 py-2">残高</th>
              <th className="text-left font-medium px-3 py-2">備考</th>
              {canEdit && <th className="px-3 py-2" />}
            </tr>
          </thead>
          <tbody>
            {balances.map((b) => (
              <tr key={b.id} className="border-t border-gray-100">
                <td className="px-4 py-2 whitespace-nowrap">{b.year}年{b.month}月末</td>
                <td className="px-3 py-2 whitespace-nowrap">{b.category_label}</td>
                <td className="px-3 py-2">{b.name}</td>
                <td className="px-3 py-2 text-right tabular-nums whitespace-nowrap">{formatYen(b.amount)}</td>
                <td className="px-3 py-2 text-gray-500">{b.note}</td>
                {canEdit && (
                  <td className="px-3 py-2 whitespace-nowrap text-right">
                    <button onClick={() => startEdit(b)} aria-label="編集"
                            data-help="この残高の内容を上の入力欄に読み込んで、編集できるようにします。"
                            className="p-1.5 text-gray-400 hover:text-blue-600"><Pencil size={14} /></button>
                    <button onClick={() => { if (confirm('この残高を削除しますか？')) deleteMut.mutate(b.id) }} aria-label="削除"
                            data-help="この残高を削除します（確認あり）。削除すると、その前に入力した残高が繰り越されます。"
                            className="p-1.5 text-gray-400 hover:text-red-600"><Trash2 size={14} /></button>
                  </td>
                )}
              </tr>
            ))}
            {!isLoading && balances.length === 0 && (
              <tr><td colSpan={6} className="px-4 py-8 text-center text-gray-400">残高はまだ登録されていません</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
