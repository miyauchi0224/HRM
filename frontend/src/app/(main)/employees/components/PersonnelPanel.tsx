'use client'
/**
 * 人事異動・退職手続きのパネル（社員詳細の中に表示する）
 *
 * - PersonnelChangeSection : 異動履歴の一覧（本人・上司・人事が閲覧）と、人事異動の登録（人事のみ）
 * - RetirementSection      : 退職手続き（人事のみ）。チェックリストの進み具合・退職処理・取り消し
 *
 * employees/page.tsx が大きいので、別ファイルに分けている。
 */
import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { useAuthStore } from '@/lib/store'
import {
  ArrowRight, Plus, History, LogOut, CheckCircle2, AlertTriangle, Trash2, RefreshCw, Undo2,
} from 'lucide-react'

/** このパネルが必要とする社員情報（page.tsx の Employee の一部） */
export interface PersonnelTarget {
  id: string
  full_name: string
  department: string
  position: string
  grade: number
  employment_type?: string
  retire_date: string | null
}

interface PersonnelChange {
  id: string
  change_type: string
  change_type_label: string
  effective_date: string
  before_department: string
  before_position: string
  before_grade: number | null
  before_employment_type: string
  after_department: string
  after_position: string
  after_grade: number | null
  after_employment_type: string
  status: 'scheduled' | 'applied' | 'cancelled'
  status_label: string
  note: string
  created_by_name: string | null
}

interface ChecklistItem {
  id: string
  title: string
  is_default: boolean
  is_done: boolean
  done_at: string | null
  done_by_name: string | null
}

/** 他の機能のデータから自動で洗い出した確認項目（貸与資産・承認待ちなど） */
interface AutoCheck {
  key: string
  label: string
  hint: string
  count: number
  ok: boolean
  items: string[]
}

interface RetirementProcedure {
  id: string
  retire_date: string
  reason: string
  status: 'in_progress' | 'retired' | 'cancelled'
  status_label: string
  account_active: boolean
  can_finalize: boolean
  items: ChecklistItem[]
  auto_checks: AutoCheck[]
  progress: { done: number; total: number; auto_pending: number }
}

const EMPLOYMENT_LABEL: Record<string, string> = {
  full_time: '正社員', part_time: 'パート', contract: '契約社員', dispatch: '派遣社員',
}
// 退職は「退職手続き」から登録するので、ここの選択肢には入れない
const CHANGE_TYPE_OPTIONS = [
  { value: 'transfer',          label: '異動' },
  { value: 'promotion',         label: '昇格' },
  { value: 'demotion',          label: '降格' },
  { value: 'position_change',   label: '役職変更' },
  { value: 'employment_change', label: '雇用形態変更' },
  { value: 'other',             label: 'その他' },
]
const CHANGE_STATUS_COLOR: Record<string, string> = {
  scheduled: 'bg-blue-100 text-blue-700',
  applied:   'bg-green-100 text-green-700',
  cancelled: 'bg-gray-100 text-gray-500',
}

const SECTION_TITLE = 'text-xs font-semibold text-gray-400 uppercase tracking-wide flex items-center gap-1.5'
const INPUT = 'w-full px-2 py-1.5 border border-gray-300 rounded text-sm'

