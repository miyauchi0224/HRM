'use client'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import api from '@/lib/api'
import { ENTRY_CATEGORIES, errorMessage, formatYen } from '../lib'

/**
 * EntryPanel = 取引（売上・費用）の入力と一覧。PL（損益計算書）の元データになる。
 * 経費申請・給与明細・減価償却費は自動で集計されるので、ここには入力しない。
 */

type Entry = {
  id: string; date: string; category: string; category_label: string
  subject: string; amount: number; counterparty: string; description: string
}

const today = () => new Date().toISOString().slice(0, 10)
const emptyForm = () => ({ date: today(), category: 'sales', subject: '', amount: '', counterparty: '', description: '' })

export default function EntryPanel({ fiscalYear, canEdit }: { fiscalYear: number; canEdit: boolean }) {
  const qc = useQueryClient()
  const [form, setForm] = useState(emptyForm())
  const [editingId, setEditingId] = useState<string | null>(null)   // null = 新規登録モード
  const [error, setError] = useState('')

  const { data: entries = [], isLoading } = useQuery<Entry[]>({
    queryKey: ['finance-entries', fiscalYear],
    queryFn: () => api.get(`/api/v1/finance/entries/?fiscal_year=${fiscalYear}`).then((r) => r.data.results ?? r.data),
  })

  // 登録・更新・削除のあと、一覧と集計レポート（PL）を取り直す
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['finance-entries'] })
    qc.invalidateQueries({ queryKey: ['finance-report'] })
  }

  const saveMut = useMutation({
    mutationFn: () => {
      const payload = { ...form, amount: Number(form.amount) }
      return editingId
        ? api.patch(`/api/v1/finance/entries/${editingId}/`, payload)
        : api.post('/api/v1/finance/entries/', payload)
    },
    onSuccess: () => { refresh(); setForm(emptyForm()); setEditingId(null); setError('') },
    onError: (e) => setError(errorMessage(e)),
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/finance/entries/${id}/`),
    onSuccess: refresh,
    onError: (e) => setError(errorMessage(e)),
  })

  const startEdit = (e: Entry) => {
    setEditingId(e.id)
    setForm({ date: e.date, category: e.category, subject: e.subject, amount: String(e.amount),
              counterparty: e.counterparty, description: e.description })
  }

  const examples = ENTRY_CATEGORIES.find((c) => c.value === form.category)?.examples ?? []
  const valid = form.date && form.subject.trim() && Number(form.amount) > 0
  const input = 'border rounded-lg px-3 py-2 text-sm w-full'

  return (
    <div className="space-y-4">
      {canEdit && (
        <div className="bg-white rounded-xl border shadow-sm p-5">
          <h3 className="text-sm font-semibold text-gray-800 mb-1">{editingId ? '取引を編集' : '取引を登録'}</h3>
          <p className="text-xs text-gray-500 mb-3">
            経費申請（承認済）・給与明細（確定済）・資産の減価償却費は自動で集計されるため、ここに入力する必要はありません。
          </p>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <label className="text-xs text-gray-600">計上日
              <input type="date" className={input} value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} />
            </label>
            <label className="text-xs text-gray-600">区分
              <select className={input} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
                {ENTRY_CATEGORIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
              </select>
            </label>
            <label className="text-xs text-gray-600">科目名
              {/* datalist = 入力候補を出す仕組み。候補以外の科目名も自由に入力できる */}
              <input className={input} list="finance-subject-examples" placeholder={`例: ${examples[0] ?? ''}`}
                     value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} />
              <datalist id="finance-subject-examples">
                {examples.map((s) => <option key={s} value={s} />)}
              </datalist>
            </label>
            <label className="text-xs text-gray-600">金額（円）
              <input type="number" min={1} className={input} value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />
            </label>
            <label className="text-xs text-gray-600 col-span-2">取引先
              <input className={input} value={form.counterparty} onChange={(e) => setForm({ ...form, counterparty: e.target.value })} />
            </label>
            <label className="text-xs text-gray-600 col-span-2">摘要（メモ）
              <input className={input} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
          </div>
          {error && <p className="text-sm text-red-600 mt-3">{error}</p>}
          <div className="flex gap-2 mt-4">
            <button
              onClick={() => saveMut.mutate()}
              disabled={!valid || saveMut.isPending}
              data-help={editingId
                ? '入力した内容でこの取引を更新します。PLの集計にもすぐ反映されます。'
                : '入力した取引を登録します。計上日の月のPLに集計されます。'}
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
              <th className="text-left font-medium px-4 py-2">計上日</th>
              <th className="text-left font-medium px-3 py-2">区分</th>
              <th className="text-left font-medium px-3 py-2">科目名</th>
              <th className="text-right font-medium px-3 py-2">金額</th>
              <th className="text-left font-medium px-3 py-2">取引先</th>
              <th className="text-left font-medium px-3 py-2">摘要</th>
              {canEdit && <th className="px-3 py-2" />}
            </tr>
          </thead>
          <tbody>
            {entries.map((e) => (
              <tr key={e.id} className="border-t border-gray-100">
                <td className="px-4 py-2 whitespace-nowrap">{e.date}</td>
                <td className="px-3 py-2 whitespace-nowrap">{e.category_label}</td>
                <td className="px-3 py-2">{e.subject}</td>
                <td className="px-3 py-2 text-right tabular-nums whitespace-nowrap">{formatYen(e.amount)}</td>
                <td className="px-3 py-2">{e.counterparty}</td>
                <td className="px-3 py-2 text-gray-500">{e.description}</td>
                {canEdit && (
                  <td className="px-3 py-2 whitespace-nowrap text-right">
                    <button onClick={() => startEdit(e)} aria-label="編集"
                            data-help="この取引の内容を上の入力欄に読み込んで、編集できるようにします。"
                            className="p-1.5 text-gray-400 hover:text-blue-600"><Pencil size={14} /></button>
                    <button onClick={() => { if (confirm('この取引を削除しますか？')) deleteMut.mutate(e.id) }} aria-label="削除"
                            data-help="この取引を削除します（確認あり）。データは非表示になり、PLの集計から外れます。"
                            className="p-1.5 text-gray-400 hover:text-red-600"><Trash2 size={14} /></button>
                  </td>
                )}
              </tr>
            ))}
            {!isLoading && entries.length === 0 && (
              <tr><td colSpan={7} className="px-4 py-8 text-center text-gray-400">{fiscalYear}年度の取引はまだ登録されていません</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
