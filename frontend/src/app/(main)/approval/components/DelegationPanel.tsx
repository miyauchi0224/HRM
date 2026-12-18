'use client'
/**
 * 代理承認の設定パネル（電子稟議ページ用）
 *
 * - 自分が任せた委任 / 自分が任された委任の一覧
 * - 委任の追加（代理人・期間・理由）と解除
 * - 人事（hr / admin）は「全社員の設定」を表示でき、他の社員の代理も設定できる
 *
 * 用語: 委任元 = 本来の承認者、代理人 = 代わりに承認する人
 */
import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { useAuthStore } from '@/lib/store'
import { UserCheck, Plus, Trash2, ChevronDown, ChevronUp } from 'lucide-react'

export interface Delegation {
  id: string
  delegator: string
  delegator_name: string
  delegate: string
  delegate_name: string
  start_date: string
  end_date: string
  reason: string
  period_status: 'scheduled' | 'active' | 'expired'
  direction: 'given' | 'received' | 'other'
  can_manage: boolean
  created_by_name: string | null
}

interface Candidate {
  id: string
  full_name: string
  department: string
  position: string
}

const PERIOD_STATUS: Record<string, { label: string; color: string }> = {
  scheduled: { label: '開始前', color: 'bg-blue-100 text-blue-700' },
  active:    { label: '有効',   color: 'bg-green-100 text-green-700' },
  expired:   { label: '終了',   color: 'bg-gray-100 text-gray-500' },
}

