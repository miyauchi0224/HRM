'use client'
/**
 * 有給休暇「年5日取得チェック」の画面部品。
 *
 * - MyObligationCard    : 本人向け。自分があと何日取る必要があるかを表示する
 * - ObligationListPanel : 人事・上司向け。対象者の一覧（絞り込み・CSV・通知の手動実行）
 *
 * 労働基準法では、年10日以上の有給が付与された人に、1年以内に5日取得させる義務がある。
 */
import { useState } from 'react'
import { useQuery, useMutation, keepPreviousData } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Download, Bell } from 'lucide-react'
import api from '@/lib/api'

const BASE = '/api/v1/leave/obligation'

// ===== 型定義（API の戻り値の形） =====
type ObligationStatus = 'danger' | 'warning' | 'on_track' | 'achieved'

interface ObligationRow {
  employee_id: string
  employee_number: string
  employee_name: string
  department: string
  fiscal_year: number
  granted_days: number
  taken_days: number
  required_days: number
  shortage_days: number
  base_date: string
  deadline: string
  days_left: number
  is_overdue: boolean
  status: ObligationStatus
  status_label: string
}

// 本人向け API は、対象外のとき applicable=false だけが返る
type MyObligation = ({ applicable: true } & ObligationRow) | { applicable: false; fiscal_year: number }

interface ObligationList {
  fiscal_year: number
  base_date: string
  deadline: string
  summary: Record<ObligationStatus | 'total', number>
  results: ObligationRow[]
}

// 状態の表示設定。色だけに頼らず、必ず文字（label）も一緒に表示する
const STATUS_CONFIG: Record<ObligationStatus, { label: string; badge: string; text: string }> = {
  danger:   { label: '危険',   badge: 'bg-red-100 text-red-700',       text: 'text-red-600' },
  warning:  { label: '要注意', badge: 'bg-yellow-100 text-yellow-700', text: 'text-yellow-600' },
  on_track: { label: '順調',   badge: 'bg-blue-100 text-blue-700',     text: 'text-blue-600' },
  achieved: { label: '達成',   badge: 'bg-green-100 text-green-700',   text: 'text-green-600' },
}
const STATUS_KEYS: ObligationStatus[] = ['danger', 'warning', 'on_track', 'achieved']

/** 期限までの残り日数を文章にする */
function daysLeftText(row: { days_left: number; is_overdue: boolean }) {
  if (row.days_left < 0) return row.is_overdue ? `${Math.abs(row.days_left)}日超過` : '期限終了'
  return `あと${row.days_left}日`
}

