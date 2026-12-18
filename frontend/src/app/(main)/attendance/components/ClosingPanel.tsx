'use client'
/**
 * 勤怠の月締め（締め申請・承認）と、深夜・休日労働 / 勤務間インターバルの表示部品
 *
 *   - useClosing            … 表示中の月の締め状態を取得するフック（React Query）
 *   - ClosingStatusBar      … 締め状態の表示と「締め申請」「取り下げ」ボタン（本人用）
 *   - WorktimeSummary       … 当月の深夜・休日労働時間と、インターバル不足の日の一覧（本人用）
 *   - ClosingApprovalPanel  … 部下の締め申請を承認 / 差戻しする一覧（上司用）
 *
 * 月締め = その月の勤怠を「これで確定です」と申請し、上司に承認してもらう手続き。
 * 承認されると給与計算ができるようになる。申請中・承認済の月は勤怠を編集できない。
 */
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { AlertTriangle, CheckCircle2, Clock, Lock, Moon, RotateCcw, Send } from 'lucide-react'

// ── 型定義 ─────────────────────────────────────────────────────────────────

export type ClosingStatus = 'draft' | 'submitted' | 'approved' | 'rejected'

export interface Closing {
  id: string | null          // まだ一度も申請していない月は null
  year: number
  month: number
  year_month: string
  status: ClosingStatus
  status_label: string
  is_locked: boolean         // true のとき勤怠を編集できない
  employee_id: string
  employee_number: string
  employee_name: string
  department: string
  submitted_at: string | null
  approver_name: string | null
  approved_at: string | null
  comment: string
}

interface IntervalShortage {
  date: string
  prev_clock_out: string
  clock_in: string
  rest_minutes: number
  shortage_minutes: number
}

interface MonthlySummary {
  total_work_days: number
  total_work_minutes: number
  total_overtime_minutes: number
  night_minutes: number
  holiday_work_minutes: number
  interval_shortage_count: number
  interval_shortages: IntervalShortage[]
  interval_threshold_minutes: number
}

// ── 共通の小さな関数 ───────────────────────────────────────────────────────

/** サーバーのエラー応答から日本語メッセージを取り出す（error / detail のどちらの形でも対応） */
export function apiErrorMessage(e: any, fallback: string): string {
  const data = e?.response?.data
  return data?.error ?? data?.detail ?? fallback
}

/** 分 → "1時間30分" */
function formatMinutes(minutes: number): string {
  return `${Math.floor(minutes / 60)}時間${minutes % 60}分`
}

/** "2026-04-14" → "4/14" */
function shortDate(dateStr: string): string {
  const [, m, d] = dateStr.split('-').map(Number)
  return `${m}/${d}`
}

/** ISO 形式の日時 → "2026/4/30 18:05" */
function formatDateTime(iso: string | null): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('ja-JP', { dateStyle: 'short', timeStyle: 'short' })
}

// 状態ごとの見た目。色だけに頼らず、必ず文字（ラベル）とアイコンも出す
const STATUS_STYLE: Record<ClosingStatus, { badge: string; box: string }> = {
  draft:     { badge: 'bg-gray-100 text-gray-700',     box: 'border-gray-200 bg-white' },
  submitted: { badge: 'bg-blue-100 text-blue-700',     box: 'border-blue-200 bg-blue-50' },
  approved:  { badge: 'bg-green-100 text-green-700',   box: 'border-green-200 bg-green-50' },
  rejected:  { badge: 'bg-orange-100 text-orange-800', box: 'border-orange-300 bg-orange-50' },
}

// ─────────────────────────────────────────────────────────────────────────────
// 締め状態の取得
// ─────────────────────────────────────────────────────────────────────────────

/** 表示中の月の締め状態。queryKey に年月を入れているので、月を切り替えると自動で取り直す */
export function useClosing(yearMonth: string) {
  return useQuery<Closing>({
    queryKey: ['closing', yearMonth],
    queryFn: () => api.get(`/api/v1/attendance/closings/my/?year_month=${yearMonth}`).then((r) => r.data),
  })
}

// ─────────────────────────────────────────────────────────────────────────────
// 締め状態の表示 + 申請ボタン（本人用）
// ─────────────────────────────────────────────────────────────────────────────