function todayStr(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** DRF のエラー応答を 1 行の文字列にする */
function errorMessage(err: any): string {
  const data = err?.response?.data
  if (!data) return '処理に失敗しました'
  if (typeof data === 'string') return data
  if (data.error) return data.error
  if (data.detail) return data.detail
  return Object.values(data).flat().join(' / ') || '処理に失敗しました'
}

/** 異動 1 件の「変更前 → 変更後」を、変わった項目だけ取り出す */
function changedFields(c: PersonnelChange): { label: string; before: string; after: string }[] {
  const rows: { label: string; before: string; after: string }[] = []
  if (c.after_department) rows.push({ label: '部署', before: c.before_department || '—', after: c.after_department })
  if (c.after_position)   rows.push({ label: '役職', before: c.before_position || '—', after: c.after_position })
  if (c.after_grade != null) rows.push({ label: '等級', before: c.before_grade != null ? `${c.before_grade}級` : '—', after: `${c.after_grade}級` })
  if (c.after_employment_type) rows.push({
    label: '雇用形態',
    before: EMPLOYMENT_LABEL[c.before_employment_type] ?? '—',
    after: EMPLOYMENT_LABEL[c.after_employment_type] ?? c.after_employment_type,
  })
  return rows
}

export default function PersonnelPanel({ emp }: { emp: PersonnelTarget }) {
  const user = useAuthStore((s) => s.user)
  const isHR = user?.role === 'hr' || user?.role === 'admin'
  return (
    <>
      <PersonnelChangeSection emp={emp} isHR={isHR} />
      {isHR && <RetirementSection emp={emp} />}
    </>
  )
}

// ===== 人事異動（履歴 + 登録） =====
function PersonnelChangeSection({ emp, isHR }: { emp: PersonnelTarget; isHR: boolean }) {
  const qc = useQueryClient()
  const [showForm, setShowForm] = useState(false)
  const [error, setError] = useState('')
  const emptyForm = {
    change_type: 'transfer', effective_date: todayStr(),
    after_department: '', after_position: '', after_grade: '', after_employment_type: '', note: '',
  }
  const [form, setForm] = useState(emptyForm)

  const { data: changes = [], isLoading } = useQuery<PersonnelChange[]>({
    queryKey: ['personnel-changes', emp.id],
    queryFn: () =>
      api.get('/api/v1/employees/personnel-changes/', { params: { employee: emp.id } })
        .then((r) => r.data.results ?? r.data),
  })

  // 異動が反映されると社員情報（部署・役職など）も変わるので、関連する表示をまとめて更新する
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['personnel-changes', emp.id] })
    qc.invalidateQueries({ queryKey: ['employee', emp.id] })
    qc.invalidateQueries({ queryKey: ['employees'] })
  }

  const createMut = useMutation({
    mutationFn: () => api.post('/api/v1/employees/personnel-changes/', {
      employee: emp.id,
      change_type: form.change_type,
      effective_date: form.effective_date,
      note: form.note,
      // 空欄の項目は「変更なし」なので送らない
      ...(form.after_department ? { after_department: form.after_department } : {}),
      ...(form.after_position ? { after_position: form.after_position } : {}),
      ...(form.after_grade ? { after_grade: Number(form.after_grade) } : {}),
      ...(form.after_employment_type ? { after_employment_type: form.after_employment_type } : {}),
    }),
    onSuccess: () => { refresh(); setShowForm(false); setError(''); setForm(emptyForm) },
    onError: (err) => setError(errorMessage(err)),
  })

  const cancelMut = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/employees/personnel-changes/${id}/`),
    onSuccess: refresh,
    onError: (err) => alert(errorMessage(err)),
  })

  // 発令日が来た予定を今すぐ反映する（毎日の定期実行と同じ処理を手動で動かす）
  const applyDueMut = useMutation({
    mutationFn: () => api.post('/api/v1/employees/personnel-changes/apply-due/'),
    onSuccess: (res) => { refresh(); alert(`発令日が来た人事異動を ${res.data.applied} 件反映しました`) },
    onError: (err) => alert(errorMessage(err)),
  })

  const isFuture = form.effective_date > todayStr()
  const hasChange = !!(form.after_department || form.after_position || form.after_grade || form.after_employment_type)

  return (
    <section>
      <div className="flex items-center justify-between mb-3">
        <h3 className={SECTION_TITLE}><History size={12} /> 人事異動の履歴</h3>
        {isHR && (
          <div className="flex items-center gap-2">
            <button
              onClick={() => applyDueMut.mutate()}
              disabled={applyDueMut.isPending}
              data-help="発令日が来ている「予定」の人事異動を、全社員分まとめて今すぐ社員情報に反映します（通常は毎日自動で実行されます）。"
              className="flex items-center gap-1 text-xs text-gray-500 border border-gray-300 px-2 py-1 rounded-lg hover:bg-gray-50 disabled:opacity-50"
            >
              <RefreshCw size={12} /> 予定を反映
            </button>
            {!emp.retire_date && (
              <button
                onClick={() => { setShowForm(!showForm); setError('') }}
                data-help="この社員の人事異動（異動・昇格・役職変更など）を登録します。"
                className="flex items-center gap-1 text-xs bg-blue-600 text-white px-2.5 py-1 rounded-lg hover:bg-blue-700"
              >
                <Plus size={12} /> 人事異動を登録
              </button>
            )}
          </div>
        )}
      </div>

      {/* 登録フォーム（人事のみ） */}
      {isHR && showForm && (
        <div className="bg-blue-50 rounded-lg p-4 mb-4 space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-gray-600 mb-1">種別 *</label>
              <select className={INPUT} value={form.change_type}
                onChange={(e) => setForm({ ...form, change_type: e.target.value })}>
                {CHANGE_TYPE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs text-gray-600 mb-1">発令日 *</label>
              <input type="date" className={INPUT} value={form.effective_date}
                onChange={(e) => setForm({ ...form, effective_date: e.target.value })} />
            </div>
          </div>
          <p className="text-xs text-gray-500">変更する項目だけ入力してください（空欄の項目は変更されません）。</p>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-gray-600 mb-1">部署（現在: {emp.department || '—'}）</label>
              <input className={INPUT} value={form.after_department} placeholder="変更後の部署"
                onChange={(e) => setForm({ ...form, after_department: e.target.value })} />
            </div>
            <div>
              <label className="block text-xs text-gray-600 mb-1">役職（現在: {emp.position || '—'}）</label>
              <input className={INPUT} value={form.after_position} placeholder="変更後の役職"
                onChange={(e) => setForm({ ...form, after_position: e.target.value })} />
            </div>
            <div>
              <label className="block text-xs text-gray-600 mb-1">等級（現在: {emp.grade}級）</label>
              <input type="number" min={1} className={INPUT} value={form.after_grade} placeholder="変更後の等級"
                onChange={(e) => setForm({ ...form, after_grade: e.target.value })} />
            </div>
            <div>
              <label className="block text-xs text-gray-600 mb-1">
                雇用形態（現在: {EMPLOYMENT_LABEL[emp.employment_type ?? ''] ?? '—'}）
              </label>
              <select className={INPUT} value={form.after_employment_type}
                onChange={(e) => setForm({ ...form, after_employment_type: e.target.value })}>
                <option value="">変更なし</option>
                {Object.entries(EMPLOYMENT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </div>
          </div>
          <div>
            <label className="block text-xs text-gray-600 mb-1">備考</label>
            <input className={INPUT} value={form.note} placeholder="例：2027年4月期 定期異動"
              onChange={(e) => setForm({ ...form, note: e.target.value })} />
          </div>
          <p className="text-xs text-gray-600">
            {isFuture
              ? '発令日が未来なので「予定」として保存され、発令日に自動で社員情報へ反映されます。'
              : '発令日が今日以前なので、登録と同時に社員情報へ反映されます。'}
          </p>
          {error && <p className="text-xs text-red-500">{error}</p>}
          <div className="flex gap-2">
            <button
              onClick={() => createMut.mutate()}
              disabled={!hasChange || !form.effective_date || createMut.isPending}
              data-help="入力した内容で人事異動を登録します。変更前の値は現在の社員情報から自動で記録されます。"
              className="px-3 py-1.5 bg-blue-600 text-white text-xs rounded-lg font-medium disabled:opacity-50"
            >{createMut.isPending ? '登録中...' : '登録'}</button>
            <button onClick={() => setShowForm(false)}
              className="px-3 py-1.5 bg-white border border-gray-300 text-gray-600 text-xs rounded-lg">キャンセル</button>
          </div>
        </div>
      )}

      {/* 履歴一覧 */}
      {isLoading ? (
        <p className="text-sm text-gray-400">読み込み中...</p>
      ) : changes.length === 0 ? (
        <p className="text-sm text-gray-400">人事異動の履歴はありません</p>
      ) : (
        <ul className="border border-gray-100 rounded-lg divide-y divide-gray-100">
          {changes.map((c) => (
            <li key={c.id} className="px-4 py-3">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-sm font-mono text-gray-700">{c.effective_date}</span>
                <span className="text-sm font-medium text-gray-800">{c.change_type_label}</span>
                <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${CHANGE_STATUS_COLOR[c.status] ?? ''}`}>
                  {c.status_label}
                </span>
                {c.created_by_name && <span className="text-xs text-gray-400">登録: {c.created_by_name}</span>}
                {isHR && c.status === 'scheduled' && c.change_type !== 'retirement' && (
                  <button
                    onClick={() => confirm('この予定を取り消しますか？') && cancelMut.mutate(c.id)}
                    data-help="まだ反映されていない予定の人事異動を取り消します。"
                    className="ml-auto text-xs text-gray-400 hover:text-red-500"
                  >予定を取消</button>
                )}
              </div>
              <div className={`mt-1 flex flex-wrap gap-x-6 gap-y-1 text-sm ${c.status === 'cancelled' ? 'text-gray-400 line-through' : 'text-gray-600'}`}>
                {changedFields(c).map((f) => (
                  <span key={f.label} className="flex items-center gap-1">
                    <span className="text-xs text-gray-400">{f.label}</span>
                    {f.before} <ArrowRight size={12} className="text-gray-400" /> <span className="font-medium">{f.after}</span>
                  </span>
                ))}
              </div>
              {c.note && <p className="mt-1 text-xs text-gray-500">{c.note}</p>}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