/** 認証付きでファイルをダウンロードする（<a href> だとログイン情報が付かないため、いったん取得してから保存する） */
async function downloadFile(url: string, fallbackName: string) {
  try {
    const res = await api.get(url, { responseType: 'blob' })
    const match = (res.headers['content-disposition'] ?? '').match(/filename="?([^";]+)"?/)
    const blobUrl = window.URL.createObjectURL(res.data)
    const a = document.createElement('a')
    a.href = blobUrl
    a.download = match ? match[1] : fallbackName
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    window.URL.revokeObjectURL(blobUrl)
  } catch {
    alert('ダウンロードに失敗しました')
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// 本人向け: 年5日取得の状況
// ─────────────────────────────────────────────────────────────────────────────
export function MyObligationCard() {
  const { data } = useQuery<MyObligation>({
    queryKey: ['leave-obligation', 'me'],
    queryFn: () => api.get(`${BASE}/me/`).then((r) => r.data),
  })

  // 読み込み中、または対象外（付与10日未満など）のときは何も表示しない
  if (!data || !data.applicable) return null

  const st = STATUS_CONFIG[data.status]
  const achieved = data.status === 'achieved'
  // 不足があり、期限が近い（要注意・危険）ときは枠全体を目立たせる
  const alertBox =
    data.status === 'danger'  ? 'border-red-300 bg-red-50'
    : data.status === 'warning' ? 'border-yellow-300 bg-yellow-50'
    : 'border-gray-200 bg-white'
  // 進み具合（5日のうち何日取ったか）を棒で表す。最大 100%
  const percent = Math.min(100, Math.round((data.taken_days / data.required_days) * 100))

  return (
    <div className={`rounded-xl border p-4 mb-6 ${alertBox}`} data-help="年10日以上の有給が付与された人は、年度内に5日取得する必要があります。その進み具合です。">
      <div className="flex items-center justify-between gap-3 flex-wrap mb-2">
        <p className="flex items-center gap-2 text-sm font-semibold text-gray-700">
          {achieved
            ? <CheckCircle2 size={16} className="text-green-600" />
            : <AlertTriangle size={16} className={st.text} />}
          年5日取得の状況（{data.fiscal_year}年度）
        </p>
        <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${st.badge}`}>{st.label}</span>
      </div>

      {achieved ? (
        <p className="text-sm text-gray-600">
          {data.taken_days}日取得済みです。年5日の取得義務を達成しています。
        </p>
      ) : (
        <p className={`text-sm ${data.status === 'on_track' ? 'text-gray-600' : `font-medium ${st.text}`}`}>
          あと <span className="text-lg font-bold">{data.shortage_days}</span> 日の取得が必要です
          （取得済み {data.taken_days}日 / 5日、期限 {data.deadline}・{daysLeftText(data)}）
        </p>
      )}

      {/* 進捗バー */}
      <div className="mt-3 h-2 bg-gray-200 rounded-full overflow-hidden" role="progressbar"
        aria-valuenow={data.taken_days} aria-valuemin={0} aria-valuemax={data.required_days}
        aria-label="年5日取得の進み具合">
        <div className={`h-full rounded-full ${achieved ? 'bg-green-500' : 'bg-blue-500'}`} style={{ width: `${percent}%` }} />
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 人事・上司向け: 一覧
// ─────────────────────────────────────────────────────────────────────────────
export function ObligationListPanel({ isHR }: { isHR: boolean }) {
  const now = new Date()
  const thisFiscalYear = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1

  // 絞り込み条件
  const [fiscalYear, setFiscalYear] = useState(thisFiscalYear)
  const [statusFilter, setStatusFilter] = useState<ObligationStatus | ''>('')
  const [department, setDepartment] = useState('')
  const [shortageOnly, setShortageOnly] = useState(false)

  // 条件を URL のクエリ文字列（?a=1&b=2 の形）にまとめる。一覧と CSV で同じものを使う
  const params = new URLSearchParams({ fiscal_year: String(fiscalYear) })
  if (statusFilter) params.set('status', statusFilter)
  if (department.trim()) params.set('department', department.trim())
  if (shortageOnly) params.set('shortage_only', 'true')
  const query = params.toString()

  const { data, isLoading, isError, refetch } = useQuery<ObligationList>({
    queryKey: ['leave-obligation', 'list', query],
    queryFn: () => api.get(`${BASE}/?${query}`).then((r) => r.data),
    placeholderData: keepPreviousData,   // 条件を変えて再取得する間も、前の表示を残す（ちらつき防止）
  })

  // 通知の手動実行（人事のみ）
  const notifyMutation = useMutation({
    mutationFn: () => api.post(`${BASE}/notify/`, { fiscal_year: fiscalYear }).then((r) => r.data),
    onSuccess: (res: { notified_count: number; manager_count: number }) => {
      alert(
        res.notified_count === 0
          ? '新しく通知する対象者はいませんでした（通知済み、または期限まで90日以上あります）'
          : `本人 ${res.notified_count}名、上司 ${res.manager_count}名に通知しました`,
      )
      refetch()
    },
    onError: () => alert('通知の送信に失敗しました'),
  })

  const rows = data?.results ?? []
  const summary = data?.summary

  return (
    <div>
      <p className="text-xs text-gray-500 mb-4">
        年10日以上の有給が付与された社員が対象です。基準日（年度開始日）から1年以内に5日の取得が必要です。
        {!isHR && ' 自分が上司として登録されている部下の分を表示しています。'}
      </p>

      {/* 状態ごとの人数（押すとその状態で絞り込み。もう一度押すと解除） */}
      {summary && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
          {STATUS_KEYS.map((key) => (
            <button
              key={key}
              type="button"
              aria-pressed={statusFilter === key}
              onClick={() => setStatusFilter(statusFilter === key ? '' : key)}
              data-help="押すと、この状態の社員だけに絞り込みます。もう一度押すと解除します。"
              className={`bg-white rounded-xl border p-3 text-center transition-colors ${
                statusFilter === key ? 'border-blue-500 ring-1 ring-blue-500' : 'border-gray-200 hover:border-gray-300'
              }`}
            >
              <p className="text-xs text-gray-400 mb-1">{STATUS_CONFIG[key].label}</p>
              <p className={`text-2xl font-bold ${STATUS_CONFIG[key].text}`}>
                {summary[key]}<span className="text-sm font-normal ml-1">名</span>
              </p>
            </button>
          ))}
        </div>
      )}

      {/* 絞り込み・操作 */}
      <div className="flex flex-wrap items-end gap-3 mb-4">
        <div>
          <label htmlFor="ob-year" className="text-xs text-gray-500 block mb-1">年度</label>
          <select id="ob-year" value={fiscalYear} onChange={(e) => setFiscalYear(Number(e.target.value))}
            className="px-3 py-1.5 border border-gray-300 rounded-lg text-sm bg-white">
            {[thisFiscalYear, thisFiscalYear - 1, thisFiscalYear - 2].map((y) => (
              <option key={y} value={y}>{y}年度</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="ob-status" className="text-xs text-gray-500 block mb-1">状態</label>
          <select id="ob-status" value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as ObligationStatus | '')}
            className="px-3 py-1.5 border border-gray-300 rounded-lg text-sm bg-white">
            <option value="">すべて</option>
            {STATUS_KEYS.map((key) => (
              <option key={key} value={key}>{STATUS_CONFIG[key].label}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="ob-dept" className="text-xs text-gray-500 block mb-1">部署（部分一致）</label>
          <input id="ob-dept" value={department} onChange={(e) => setDepartment(e.target.value)}
            placeholder="例: 設計"
            className="px-3 py-1.5 border border-gray-300 rounded-lg text-sm w-40" />
        </div>
        <label className="flex items-center gap-1.5 text-sm text-gray-600 pb-1.5">
          <input type="checkbox" checked={shortageOnly} onChange={(e) => setShortageOnly(e.target.checked)} />
          不足している人のみ
        </label>

        <div className="flex gap-2 ml-auto">
          <button
            type="button"
            onClick={() => downloadFile(`${BASE}/export/?${query}`, `leave_obligation_${fiscalYear}.csv`)}
            data-help="いま表示している条件の一覧を CSV ファイルでダウンロードします（Excel で開けます）。"
            className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border border-gray-300 rounded-lg text-gray-700 bg-white hover:bg-gray-50"
          >
            <Download size={14} /> CSV
          </button>
          {isHR && (
            <button
              type="button"
              disabled={notifyMutation.isPending}
              onClick={() => {
                if (confirm('5日に届いていない本人とその上司に通知を送りますか？\n（同じ段階で通知済みの人には送りません）')) {
                  notifyMutation.mutate()
                }
              }}
              data-help="期限まで90日以内で5日に届いていない本人と、その上司に通知を送ります。同じ通知が重複して届くことはありません。"
              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg text-white bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300"
            >
              <Bell size={14} /> {notifyMutation.isPending ? '送信中...' : '不足者に通知'}
            </button>
          )}
        </div>
      </div>

      {/* 一覧表 */}
      <div className="bg-white rounded-xl border border-gray-200 overflow-x-auto">
        {isLoading ? (
          <p className="text-center text-gray-400 text-sm py-10">読み込み中...</p>
        ) : isError ? (
          <p className="text-center text-red-500 text-sm py-10">一覧を取得できませんでした</p>
        ) : rows.length === 0 ? (
          <p className="text-center text-gray-400 text-sm py-10">
            該当する社員がいません（付与日数が10日以上の有給残高が登録されている社員が対象です）
          </p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-gray-400 text-xs border-b border-gray-100">
                <th className="text-left px-4 py-3 font-medium">社員</th>
                <th className="text-left px-4 py-3 font-medium">部署</th>
                <th className="text-right px-4 py-3 font-medium">付与</th>
                <th className="text-right px-4 py-3 font-medium">取得済み</th>
                <th className="text-right px-4 py-3 font-medium">不足</th>
                <th className="text-left px-4 py-3 font-medium">期限</th>
                <th className="text-left px-4 py-3 font-medium">状態</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const st = STATUS_CONFIG[r.status]
                return (
                  <tr key={r.employee_id} className="border-b border-gray-50 hover:bg-gray-50">
                    <td className="px-4 py-3">
                      <span className="font-medium text-gray-700">{r.employee_name}</span>
                      <span className="text-xs text-gray-400 ml-2">{r.employee_number}</span>
                    </td>
                    <td className="px-4 py-3 text-gray-600">{r.department}</td>
                    <td className="px-4 py-3 text-right text-gray-600">{r.granted_days}日</td>
                    <td className="px-4 py-3 text-right text-gray-600">{r.taken_days}日</td>
                    <td className={`px-4 py-3 text-right ${r.shortage_days > 0 ? `font-semibold ${st.text}` : 'text-gray-400'}`}>
                      {r.shortage_days > 0 ? `${r.shortage_days}日` : '—'}
                    </td>
                    <td className="px-4 py-3 text-gray-600 whitespace-nowrap">
                      {r.deadline}
                      <span className="text-xs text-gray-400 ml-2">{daysLeftText(r)}</span>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`text-xs px-2.5 py-1 rounded-full font-medium whitespace-nowrap ${st.badge}`}>
                        {st.label}{r.is_overdue && '（期限超過）'}
                      </span>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