export function ClosingStatusBar({ yearMonth }: { yearMonth: string }) {
  const qc = useQueryClient()
  const { data: closing } = useClosing(yearMonth)
  const [error, setError] = useState('')

  // 申請・取り下げが終わったら、締め状態を取り直す
  const refresh = () => {
    setError('')
    qc.invalidateQueries({ queryKey: ['closing'] })
    qc.invalidateQueries({ queryKey: ['closing-pending'] })
  }

  const submitMut = useMutation({
    mutationFn: () => api.post('/api/v1/attendance/closings/submit/', { year_month: yearMonth }),
    onSuccess: refresh,
    onError: (e) => setError(apiErrorMessage(e, '締め申請に失敗しました')),
  })
  const withdrawMut = useMutation({
    mutationFn: () => api.post('/api/v1/attendance/closings/withdraw/', { year_month: yearMonth }),
    onSuccess: refresh,
    onError: (e) => setError(apiErrorMessage(e, '取り下げに失敗しました')),
  })

  if (!closing) return null
  const style = STATUS_STYLE[closing.status]
  const label = `${yearMonth.replace('-', '年')}月`
  const canSubmit = closing.status === 'draft' || closing.status === 'rejected'

  const handleSubmit = () => {
    if (confirm(`${label}の勤怠を締め申請します。\n申請すると、差戻しされるまでこの月の勤怠は編集できません。よろしいですか？`)) {
      submitMut.mutate()
    }
  }

  return (
    <div className={`rounded-xl border p-4 mb-4 ${style.box}`}>
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm font-semibold text-gray-700">{label}の締め</span>
        <span className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium ${style.badge}`}>
          {closing.is_locked && <Lock size={11} />}
          {closing.status_label}
        </span>

        {/* 状態ごとの補足説明 */}
        <span className="text-xs text-gray-600">
          {closing.status === 'draft' && '勤怠の入力が終わったら締め申請をしてください。承認されると給与計算の対象になります。'}
          {closing.status === 'submitted' && `上司の承認待ちです（申請: ${formatDateTime(closing.submitted_at)}）。この月の勤怠は編集できません。`}
          {closing.status === 'approved' && `${closing.approver_name ?? '上司'}さんが承認しました（${formatDateTime(closing.approved_at)}）。この月の勤怠は編集できません。`}
          {closing.status === 'rejected' && '差戻されました。内容を修正して、もう一度申請してください。'}
        </span>

        <div className="ml-auto flex gap-2">
          {canSubmit && (
            <button
              onClick={handleSubmit}
              disabled={submitMut.isPending}
              data-help="この月の勤怠を確定して、上司に承認を依頼します。申請中は勤怠を編集できなくなります。"
              className="flex items-center gap-1.5 px-4 py-1.5 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white text-sm font-medium rounded-lg transition-colors"
            >
              <Send size={14} />
              {submitMut.isPending ? '申請中...' : closing.status === 'rejected' ? '再申請' : '締め申請'}
            </button>
          )}
          {closing.status === 'submitted' && (
            <button
              onClick={() => withdrawMut.mutate()}
              disabled={withdrawMut.isPending}
              data-help="締め申請を取り下げて、勤怠を編集できる状態に戻します（承認される前だけ可能）。"
              className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-300 bg-white hover:bg-gray-50 text-gray-700 text-sm rounded-lg transition-colors"
            >
              <RotateCcw size={14} />
              申請を取り下げる
            </button>
          )}
        </div>
      </div>

      {/* 差戻しのコメント（誰が・なぜ差戻したか） */}
      {closing.status === 'rejected' && closing.comment && (
        <div className="mt-3 flex items-start gap-2 text-sm text-orange-900 bg-white border border-orange-200 rounded-lg p-3">
          <AlertTriangle size={16} className="mt-0.5 flex-shrink-0" />
          <div>
            <p className="font-medium">
              差戻しコメント（{closing.approver_name ?? '承認者'}・{formatDateTime(closing.approved_at)}）
            </p>
            <p className="whitespace-pre-wrap mt-0.5">{closing.comment}</p>
          </div>
        </div>
      )}

      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 深夜・休日労働 / 勤務間インターバル（本人用）
// ─────────────────────────────────────────────────────────────────────────────

export function WorktimeSummary({ yearMonth }: { yearMonth: string }) {
  // queryKey の先頭を 'attendance' にしているので、勤怠を編集（invalidate）するとこの集計も更新される
  const { data } = useQuery<MonthlySummary>({
    queryKey: ['attendance', 'summary', yearMonth],
    queryFn: () => api.get(`/api/v1/attendance/summary/?year_month=${yearMonth}`).then((r) => r.data),
  })
  if (!data) return null

  const thresholdHours = data.interval_threshold_minutes / 60
  const hasShortage = data.interval_shortage_count > 0
  const items = [
    { label: '労働時間', value: formatMinutes(data.total_work_minutes), help: 'この月の実労働時間（休憩を除く）の合計です。' },
    { label: '残業', value: formatMinutes(data.total_overtime_minutes), help: '1 日 8 時間を超えた分の合計です。' },
    { label: '深夜労働', value: formatMinutes(data.night_minutes), help: '22:00〜翌5:00 の時間帯に働いた時間の合計です。' },
    { label: '休日労働', value: formatMinutes(data.holiday_work_minutes), help: '土曜・日曜・祝日に働いた時間の合計です。' },
  ]

  return (
    <div className="bg-white rounded-xl border border-gray-200 p-4 mb-4">
      <h2 className="text-sm font-semibold text-gray-700 flex items-center gap-2 mb-3">
        <Moon size={16} className="text-indigo-500" />
        {yearMonth.replace('-', '年')}月の集計
      </h2>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        {items.map((item) => (
          <div key={item.label} className="rounded-lg bg-gray-50 px-3 py-2" data-help={item.help}>
            <p className="text-xs text-gray-500">{item.label}</p>
            <p className="text-base font-semibold text-gray-800">{item.value}</p>
          </div>
        ))}
        <div
          className={`rounded-lg px-3 py-2 ${hasShortage ? 'bg-red-50 border border-red-200' : 'bg-gray-50'}`}
          data-help={`勤務間インターバル = 前日の終業から当日の始業までの休息時間。${thresholdHours} 時間に満たなかった日の数です。`}
        >
          <p className="text-xs text-gray-500">インターバル不足</p>
          <p className={`text-base font-semibold flex items-center gap-1 ${hasShortage ? 'text-red-700' : 'text-gray-800'}`}>
            {hasShortage && <AlertTriangle size={15} />}
            {data.interval_shortage_count}回
          </p>
        </div>
      </div>

      {/* インターバルが足りなかった日の一覧 */}
      {hasShortage && (
        <div className="mt-3">
          <p className="text-xs text-gray-600 mb-1">
            休息が {thresholdHours} 時間に満たなかった日（前日の終業 → 当日の始業）
          </p>
          <table className="text-xs">
            <thead>
              <tr className="text-gray-500 border-b">
                <th className="text-left py-1 pr-4 font-medium">日付</th>
                <th className="text-left py-1 pr-4 font-medium">前日の終業</th>
                <th className="text-left py-1 pr-4 font-medium">当日の始業</th>
                <th className="text-right py-1 pr-4 font-medium">休息時間</th>
                <th className="text-right py-1 font-medium">不足</th>
              </tr>
            </thead>
            <tbody>
              {data.interval_shortages.map((s) => (
                <tr key={s.date} className="border-b border-gray-50">
                  <td className="py-1 pr-4 text-gray-700">{shortDate(s.date)}</td>
                  <td className="py-1 pr-4 text-gray-700">{s.prev_clock_out}</td>
                  <td className="py-1 pr-4 text-gray-700">{s.clock_in}</td>
                  <td className="py-1 pr-4 text-right text-gray-700">{formatMinutes(s.rest_minutes)}</td>
                  <td className="py-1 text-right font-medium text-red-700">{formatMinutes(s.shortage_minutes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 締め承認（上司用）
// ─────────────────────────────────────────────────────────────────────────────

/** 自分が承認できる「申請中」の一覧。タブに件数を出すため、ページ側からも使う */
export function usePendingClosings() {
  return useQuery<Closing[]>({
    queryKey: ['closing-pending'],
    queryFn: () => api.get('/api/v1/attendance/closings/pending/').then((r) => r.data),
  })
}

export function ClosingApprovalPanel() {
  const qc = useQueryClient()
  const { data: pending = [], isLoading } = usePendingClosings()
  const [rejectId, setRejectId] = useState<string | null>(null)   // 差戻しコメント入力中の申請
  const [comment, setComment]   = useState('')
  const [error, setError]       = useState('')

  const decideMut = useMutation({
    mutationFn: ({ id, action, comment }: { id: string; action: 'approve' | 'reject'; comment?: string }) =>
      api.post(`/api/v1/attendance/closings/${id}/${action}/`, { comment: comment ?? '' }),
    onSuccess: () => {
      setRejectId(null)
      setComment('')
      setError('')
      qc.invalidateQueries({ queryKey: ['closing-pending'] })
      qc.invalidateQueries({ queryKey: ['closing'] })
    },
    onError: (e) => setError(apiErrorMessage(e, '処理に失敗しました')),
  })

  return (
    <div className="max-w-4xl">
      <div className="flex items-center gap-2 mb-2">
        <CheckCircle2 size={20} className="text-blue-500" />
        <h2 className="font-semibold text-gray-700">勤怠の締め承認</h2>
      </div>
      <p className="text-xs text-gray-500 mb-4">
        部下から届いた締め申請の一覧です。承認すると、その月の給与計算ができるようになります。
        修正が必要な場合は、理由を書いて差戻してください（本人が勤怠を直して再申請できます）。
      </p>
      {error && <p className="mb-3 text-sm text-red-600">{error}</p>}

      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        {isLoading ? (
          <p className="text-gray-400 text-sm p-6 text-center">読み込み中...</p>
        ) : pending.length === 0 ? (
          <p className="text-gray-400 text-sm p-8 text-center flex items-center justify-center gap-2">
            <Clock size={16} /> 承認待ちの締め申請はありません
          </p>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-gray-50">
              <tr className="text-gray-500 text-xs">
                <th className="text-left px-4 py-3 font-medium">対象月</th>
                <th className="text-left px-4 py-3 font-medium">社員番号</th>
                <th className="text-left px-4 py-3 font-medium">氏名</th>
                <th className="text-left px-4 py-3 font-medium">部署</th>
                <th className="text-left px-4 py-3 font-medium">申請日時</th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {pending.map((c) => (
                <tr key={c.id} className="align-top">
                  <td className="px-4 py-3 font-medium text-gray-800">{c.year}年{c.month}月</td>
                  <td className="px-4 py-3 text-gray-500">{c.employee_number}</td>
                  <td className="px-4 py-3 text-gray-800">{c.employee_name}</td>
                  <td className="px-4 py-3 text-gray-600">{c.department}</td>
                  <td className="px-4 py-3 text-gray-500 text-xs">{formatDateTime(c.submitted_at)}</td>
                  <td className="px-4 py-3">
                    {rejectId === c.id ? (
                      /* 差戻しコメントの入力欄 */
                      <div className="space-y-2 min-w-[260px]">
                        <textarea
                          value={comment}
                          onChange={(e) => setComment(e.target.value)}
                          placeholder="差戻しの理由（例: 4/10 の退勤時刻を確認してください）"
                          rows={2}
                          className="w-full px-2 py-1.5 border border-gray-300 rounded-lg text-xs"
                        />
                        <div className="flex gap-2 justify-end">
                          <button
                            onClick={() => { setRejectId(null); setComment('') }}
                            className="px-3 py-1 text-xs text-gray-600 hover:bg-gray-100 rounded-lg"
                          >
                            キャンセル
                          </button>
                          <button
                            onClick={() => decideMut.mutate({ id: c.id!, action: 'reject', comment })}
                            disabled={!comment.trim() || decideMut.isPending}
                            className="px-3 py-1 text-xs font-medium text-white bg-orange-600 hover:bg-orange-700 disabled:bg-orange-300 rounded-lg"
                          >
                            差戻す
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="flex gap-2 justify-end">
                        <button
                          onClick={() => decideMut.mutate({ id: c.id!, action: 'approve' })}
                          disabled={decideMut.isPending}
                          data-help="この月の勤怠を承認します。承認すると給与計算の対象になります。"
                          className="px-3 py-1 text-xs font-medium text-white bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 rounded-lg"
                        >
                          承認
                        </button>
                        <button
                          onClick={() => { setRejectId(c.id); setComment(''); setError('') }}
                          data-help="理由を書いて本人に差戻します。本人は勤怠を修正して再申請できます。"
                          className="px-3 py-1 text-xs font-medium text-orange-700 border border-orange-300 hover:bg-orange-50 rounded-lg"
                        >
                          差戻し
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