// ===== 退職手続き（人事のみ） =====
function RetirementSection({ emp }: { emp: PersonnelTarget }) {
  const qc = useQueryClient()
  const [showStart, setShowStart] = useState(false)
  const [startForm, setStartForm] = useState({ retire_date: '', reason: '' })
  const [newItem, setNewItem] = useState('')
  const [error, setError] = useState('')

  const { data: procedures = [], isLoading } = useQuery<RetirementProcedure[]>({
    queryKey: ['retirements', emp.id],
    queryFn: () =>
      api.get('/api/v1/employees/retirements/', { params: { employee: emp.id } })
        .then((r) => r.data.results ?? r.data),
  })
  // 取りやめた（cancelled）手続きは除いて、進行中または処理済みの手続きを 1 件表示する
  const proc = procedures.find((p) => p.status !== 'cancelled')

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['retirements', emp.id] })
    qc.invalidateQueries({ queryKey: ['personnel-changes', emp.id] })
    qc.invalidateQueries({ queryKey: ['employee', emp.id] })
    qc.invalidateQueries({ queryKey: ['employees'] })
  }
  const onError = (err: unknown) => alert(errorMessage(err))

  const startMut = useMutation({
    mutationFn: () => api.post('/api/v1/employees/retirements/', { employee: emp.id, ...startForm }),
    onSuccess: () => { refresh(); setShowStart(false); setError('') },
    onError: (err) => setError(errorMessage(err)),
  })
  const toggleMut = useMutation({
    mutationFn: (item: ChecklistItem) =>
      api.patch(`/api/v1/employees/retirements/${proc!.id}/items/${item.id}/`, { is_done: !item.is_done }),
    onSuccess: refresh, onError,
  })
  const addItemMut = useMutation({
    mutationFn: () => api.post(`/api/v1/employees/retirements/${proc!.id}/items/`, { title: newItem }),
    onSuccess: () => { refresh(); setNewItem('') }, onError,
  })
  const deleteItemMut = useMutation({
    mutationFn: (itemId: string) => api.delete(`/api/v1/employees/retirements/${proc!.id}/items/${itemId}/`),
    onSuccess: refresh, onError,
  })
  // finalize = 退職処理（退職日の設定 + アカウント無効化）/ revert = その取り消し / cancel = 手続き自体の取りやめ
  const finalizeMut = useMutation({
    mutationFn: () => api.post(`/api/v1/employees/retirements/${proc!.id}/finalize/`),
    onSuccess: refresh, onError,
  })
  const revertMut = useMutation({
    mutationFn: () => api.post(`/api/v1/employees/retirements/${proc!.id}/revert/`),
    onSuccess: refresh, onError,
  })
  const cancelMut = useMutation({
    mutationFn: () => api.delete(`/api/v1/employees/retirements/${proc!.id}/`),
    onSuccess: refresh, onError,
  })

  if (isLoading) return null

  // ── まだ手続きが無い場合: 開始ボタンだけ出す ──
  if (!proc) {
    // 既に退職済み（手続きを使わずに退職日が入っている）の社員には出さない
    if (emp.retire_date) return null
    return (
      <section>
        <div className="flex items-center justify-between mb-3">
          <h3 className={SECTION_TITLE}><LogOut size={12} /> 退職手続き</h3>
          {!showStart && (
            <button
              onClick={() => setShowStart(true)}
              data-help="退職日を指定して退職手続きを開始します。返却物や各種手続きのチェックリストが作られます。"
              className="text-xs border border-gray-300 text-gray-600 px-2.5 py-1 rounded-lg hover:bg-gray-50"
            >退職手続きを開始</button>
          )}
        </div>
        {showStart && (
          <div className="bg-gray-50 rounded-lg p-4 space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs text-gray-600 mb-1">退職日 *</label>
                <input type="date" className={INPUT} value={startForm.retire_date}
                  onChange={(e) => setStartForm({ ...startForm, retire_date: e.target.value })} />
              </div>
              <div>
                <label className="block text-xs text-gray-600 mb-1">理由・メモ</label>
                <input className={INPUT} value={startForm.reason} placeholder="例：自己都合"
                  onChange={(e) => setStartForm({ ...startForm, reason: e.target.value })} />
              </div>
            </div>
            <p className="text-xs text-gray-500">
              開始してもすぐには退職扱いになりません。退職日の翌日以降に「退職処理」を実行すると、ログインアカウントが無効になります。
            </p>
            {error && <p className="text-xs text-red-500">{error}</p>}
            <div className="flex gap-2">
              <button
                onClick={() => startMut.mutate()}
                disabled={!startForm.retire_date || startMut.isPending}
                className="px-3 py-1.5 bg-blue-600 text-white text-xs rounded-lg font-medium disabled:opacity-50"
              >{startMut.isPending ? '開始中...' : '開始する'}</button>
              <button onClick={() => setShowStart(false)}
                className="px-3 py-1.5 bg-white border border-gray-300 text-gray-600 text-xs rounded-lg">キャンセル</button>
            </div>
          </div>
        )}
      </section>
    )
  }

  // ── 手続きがある場合: 進み具合・チェックリスト・退職処理 ──
  const { done, total, auto_pending } = proc.progress
  const percent = total > 0 ? Math.round((done / total) * 100) : 0
  const isRetired = proc.status === 'retired'

  return (
    <section>
      <div className="flex items-center justify-between mb-3">
        <h3 className={SECTION_TITLE}><LogOut size={12} /> 退職手続き</h3>
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${
          isRetired ? 'bg-gray-200 text-gray-600' : 'bg-orange-100 text-orange-700'
        }`}>{proc.status_label}</span>
      </div>

      <div className="border border-gray-100 rounded-lg p-4 space-y-4">
        {/* 概要と進み具合 */}
        <div>
          <p className="text-sm text-gray-700">
            退職日: <span className="font-medium">{proc.retire_date}</span>
            {proc.reason && <span className="ml-3 text-gray-500">{proc.reason}</span>}
          </p>
          <div className="mt-2 flex items-center gap-3">
            {/* 進み具合のバー（手動チェック項目のうち完了した割合） */}
            <div className="flex-1 h-2 bg-gray-100 rounded-full overflow-hidden">
              <div className="h-full bg-blue-500 rounded-full transition-all" style={{ width: `${percent}%` }} />
            </div>
            <span className="text-xs text-gray-600 whitespace-nowrap">手続き {done} / {total} 完了</span>
          </div>
          {auto_pending > 0 && (
            <p className="mt-1 text-xs text-orange-600">ほかに、片付けが必要な項目が {auto_pending} 種類あります（下の「自動チェック」）。</p>
          )}
        </div>

        {/* 自動チェック（他の機能のデータから洗い出し。ここでは見るだけ） */}
        <div>
          <p className="text-xs font-medium text-gray-500 mb-2">自動チェック（現在の状況を自動で集計）</p>
          <ul className="space-y-1.5">
            {proc.auto_checks.map((c) => (
              <li key={c.key} className="text-sm">
                <div className="flex items-center gap-2">
                  {c.ok
                    ? <CheckCircle2 size={15} className="text-green-500 shrink-0" />
                    : <AlertTriangle size={15} className="text-orange-500 shrink-0" />}
                  <span className={c.ok ? 'text-gray-500' : 'text-gray-800 font-medium'}>{c.label}</span>
                  <span className="text-xs text-gray-400">{c.ok ? 'なし' : `${c.count}件`}</span>
                </div>
                {!c.ok && (
                  <div className="ml-6 mt-0.5">
                    <ul className="text-xs text-gray-600 list-disc list-inside">
                      {c.items.map((label, i) => <li key={i}>{label}</li>)}
                    </ul>
                    <p className="text-xs text-orange-600 mt-0.5">{c.hint}</p>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>

        {/* 手動チェック項目 */}
        <div>
          <p className="text-xs font-medium text-gray-500 mb-2">手続きチェックリスト</p>
          <ul className="space-y-1">
            {proc.items.map((item) => (
              <li key={item.id} className="flex items-center gap-2 text-sm group">
                <input
                  type="checkbox"
                  checked={item.is_done}
                  onChange={() => toggleMut.mutate(item)}
                  id={`ret-item-${item.id}`}
                />
                <label htmlFor={`ret-item-${item.id}`}
                  className={`cursor-pointer ${item.is_done ? 'text-gray-400 line-through' : 'text-gray-700'}`}>
                  {item.title}
                </label>
                {item.is_done && item.done_by_name && (
                  <span className="text-xs text-gray-400">（{item.done_by_name}）</span>
                )}
                <button
                  onClick={() => confirm(`「${item.title}」を削除しますか？`) && deleteItemMut.mutate(item.id)}
                  aria-label="項目を削除"
                  data-help="このチェック項目を一覧から削除します。"
                  className="ml-auto text-gray-300 hover:text-red-500 opacity-0 group-hover:opacity-100 focus:opacity-100"
                >
                  <Trash2 size={13} />
                </button>
              </li>
            ))}
          </ul>
          <div className="flex gap-2 mt-2">
            <input className={INPUT} value={newItem} placeholder="項目を追加（例：送別会の案内）" maxLength={200}
              onChange={(e) => setNewItem(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter' && newItem.trim()) addItemMut.mutate() }} />
            <button
              onClick={() => addItemMut.mutate()}
              disabled={!newItem.trim() || addItemMut.isPending}
              data-help="入力した項目をチェックリストに追加します。"
              className="shrink-0 px-3 py-1.5 bg-white border border-gray-300 text-gray-600 text-xs rounded-lg disabled:opacity-50"
            >追加</button>
          </div>
        </div>

        {/* 退職処理（アカウント無効化）と取り消し */}
        <div className="border-t border-gray-100 pt-3 flex items-center gap-3 flex-wrap">
          {isRetired ? (
            <>
              <p className="text-xs text-gray-600 flex-1">
                退職処理済みです。ログインアカウントは{proc.account_active ? '有効のまま' : '無効'}です。
              </p>
              <button
                onClick={() => confirm('退職処理を取り消して、退職日を空に戻しアカウントを再び有効にしますか？') && revertMut.mutate()}
                disabled={revertMut.isPending}
                data-help="誤って退職処理をした場合に元へ戻します。退職日が空に戻り、ログインアカウントが再び有効になります。"
                className="flex items-center gap-1 text-xs border border-gray-300 text-gray-600 px-3 py-1.5 rounded-lg hover:bg-gray-50 disabled:opacity-50"
              >
                <Undo2 size={12} /> 退職処理を取り消す
              </button>
            </>
          ) : (
            <>
              <p className="text-xs text-gray-500 flex-1">
                {proc.can_finalize
                  ? '退職日を過ぎています。退職処理を実行すると、退職日が社員情報に入り、ログインできなくなります。'
                  : '退職日の翌日以降に退職処理を実行できます（通常は毎日自動で実行されます）。'}
              </p>
              <button
                onClick={() => confirm('退職手続きを取りやめますか？（チェックリストは破棄されます）') && cancelMut.mutate()}
                disabled={cancelMut.isPending}
                data-help="退職の撤回などで、この退職手続き自体を取りやめます。"
                className="text-xs text-gray-400 hover:text-red-500 disabled:opacity-50"
              >手続きを取りやめる</button>
              <button
                onClick={() => confirm(`${emp.full_name}さんの退職処理を実行し、ログインアカウントを無効にしますか？`) && finalizeMut.mutate()}
                disabled={!proc.can_finalize || finalizeMut.isPending}
                data-help="退職日を社員情報に設定し、ログインアカウントを無効にします。あとから取り消すこともできます。"
                className="text-xs bg-red-500 text-white px-3 py-1.5 rounded-lg hover:bg-red-600 disabled:opacity-40"
              >{finalizeMut.isPending ? '処理中...' : '退職処理を実行'}</button>
            </>
          )}
        </div>
      </div>
    </section>
  )
}