/** 今日の日付を YYYY-MM-DD で返す（日付入力欄の初期値用） */
function todayStr(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** DRF のエラー応答（{項目名: [メッセージ]} など）を 1 行の文字列にする */
function errorMessage(err: any): string {
  const data = err?.response?.data
  if (!data) return '処理に失敗しました'
  if (typeof data === 'string') return data
  if (data.error) return data.error
  if (data.detail) return data.detail
  return Object.values(data).flat().join(' / ') || '処理に失敗しました'
}

export default function DelegationPanel() {
  const user = useAuthStore((s) => s.user)
  const isHR = user?.role === 'hr' || user?.role === 'admin'
  const qc = useQueryClient()

  const [open, setOpen] = useState(false)          // パネルの開閉
  const [showAll, setShowAll] = useState(false)    // 人事用: 全社員の設定を表示
  const [showForm, setShowForm] = useState(false)
  const [error, setError] = useState('')
  const [form, setForm] = useState({
    delegator: '',  // 空 = 自分（人事だけが他の社員を選べる）
    delegate: '',
    start_date: todayStr(),
    end_date: todayStr(),
    reason: '',
  })

  // 委任の一覧（自分が任せた分 + 任された分。人事は scope=all で全件）
  const { data: delegations = [], isLoading } = useQuery<Delegation[]>({
    queryKey: ['approval-delegations', showAll],
    queryFn: () =>
      api.get('/api/v1/approval/delegations/', { params: showAll ? { scope: 'all' } : {} })
        .then((r) => r.data.results ?? r.data),
  })

  // 代理人の候補（フォームを開いたときだけ取得する）
  const { data: candidates = [] } = useQuery<Candidate[]>({
    queryKey: ['approval-delegation-candidates'],
    queryFn: () => api.get('/api/v1/approval/delegations/candidates/').then((r) => r.data),
    enabled: showForm,
  })

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['approval-delegations'] })
    // 委任が変わると「自分の承認待ち」に出る案件も変わるので一緒に更新する
    qc.invalidateQueries({ queryKey: ['approval-pending-for-me'] })
  }

  const createMut = useMutation({
    mutationFn: () => api.post('/api/v1/approval/delegations/', {
      delegate: form.delegate,
      start_date: form.start_date,
      end_date: form.end_date,
      reason: form.reason,
      ...(form.delegator ? { delegator: form.delegator } : {}),
    }),
    onSuccess: () => {
      refresh()
      setShowForm(false)
      setError('')
      setForm({ delegator: '', delegate: '', start_date: todayStr(), end_date: todayStr(), reason: '' })
    },
    onError: (err) => setError(errorMessage(err)),
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/approval/delegations/${id}/`),
    onSuccess: refresh,
    onError: (err) => alert(errorMessage(err)),
  })

  // 終了した委任は一覧の邪魔になるので、有効・開始前だけを数える
  const activeCount = delegations.filter((d) => d.period_status !== 'expired').length
  const canSubmit = !!form.delegate && !!form.start_date && !!form.end_date && form.start_date <= form.end_date

  return (
    <div className="bg-white rounded-xl shadow-sm border mb-6">
      <button
        onClick={() => setOpen(!open)}
        data-help="不在のあいだ、別の社員に承認を任せる「代理承認」の設定を開きます。"
        className="w-full flex items-center justify-between px-4 py-3 text-left"
      >
        <span className="flex items-center gap-2 font-semibold text-gray-800">
          <UserCheck size={18} className="text-indigo-600" />
          代理承認の設定
          {activeCount > 0 && (
            <span className="text-xs font-medium bg-indigo-100 text-indigo-700 px-2 py-0.5 rounded-full">
              {activeCount}件
            </span>
          )}
        </span>
        {open ? <ChevronUp size={18} className="text-gray-400" /> : <ChevronDown size={18} className="text-gray-400" />}
      </button>

      {open && (
        <div className="border-t px-4 py-4">
          <div className="flex items-center justify-between mb-3 gap-3 flex-wrap">
            <p className="text-xs text-gray-500">
              出張や休暇で承認できない期間、指定した社員が代わりに承認できます。期間を過ぎると自動で無効になります。
            </p>
            <div className="flex items-center gap-3 shrink-0">
              {isHR && (
                <label className="flex items-center gap-1 text-xs text-gray-600" data-help="人事向け: 自分以外の社員の代理設定も一覧に表示します。">
                  <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
                  全社員の設定を表示
                </label>
              )}
              <button
                onClick={() => { setShowForm(!showForm); setError('') }}
                data-help="代理人と期間を指定して、代理承認を新しく設定します。"
                className="flex items-center gap-1 text-xs bg-indigo-600 text-white px-3 py-1.5 rounded-lg hover:bg-indigo-700"
              >
                <Plus size={14} /> 代理を設定
              </button>
            </div>
          </div>

          {/* 追加フォーム */}
          {showForm && (
            <div className="bg-indigo-50 rounded-lg p-3 mb-4 space-y-3">
              <div className="grid grid-cols-2 gap-3">
                {isHR && (
                  <div>
                    <label className="block text-xs font-medium text-gray-700 mb-1">委任元（承認者）</label>
                    <select
                      className="w-full border rounded-lg px-2 py-1.5 text-sm bg-white"
                      value={form.delegator}
                      onChange={(e) => setForm({ ...form, delegator: e.target.value })}
                    >
                      <option value="">自分</option>
                      {candidates.map((c) => (
                        <option key={c.id} value={c.id}>{c.full_name}（{c.department}）</option>
                      ))}
                    </select>
                  </div>
                )}
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">代理人 *</label>
                  <select
                    className="w-full border rounded-lg px-2 py-1.5 text-sm bg-white"
                    value={form.delegate}
                    onChange={(e) => setForm({ ...form, delegate: e.target.value })}
                  >
                    <option value="">選択してください</option>
                    {candidates
                      .filter((c) => c.id !== form.delegator)
                      .map((c) => (
                        <option key={c.id} value={c.id}>{c.full_name}（{c.department}）</option>
                      ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">開始日 *</label>
                  <input
                    type="date"
                    className="w-full border rounded-lg px-2 py-1.5 text-sm"
                    value={form.start_date}
                    onChange={(e) => setForm({ ...form, start_date: e.target.value })}
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-gray-700 mb-1">終了日 *</label>
                  <input
                    type="date"
                    className="w-full border rounded-lg px-2 py-1.5 text-sm"
                    value={form.end_date}
                    min={form.start_date}
                    onChange={(e) => setForm({ ...form, end_date: e.target.value })}
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-gray-700 mb-1">理由</label>
                <input
                  className="w-full border rounded-lg px-2 py-1.5 text-sm"
                  value={form.reason}
                  maxLength={200}
                  onChange={(e) => setForm({ ...form, reason: e.target.value })}
                  placeholder="例：海外出張のため"
                />
              </div>
              {form.start_date > form.end_date && (
                <p className="text-xs text-red-500">終了日は開始日以降の日付にしてください</p>
              )}
              {error && <p className="text-xs text-red-500">{error}</p>}
              <div className="flex justify-end gap-2">
                <button
                  onClick={() => setShowForm(false)}
                  className="text-xs border border-gray-300 text-gray-600 px-3 py-1.5 rounded-lg bg-white"
                >キャンセル</button>
                <button
                  onClick={() => createMut.mutate()}
                  disabled={!canSubmit || createMut.isPending}
                  data-help="この内容で代理承認を設定します。代理人には通知が届きます。"
                  className="text-xs bg-indigo-600 text-white px-3 py-1.5 rounded-lg hover:bg-indigo-700 disabled:opacity-50"
                >{createMut.isPending ? '登録中...' : '設定する'}</button>
              </div>
            </div>
          )}

          {/* 一覧 */}
          {isLoading ? (
            <p className="text-sm text-gray-400 py-4 text-center">読み込み中...</p>
          ) : delegations.length === 0 ? (
            <p className="text-sm text-gray-400 py-4 text-center">代理承認の設定はありません</p>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-gray-500 border-b">
                  <th className="py-2 pr-2 font-medium">委任元（承認者）</th>
                  <th className="py-2 pr-2 font-medium">代理人</th>
                  <th className="py-2 pr-2 font-medium">期間</th>
                  <th className="py-2 pr-2 font-medium">理由</th>
                  <th className="py-2 pr-2 font-medium">状態</th>
                  <th className="py-2 font-medium" />
                </tr>
              </thead>
              <tbody className="divide-y">
                {delegations.map((d) => {
                  const st = PERIOD_STATUS[d.period_status] ?? PERIOD_STATUS.expired
                  return (
                    <tr key={d.id} className={d.period_status === 'expired' ? 'text-gray-400' : 'text-gray-700'}>
                      <td className="py-2 pr-2">
                        {d.delegator_name}
                        {d.direction === 'given' && <span className="ml-1 text-xs text-indigo-500">（自分）</span>}
                      </td>
                      <td className="py-2 pr-2">
                        {d.delegate_name}
                        {d.direction === 'received' && <span className="ml-1 text-xs text-indigo-500">（自分）</span>}
                      </td>
                      <td className="py-2 pr-2 whitespace-nowrap">{d.start_date} 〜 {d.end_date}</td>
                      <td className="py-2 pr-2">{d.reason || '—'}</td>
                      <td className="py-2 pr-2">
                        <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${st.color}`}>{st.label}</span>
                      </td>
                      <td className="py-2 text-right">
                        {d.can_manage && (
                          <button
                            onClick={() => confirm('この代理承認を解除しますか？') && deleteMut.mutate(d.id)}
                            aria-label="解除"
                            data-help="この代理承認を解除します。解除後は代理人は承認できなくなります。"
                            className="text-gray-300 hover:text-red-500"
                          >
                            <Trash2 size={14} />
                          </button>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}
