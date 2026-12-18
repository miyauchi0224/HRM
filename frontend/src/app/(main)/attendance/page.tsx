'use client'
import { useState, useRef } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { useAuthStore } from '@/lib/store'
import {
  Clock, Play, Square, Download, Upload,
  FileSpreadsheet, FileText, File,
  ChevronLeft, ChevronRight, Plus, Pencil, Trash2, X, Check, ShieldAlert,
  GanttChartSquare, CheckCircle2, Circle,
} from 'lucide-react'
import WorksheetConfirm, { type WorksheetPreview, type WorksheetCommitResult } from './components/WorksheetConfirm'
import {
  ClosingStatusBar, WorktimeSummary, ClosingApprovalPanel,
  useClosing, usePendingClosings, apiErrorMessage,
} from './components/ClosingPanel'

type AttendanceStatus = 'not_started' | 'working' | 'break' | 'done'
type Tab = 'clock' | 'export' | 'upload' | 'projects' | 'overtime36' | 'gantt' | 'closing'

// ===== 月ナビゲーション用ユーティリティ =====
function addMonths(ym: string, delta: number): string {
  const [y, m] = ym.split('-').map(Number)
  const d = new Date(y, m - 1 + delta, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}

// 曜日を返す（月〜日）
const DAY_NAMES = ['日', '月', '火', '水', '木', '金', '土']
function getDayOfWeek(dateStr: string): string {
  // タイムゾーンずれを防ぐため UTC 0:00 で解析
  const [y, m, d] = dateStr.split('-').map(Number)
  return DAY_NAMES[new Date(y, m - 1, d).getDay()]
}

// 日付セル用: "4/1(水)" 形式で返す
function formatDateWithDay(dateStr: string): string {
  const [, m, d] = dateStr.split('-').map(Number)
  const dow = getDayOfWeek(dateStr)
  return `${m}/${d}(${dow})`
}

// 祝日マップ型
type HolidayMap = Record<string, string> // date → name

interface ProjectEntry {
  project: string   // project UUID
  minutes: number
}

interface EditData {
  stamped_clock_in:  string
  clock_in:          string
  stamped_clock_out: string
  clock_out:         string
  break_minutes:     number
  note:              string
  project_records:   ProjectEntry[]
}

export default function AttendancePage() {
  const qc = useQueryClient()
  const user = useAuthStore((s) => s.user)
  const isManager = user?.role && ['supervisor', 'manager', 'hr', 'accounting', 'admin'].includes(user.role)
  const [breakMinutes, setBreakMinutes] = useState(60)
  const [activeTab, setActiveTab]       = useState<Tab>('clock')
  const [yearMonth, setYearMonth]       = useState(() => new Date().toISOString().slice(0, 7))
  const [editId, setEditId]             = useState<string | null>(null)
  const [editData, setEditData]         = useState<EditData>({ stamped_clock_in: '', clock_in: '', stamped_clock_out: '', clock_out: '', break_minutes: 60, note: '', project_records: [] })

  const today = new Date().toISOString().slice(0, 10)

  const { data: records = [] } = useQuery<any[]>({
    queryKey: ['attendance', yearMonth],
    queryFn: () => api.get(`/api/v1/attendance/?year_month=${yearMonth}`).then((r) => r.data.results ?? r.data),
    // API は新しい日付順で返すので、画面では日付の昇順（1日 → 月末）に並べ替える
    // select = 取得したデータを画面用に加工するオプション。"YYYY-MM-DD" は文字列比較でそのまま日付順になる
    select: (rows) => [...rows].sort((a, b) => a.date.localeCompare(b.date)),
  })

  const { data: projects = [] } = useQuery<any[]>({
    queryKey: ['projects'],
    queryFn: () => api.get('/api/v1/attendance/projects/').then((r) => r.data.results ?? r.data),
  })

  // 祝日データを月ごとに取得
  const [ymYear, ymMonth] = yearMonth.split('-')
  const { data: holidayData } = useQuery<{ holidays: { date: string; name: string }[] }>({
    queryKey: ['holidays', yearMonth],
    queryFn: () => api.get(`/api/v1/calendar/holidays/?year=${ymYear}&month=${Number(ymMonth)}`).then((r) => r.data),
    staleTime: 1000 * 60 * 60, // 1時間キャッシュ
  })
  // date → name のマップ
  const holidayMap: HolidayMap = Object.fromEntries(
    (holidayData?.holidays ?? []).map(({ date, name }) => [date, name])
  )

  // 月締めの状態。申請中・承認済（is_locked）の月は勤怠を編集できない
  const { data: closing } = useClosing(yearMonth)
  const isLocked = closing?.is_locked ?? false
  // 自分が承認できる締め申請（上司用）。1 件でもあれば「締め承認」タブを出す
  const { data: pendingClosings = [] } = usePendingClosings()

  const todayRecord = records.find((r: any) => r.date === today)

  const getStatus = (): AttendanceStatus => {
    if (!todayRecord) return 'not_started'
    if (todayRecord.clock_out) return 'done'
    return 'working'
  }

  const clockInMutation = useMutation({
    mutationFn: () => api.post('/api/v1/attendance/clock-in/', {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['attendance'] }),
    // 今月が締め申請中・承認済のときなど、サーバーが断った理由を表示する
    onError: (e) => alert(apiErrorMessage(e, '出勤の打刻に失敗しました')),
  })

  const clockOutMutation = useMutation({
    mutationFn: () => api.post('/api/v1/attendance/clock-out/', { break_minutes: breakMinutes }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['attendance'] }),
    onError: (e) => alert(apiErrorMessage(e, '退勤の打刻に失敗しました')),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Partial<EditData> }) =>
      api.patch(`/api/v1/attendance/${id}/`, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['attendance'] })
      setEditId(null)
    },
    onError: (e) => alert(apiErrorMessage(e, '勤怠の保存に失敗しました')),
  })

  const startEdit = (r: any) => {
    if (isLocked) return   // 締め申請中・承認済の月は編集させない（API 側でも拒否される）
    setEditId(r.id)
    // 備考が未入力の場合、祝日名をデフォルトとして設定
    const defaultNote = r.note ?? (holidayMap[r.date] ? holidayMap[r.date] : '')
    setEditData({
      stamped_clock_in:  r.stamped_clock_in  ?? '',
      clock_in:          r.clock_in          ?? '',
      stamped_clock_out: r.stamped_clock_out ?? '',
      clock_out:         r.clock_out         ?? '',
      break_minutes:     r.break_minutes     ?? 60,
      note:              defaultNote,
      project_records:   (r.project_records ?? []).map((pr: any) => ({
        project: pr.project,
        minutes: pr.minutes,
      })),
    })
  }

  const saveEdit = () => {
    if (!editId) return
    updateMutation.mutate({
      id: editId,
      data: {
        stamped_clock_in:  editData.stamped_clock_in  || null,
        clock_in:          editData.clock_in          || null,
        stamped_clock_out: editData.stamped_clock_out || null,
        clock_out:         editData.clock_out         || null,
        break_minutes:     editData.break_minutes,
        note:              editData.note,
        project_records:   editData.project_records.filter((pr) => pr.project),
      },
    })
  }

  // プロジェクト行の操作ヘルパー
  const addProjectEntry = () =>
    setEditData((d) => ({ ...d, project_records: [...d.project_records, { project: '', minutes: 0 }] }))

  const updateProjectEntry = (idx: number, field: keyof ProjectEntry, value: string | number) =>
    setEditData((d) => {
      const updated = [...d.project_records]
      updated[idx] = { ...updated[idx], [field]: value }
      return { ...d, project_records: updated }
    })

  const removeProjectEntry = (idx: number) =>
    setEditData((d) => ({ ...d, project_records: d.project_records.filter((_, i) => i !== idx) }))

  // 編集中のプロジェクト合計分数
  const editTotalPjMinutes = editData.project_records.reduce((s, pr) => s + (Number(pr.minutes) || 0), 0)

  // 編集行の労働時間（clock_in/out から計算）
  const calcWorkMinutes = (ci: string, co: string, brk: number): number => {
    if (!ci || !co) return 0
    const [ch, cm] = ci.split(':').map(Number)
    const [oh, om] = co.split(':').map(Number)
    return Math.max(0, (oh * 60 + om) - (ch * 60 + cm) - brk)
  }
  const editWorkMinutes = calcWorkMinutes(editData.clock_in, editData.clock_out, editData.break_minutes)

  const status = getStatus()

  // help = タブにカーソルを乗せたときに表示する簡易ヘルプ（data-help 属性）
  const tabs: { key: Tab; label: string; help: string }[] = [
    { key: 'clock',      label: '打刻',           help: '出勤・退勤の打刻と、月ごとの勤怠一覧の確認・修正ができます。' },
    { key: 'export',     label: 'エクスポート',   help: '勤怠データを CSV・PDF・XLSX（Excel）形式でダウンロードできます。' },
    { key: 'upload',     label: 'アップロード',   help: 'XLSX（OC作業表）または CSV ファイルから、勤怠をまとめて登録・更新できます。' },
    { key: 'projects',   label: 'プロジェクト',   help: 'プロジェクト（件番・名称・管理者）の一覧表示と、追加・編集・削除ができます。' },
    { key: 'gantt',      label: 'ガントチャート', help: 'プロジェクトごとのタスクと日程を、ガントチャート（横棒の工程表）で管理できます。' },
    ...(isManager ? [{ key: 'overtime36' as Tab, label: '36協定状況', help: '社員ごとの月間・年間の残業時間、深夜・休日労働時間、勤務間インターバルの不足回数を確認できます。上司・人事などの権限がある人にだけ表示されます。' }] : []),
    // 締め承認: 管理職ロールの人と、部下から申請が届いている上司に表示する
    ...(isManager || pendingClosings.length > 0 ? [{
      key: 'closing' as Tab,
      label: pendingClosings.length > 0 ? `締め承認（${pendingClosings.length}）` : '締め承認',
      help: '部下から届いた勤怠の締め申請を、承認または差戻しできます。',
    }] : []),
  ]

  return (
    <div>
      <h1 className="text-2xl font-bold text-gray-800 mb-6">出退勤管理</h1>

      {/* タブ */}
      <div className="flex gap-1 mb-6 border-b border-gray-200">
        {tabs.map(({ key, label, help }) => (
          <button
            key={key}
            onClick={() => setActiveTab(key)}
            data-help={help}
            className={`px-5 py-2 text-sm font-medium rounded-t-lg transition-colors ${
              activeTab === key
                ? 'bg-white border border-b-white border-gray-200 text-blue-600 -mb-px'
                : 'text-gray-500 hover:text-gray-700'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* === タブ: 打刻 === */}
      {activeTab === 'clock' && (
        <div>
          <div className="bg-white rounded-xl border border-gray-200 p-6 max-w-md mb-6">
            <div className="flex items-center gap-2 mb-4">
              <Clock size={20} className="text-blue-500" />
              <span className="font-semibold text-gray-700">本日 {today}</span>
            </div>

            <div className="mb-6">
              <StatusBadge status={status} />
              {todayRecord?.clock_in && (
                <div className="mt-2 flex items-baseline gap-2">
                  <p className="text-sm text-gray-700 font-medium">出勤: {todayRecord.clock_in}</p>
                  {todayRecord.stamped_clock_in && todayRecord.stamped_clock_in !== todayRecord.clock_in && (
                    <p className="text-xs text-gray-400">打刻: {todayRecord.stamped_clock_in}</p>
                  )}
                </div>
              )}
              {todayRecord?.clock_out && (
                <div className="flex items-baseline gap-2">
                  <p className="text-sm text-gray-700 font-medium">退勤: {todayRecord.clock_out}</p>
                  {todayRecord.stamped_clock_out && todayRecord.stamped_clock_out !== todayRecord.clock_out && (
                    <p className="text-xs text-gray-400">打刻: {todayRecord.stamped_clock_out}</p>
                  )}
                </div>
              )}
              {todayRecord?.work_minutes > 0 && (
                <p className="text-sm text-gray-500 mt-1">
                  労働時間: {Math.floor(todayRecord.work_minutes / 60)}時間{todayRecord.work_minutes % 60}分
                </p>
              )}
            </div>

            <div className="space-y-3">
              {status === 'not_started' && (
                <button
                  onClick={() => clockInMutation.mutate()}
                  data-help="本日の出勤を打刻（記録）します。"
                  disabled={clockInMutation.isPending}
                  className="w-full flex items-center justify-center gap-2 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white font-medium py-3 rounded-lg transition-colors"
                >
                  <Play size={18} />
                  {clockInMutation.isPending ? '処理中...' : '出勤'}
                </button>
              )}

              {status === 'working' && (
                <>
                  <div>
                    <label className="text-sm text-gray-600 block mb-1">休憩時間（分）</label>
                    <input
                      type="number"
                      value={breakMinutes}
                      onChange={(e) => setBreakMinutes(Number(e.target.value))}
                      min={0}
                      className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm"
                    />
                  </div>
                  <button
                    onClick={() => clockOutMutation.mutate()}
                    data-help="上で入力した休憩時間（分）を付けて、本日の退勤を打刻（記録）します。"
                    disabled={clockOutMutation.isPending}
                    className="w-full flex items-center justify-center gap-2 bg-red-500 hover:bg-red-600 disabled:bg-red-300 text-white font-medium py-3 rounded-lg transition-colors"
                  >
                    <Square size={18} />
                    {clockOutMutation.isPending ? '処理中...' : '退勤'}
                  </button>
                </>
              )}

              {status === 'done' && (
                <p className="text-center text-gray-500 text-sm py-3">
                  本日の勤務が完了しました
                </p>
              )}
            </div>
          </div>

          {/* 月切り替えナビ */}
          <div className="flex items-center gap-3 mb-4">
            <button
              onClick={() => setYearMonth((ym) => addMonths(ym, -1))}
              data-help="前の月の勤怠一覧を表示します。"
              className="p-1.5 rounded-lg hover:bg-gray-100 text-gray-600 transition-colors"
            >
              <ChevronLeft size={18} />
            </button>
            <span className="font-semibold text-gray-700 min-w-[80px] text-center">
              {yearMonth.replace('-', '年')}月
            </span>
            <button
              onClick={() => setYearMonth((ym) => addMonths(ym, 1))}
              data-help="次の月の勤怠一覧を表示します。"
              className="p-1.5 rounded-lg hover:bg-gray-100 text-gray-600 transition-colors"
            >
              <ChevronRight size={18} />
            </button>
            {yearMonth !== today.slice(0, 7) && (
              <button
                onClick={() => setYearMonth(today.slice(0, 7))}
                data-help="今月の勤怠一覧に戻ります。"
                className="text-xs text-blue-600 hover:underline"
              >
                今月に戻る
              </button>
            )}
          </div>

          {/* 月締めの状態と「締め申請」ボタン */}
          <ClosingStatusBar yearMonth={yearMonth} />

          {/* 当月の労働時間・深夜・休日労働・勤務間インターバル */}
          <WorktimeSummary yearMonth={yearMonth} />

          {/* 勤怠一覧 */}
          <div className="bg-white rounded-xl border border-gray-200 p-5 overflow-x-auto">
            <h2 className="font-semibold text-gray-700 mb-4">
              {yearMonth.replace('-', '年')}月の勤怠
            </h2>
            {records.length > 0 ? (
              <table className="w-full text-sm min-w-[700px]">
                <thead>
                  <tr className="text-gray-500 border-b text-xs">
                    <th className="text-left py-2 font-medium">日付</th>
                    <th className="text-left py-2 font-medium">出勤打刻<br/><span className="text-gray-400 font-normal">出社時刻</span></th>
                    <th className="text-left py-2 font-medium">出勤時刻<br/><span className="text-gray-400 font-normal">勤務開始</span></th>
                    <th className="text-left py-2 font-medium">退勤打刻<br/><span className="text-gray-400 font-normal">退社時刻</span></th>
                    <th className="text-left py-2 font-medium">退勤時刻<br/><span className="text-gray-400 font-normal">勤務終了</span></th>
                    <th className="text-left py-2 font-medium">休憩(分)</th>
                    <th className="text-left py-2 font-medium">プロジェクト</th>
                    <th className="text-left py-2 font-medium">備考</th>
                    <th className="text-left py-2 font-medium">労働時間</th>
                    <th className="text-left py-2 font-medium">残業</th>
                    <th className="py-2 w-16" />
                  </tr>
                </thead>
                <tbody>
                  {records.map((r: any) => {
                    const isHoliday  = !!holidayMap[r.date]
                    const dow        = getDayOfWeek(r.date)
                    const isSaturday = dow === '土'
                    const isSunday   = dow === '日'
                    // 行全体の背景: 祝日・日曜→薄赤、土曜→薄青
                    const rowBg = isHoliday || isSunday ? 'bg-red-50 hover:bg-red-100'
                                : isSaturday            ? 'bg-blue-50 hover:bg-blue-100'
                                :                         'hover:bg-gray-50'
                    // 日付テキスト色
                    const dateColor = isHoliday || isSunday ? 'text-red-600 font-semibold'
                                    : isSaturday            ? 'text-blue-600 font-semibold'
                                    :                         'text-gray-600'
                    return (
                    <tr key={r.id} className={`border-b border-gray-50 ${rowBg}`} onDoubleClick={() => editId !== r.id && startEdit(r)} data-help={editId === r.id ? undefined : isLocked ? '締め申請中・承認済の月のため編集できません。' : 'この行をダブルクリックすると、時刻・休憩・プロジェクト・備考を編集できます。'}>
                      {editId === r.id ? (
                        <>
                          {/* 編集行 */}
                          <td className={`py-2 pr-2 text-xs whitespace-nowrap ${dateColor}`}>
                            <span>{formatDateWithDay(r.date)}</span>
                            {isHoliday && (
                              <span className="block text-red-400 text-[10px] leading-tight">{holidayMap[r.date]}</span>
                            )}
                          </td>
                          <td className="py-1 pr-1">
                            <input
                              type="time"
                              value={editData.stamped_clock_in}
                              onChange={(e) => setEditData((d) => ({ ...d, stamped_clock_in: e.target.value }))}
                              className="w-[90px] px-1.5 py-1 border border-orange-300 rounded text-xs focus:outline-none focus:ring-1 focus:ring-orange-400"
                              title="出社時刻（打刻）"
                            />
                          </td>
                          <td className="py-1 pr-1">
                            <input
                              type="time"
                              value={editData.clock_in}
                              onChange={(e) => setEditData((d) => ({ ...d, clock_in: e.target.value }))}
                              className="w-[90px] px-1.5 py-1 border border-blue-300 rounded text-xs focus:outline-none focus:ring-1 focus:ring-blue-400"
                              title="勤務開始時刻"
                            />
                          </td>
                          <td className="py-1 pr-1">
                            <input
                              type="time"
                              value={editData.stamped_clock_out}
                              onChange={(e) => setEditData((d) => ({ ...d, stamped_clock_out: e.target.value }))}
                              className="w-[90px] px-1.5 py-1 border border-orange-300 rounded text-xs focus:outline-none focus:ring-1 focus:ring-orange-400"
                              title="退社時刻（打刻）"
                            />
                          </td>
                          <td className="py-1 pr-1">
                            <input
                              type="time"
                              value={editData.clock_out}
                              onChange={(e) => setEditData((d) => ({ ...d, clock_out: e.target.value }))}
                              className="w-[90px] px-1.5 py-1 border border-blue-300 rounded text-xs focus:outline-none focus:ring-1 focus:ring-blue-400"
                              title="勤務終了時刻"
                            />
                          </td>
                          <td className="py-1 pr-1">
                            <input
                              type="number"
                              min={0}
                              value={editData.break_minutes}
                              onChange={(e) => setEditData((d) => ({ ...d, break_minutes: Number(e.target.value) }))}
                              className="w-[60px] px-1.5 py-1 border border-blue-300 rounded text-xs focus:outline-none focus:ring-1 focus:ring-blue-400"
                            />
                          </td>
                          <td className="py-1 pr-1 min-w-[220px]">
                            <div className="space-y-1">
                              {editData.project_records.map((pr, idx) => (
                                <div key={idx} className="flex items-center gap-1">
                                  <select
                                    value={pr.project}
                                    onChange={(e) => updateProjectEntry(idx, 'project', e.target.value)}
                                    className="w-[120px] px-1 py-1 border border-blue-300 rounded text-xs focus:outline-none focus:ring-1 focus:ring-blue-400"
                                  >
                                    <option value="">選択</option>
                                    {projects.map((p: any) => (
                                      <option key={p.id} value={p.id}>{p.code}</option>
                                    ))}
                                  </select>
                                  <input
                                    type="number"
                                    min={0}
                                    value={pr.minutes}
                                    onChange={(e) => updateProjectEntry(idx, 'minutes', Number(e.target.value))}
                                    className="w-[52px] px-1 py-1 border border-blue-300 rounded text-xs focus:outline-none focus:ring-1 focus:ring-blue-400"
                                    placeholder="分"
                                  />
                                  <span className="text-xs text-gray-400">分</span>
                                  <button
                                    onClick={() => removeProjectEntry(idx)}
                                    data-help="このプロジェクトの作業時間の行を取り除きます（保存するまで確定しません）。"
                                    className="text-gray-300 hover:text-red-400"
                                  >
                                    <X size={12} />
                                  </button>
                                </div>
                              ))}
                              <button
                                onClick={addProjectEntry}
                                data-help="プロジェクトと作業時間（分）を入力する行を1つ追加します。"
                                className="flex items-center gap-0.5 text-xs text-blue-500 hover:text-blue-700"
                              >
                                <Plus size={11} /> 追加
                              </button>
                              {editData.project_records.length > 0 && (
                                <p className={`text-xs mt-0.5 ${editTotalPjMinutes > editWorkMinutes ? 'text-red-500' : 'text-gray-400'}`}>
                                  合計 {editTotalPjMinutes}分
                                  {editWorkMinutes > 0 && ` / 労働 ${editWorkMinutes}分`}
                                </p>
                              )}
                            </div>
                          </td>
                          <td className="py-1 pr-1">
                            <input
                              type="text"
                              value={editData.note}
                              onChange={(e) => setEditData((d) => ({ ...d, note: e.target.value }))}
                              placeholder="備考"
                              className="w-[120px] px-1.5 py-1 border border-blue-300 rounded text-xs focus:outline-none focus:ring-1 focus:ring-blue-400"
                            />
                          </td>
                          <td className="py-1 text-gray-400 text-xs">—</td>
                          <td className="py-1 text-gray-400 text-xs">—</td>
                          <td className="py-1">
                            <div className="flex gap-1">
                              <button
                                onClick={saveEdit}
                                disabled={updateMutation.isPending}
                                className="p-1 text-blue-600 hover:bg-blue-50 rounded disabled:opacity-50"
                                aria-label="保存"
                                data-help="この日の勤怠の変更内容を保存します。"
                              >
                                <Check size={14} />
                              </button>
                              <button
                                onClick={() => setEditId(null)}
                                className="p-1 text-gray-400 hover:bg-gray-100 rounded"
                                aria-label="キャンセル"
                                data-help="変更を保存せずに編集をやめます。"
                              >
                                <X size={14} />
                              </button>
                            </div>
                          </td>
                        </>
                      ) : (
                        <>
                          {/* 表示行 */}
                          <td className={`py-2 text-xs whitespace-nowrap ${dateColor}`}>
                            <span>{formatDateWithDay(r.date)}</span>
                            {isHoliday && (
                              <span className="block text-red-400 text-[10px] leading-tight">{holidayMap[r.date]}</span>
                            )}
                          </td>
                          <td className="py-2 text-xs whitespace-nowrap text-orange-600 font-medium">
                            {r.stamped_clock_in ?? '—'}
                          </td>
                          <td className="py-2 text-xs whitespace-nowrap text-blue-700">
                            {r.clock_in ?? '—'}
                          </td>
                          <td className="py-2 text-xs whitespace-nowrap text-orange-600 font-medium">
                            {r.stamped_clock_out ?? '—'}
                          </td>
                          <td className="py-2 text-xs whitespace-nowrap text-blue-700">
                            {r.clock_out ?? '—'}
                          </td>
                          <td className="py-2 text-xs">{r.break_minutes ?? '—'}</td>
                          <td className="py-2 text-xs text-gray-500">
                            {r.project_records?.length > 0
                              ? r.project_records.map((pr: any) => (
                                  <span key={pr.id} className="inline-block mr-1 whitespace-nowrap">
                                    {pr.project_code}
                                    <span className="text-gray-400 ml-0.5">{pr.minutes}m</span>
                                  </span>
                                ))
                              : '—'}
                          </td>
                          <td className="py-2 text-xs text-gray-500 max-w-[160px]">
                            {r.note
                              ? <span className="truncate block" data-help={r.note}>{r.note}</span>
                              : '—'}
                          </td>
                          <td className="py-2 text-xs">
                            {r.work_minutes > 0
                              ? `${Math.floor(r.work_minutes / 60)}h${r.work_minutes % 60}m`
                              : '—'}
                          </td>
                          <td className={`py-2 text-xs ${r.overtime_minutes > 0 ? 'text-orange-500 font-medium' : ''}`}>
                            {r.overtime_minutes > 0
                              ? `${Math.floor(r.overtime_minutes / 60)}h${r.overtime_minutes % 60}m`
                              : '—'}
                          </td>
                          <td className="py-2">
                            {/* 締め申請中・承認済の月は編集ボタンを出さない */}
                            {!isLocked && (
                              <button
                                onClick={() => startEdit(r)}
                                className="p-1 text-gray-300 hover:text-blue-500 transition-colors"
                                aria-label="編集"
                                data-help="この日の時刻・休憩・プロジェクト・備考を編集できる状態にします。"
                              >
                                <Pencil size={13} />
                              </button>
                            )}
                          </td>
                        </>
                      )}
                    </tr>
                    )
                  })}
                </tbody>
              </table>
            ) : (
              <p className="text-gray-400 text-sm">打刻記録がありません</p>
            )}
          </div>
        </div>
      )}

      {/* === タブ: エクスポート === */}
      {activeTab === 'export' && (
        <ExportPanel />
      )}

      {/* === タブ: アップロード === */}
      {activeTab === 'upload' && (
        <UploadPanel
          onSuccess={() => {
            qc.invalidateQueries({ queryKey: ['attendance'] })
            setActiveTab('clock')
          }}
          onRegistered={() => {
            // 勤怠とプロジェクトの一覧を再取得させる（キャッシュを無効化）
            qc.invalidateQueries({ queryKey: ['attendance'] })
            qc.invalidateQueries({ queryKey: ['projects'] })
          }}
        />
      )}

      {/* === タブ: プロジェクト === */}
      {activeTab === 'projects' && (
        <ProjectsPanel />
      )}

      {/* === タブ: ガントチャート === */}
      {activeTab === 'gantt' && (
        <GanttPanel />
      )}

      {/* === タブ: 36協定状況 === */}
      {activeTab === 'overtime36' && (
        <OvertimeDashboardPanel />
      )}

      {/* === タブ: 締め承認（上司用） === */}
      {activeTab === 'closing' && (
        <ClosingApprovalPanel />
      )}
    </div>
  )
}

// ===== エクスポートパネル =====
function ExportPanel() {
  const currentMonth = new Date().toISOString().slice(0, 7)
  const currentYear  = new Date().getFullYear()
  const [yearMonth, setYearMonth] = useState(currentMonth)
  const [year, setYear]           = useState(currentYear)
  const [loading, setLoading]     = useState<string | null>(null)

  const MIME_MAP: Record<string, string> = {
    xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    csv:  'text/csv; charset=utf-8',
    pdf:  'application/pdf',
  }

  const download = async (url: string, ext: 'xlsx' | 'csv' | 'pdf') => {
    setLoading(ext)
    try {
      const res = await api.get(url, { responseType: 'blob' })
      const cd = res.headers['content-disposition'] ?? ''
      const match = cd.match(/filename[^;=\n]*=(['"]?)([^'";\n]+)\1/)
      const serverFilename = match ? match[2].trim() : ''
      const filename = serverFilename && serverFilename.endsWith(`.${ext}`)
        ? serverFilename
        : `export_${Date.now()}.${ext}`

      const blob = new Blob([res.data], { type: MIME_MAP[ext] })
      const blobUrl = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = blobUrl
      a.download = filename
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      window.URL.revokeObjectURL(blobUrl)
    } catch {
      alert('ダウンロードに失敗しました')
    } finally {
      setLoading(null)
    }
  }

  return (
    <div className="max-w-lg space-y-6">
      {/* 月次エクスポート */}
      <div className="bg-white rounded-xl border border-gray-200 p-6">
        <h2 className="font-semibold text-gray-700 mb-1 flex items-center gap-2">
          <Download size={16} /> 月次エクスポート（CSV / PDF）
        </h2>
        <p className="text-xs text-gray-400 mb-4">指定月の勤怠データを出力します</p>

        <div className="mb-4">
          <label className="text-sm text-gray-600 block mb-1">対象月</label>
          <input
            type="month"
            value={yearMonth}
            onChange={(e) => setYearMonth(e.target.value)}
            className="px-3 py-2 border border-gray-300 rounded-lg text-sm w-full"
          />
        </div>

        <div className="flex gap-3">
          <button
            onClick={() => download(`/api/v1/attendance/csv-export/?year_month=${yearMonth}`, 'csv')}
            data-help="指定した対象月の勤怠データを CSV ファイルでダウンロードします。"
            disabled={loading !== null}
            className="flex-1 flex items-center justify-center gap-2 bg-green-600 hover:bg-green-700 disabled:bg-green-300 text-white text-sm font-medium py-2.5 rounded-lg transition-colors"
          >
            <FileText size={16} />
            {loading === 'csv' ? '生成中...' : 'CSV ダウンロード'}
          </button>

          <button
            onClick={() => download(`/api/v1/attendance/pdf-export/?year_month=${yearMonth}`, 'pdf')}
            data-help="指定した対象月の勤怠データを PDF ファイルでダウンロードします。"
            disabled={loading !== null}
            className="flex-1 flex items-center justify-center gap-2 bg-red-600 hover:bg-red-700 disabled:bg-red-300 text-white text-sm font-medium py-2.5 rounded-lg transition-colors"
          >
            <File size={16} />
            {loading === 'pdf' ? '生成中...' : 'PDF ダウンロード'}
          </button>
        </div>
      </div>

      {/* 年度エクスポート（XLSX） */}
      <div className="bg-white rounded-xl border border-gray-200 p-6">
        <h2 className="font-semibold text-gray-700 mb-1 flex items-center gap-2">
          <FileSpreadsheet size={16} /> 年度エクスポート（XLSX）
        </h2>
        <p className="text-xs text-gray-400 mb-4">
          1年分の勤怠表（月別シート）を Excel 形式でダウンロードします
        </p>

        <div className="mb-4">
          <label className="text-sm text-gray-600 block mb-1">対象年度</label>
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="px-3 py-2 border border-gray-300 rounded-lg text-sm w-full"
          >
            {[currentYear - 1, currentYear, currentYear + 1].map((y) => (
              <option key={y} value={y}>{y}年度</option>
            ))}
          </select>
        </div>

        <button
          onClick={() => download(`/api/v1/attendance/template/?year=${year}`, 'xlsx')}
          data-help="指定した年度の1年分の勤怠表（月別シート）を Excel 形式でダウンロードします。"
          disabled={loading !== null}
          className="w-full flex items-center justify-center gap-2 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white text-sm font-medium py-2.5 rounded-lg transition-colors"
        >
          <FileSpreadsheet size={16} />
          {loading === 'xlsx' ? '生成中...' : 'XLSX ダウンロード'}
        </button>
      </div>
    </div>
  )
}

// ===== アップロードパネル =====
// onSuccess    … CSV の即時登録が終わったとき（打刻タブへ戻る）
// onRegistered … 作業表の確認画面から登録が終わったとき（結果を表示したいのでタブは移動しない）
function UploadPanel({ onSuccess, onRegistered }: { onSuccess: () => void; onRegistered: () => void }) {
  const [file, setFile]       = useState<File | null>(null)
  const [result, setResult]   = useState<{ created: number; updated: number; errors: string[] } | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError]     = useState<string | null>(null)
  // 作業表（XLSX）を解析した結果。値が入っている間は確認画面を表示する
  const [preview, setPreview] = useState<WorksheetPreview | null>(null)
  // 確認画面で登録した結果
  const [worksheetResult, setWorksheetResult] = useState<WorksheetCommitResult | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  // 確認画面で管理者を手動選択するための社員一覧（確認画面を開いたときだけ取得）
  const { data: employees = [] } = useQuery<any[]>({
    queryKey: ['employees-for-project'],
    queryFn: () => api.get('/api/v1/employees/?for_project=true').then((r) => r.data.results ?? r.data),
    enabled: preview !== null,
  })

  const resetFile = () => {
    setFile(null)
    if (fileRef.current) fileRef.current.value = ''
  }

  const handleUpload = async () => {
    if (!file) return
    setLoading(true)
    setResult(null)
    setWorksheetResult(null)
    setError(null)

    const form = new FormData()
    form.append('file', file)

    // XLSX（OC作業表）はすぐには登録せず、まず解析だけ行って確認画面を表示する
    if (file.name.toLowerCase().endsWith('.xlsx')) {
      try {
        const res = await api.post('/api/v1/attendance/worksheet-preview/', form, {
          headers: { 'Content-Type': 'multipart/form-data' },
        })
        setPreview(res.data)
      } catch (e: any) {
        setError(e.response?.data?.error ?? '作業表の読み込みに失敗しました')
      } finally {
        setLoading(false)
      }
      return
    }

    // CSV は従来どおり即時登録
    try {
      const res = await api.post('/api/v1/attendance/upload/', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      setResult(res.data)
      setFile(null)
      if (fileRef.current) fileRef.current.value = ''
      if (res.data.created > 0 || res.data.updated > 0) onSuccess()
    } catch (e: any) {
      setError(e.response?.data?.error ?? 'アップロードに失敗しました')
    } finally {
      setLoading(false)
    }
  }

  // ── 確認画面（作業表の解析結果があるとき） ──
  if (preview) {
    return (
      <WorksheetConfirm
        preview={preview}
        employees={employees}
        onCancel={() => setPreview(null)}
        onDone={(res) => {
          setWorksheetResult(res)
          setPreview(null)
          resetFile()
          onRegistered()
        }}
      />
    )
  }

  return (
    <div className="max-w-lg">
      <div className="bg-white rounded-xl border border-gray-200 p-6">
        <h2 className="font-semibold text-gray-700 mb-1 flex items-center gap-2">
          <Upload size={16} /> 勤怠データのアップロード
        </h2>
        <p className="text-xs text-gray-400 mb-5">
          XLSX または CSV ファイルをアップロードして出退勤情報を一括登録・更新します
        </p>

        <div className="bg-gray-50 rounded-lg p-4 mb-5 text-xs text-gray-600">
          <p className="font-semibold mb-2">対応フォーマット</p>
          <p className="mb-1">
            <span className="font-medium">XLSX：</span>
            OC作業表。プロジェクト（件番・件名・管理者）と勤怠を読み取り、確認画面で内容を確認してから登録します
          </p>
          <p>
            <span className="font-medium">CSV：</span>
            列順 — 日付, 曜日, 出勤時刻, 退勤時刻, 休憩(分), 労働時間(分), 残業時間(分), プロジェクト, 備考
          </p>
        </div>

        <div
          className="border-2 border-dashed border-gray-300 rounded-xl p-8 text-center mb-4 cursor-pointer hover:border-blue-400 transition-colors"
          onClick={() => fileRef.current?.click()}
          data-help="クリックしてファイルを選ぶか、ここへドラッグ＆ドロップします（.xlsx / .csv）。"
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            const f = e.dataTransfer.files[0]
            if (f) setFile(f)
          }}
        >
          <Upload size={28} className="mx-auto text-gray-400 mb-2" />
          {file ? (
            <p className="text-sm font-medium text-blue-600">{file.name}</p>
          ) : (
            <>
              <p className="text-sm text-gray-500">クリックまたはドラッグ＆ドロップ</p>
              <p className="text-xs text-gray-400 mt-1">.xlsx / .csv</p>
            </>
          )}
          <input
            ref={fileRef}
            type="file"
            accept=".xlsx,.csv"
            className="hidden"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </div>

        <button
          onClick={handleUpload}
          data-help={!file
            ? 'ファイルを選ぶと押せます。XLSX は確認画面へ進み、CSV はすぐに登録されます。'
            : file.name.toLowerCase().endsWith('.xlsx')
              ? '作業表を読み取り、登録前の確認画面を表示します。この時点ではまだ登録されません。'
              : 'CSV の内容で勤怠をすぐに登録・更新します。'}
          disabled={!file || loading}
          className="w-full flex items-center justify-center gap-2 bg-blue-600 hover:bg-blue-700 disabled:bg-gray-300 text-white font-medium py-3 rounded-lg transition-colors"
        >
          <Upload size={16} />
          {loading ? '読み込み中...' : file?.name.toLowerCase().endsWith('.xlsx') ? '内容を確認する' : 'アップロード'}
        </button>

        {/* 作業表（確認画面経由）の登録結果 */}
        {worksheetResult && (
          <div className={`mt-4 p-4 rounded-lg text-sm ${worksheetResult.warnings.length > 0 ? 'bg-yellow-50 border border-yellow-200' : 'bg-green-50 border border-green-200'}`}>
            <p className="font-semibold mb-1">✓ 登録が完了しました</p>
            <p className="text-gray-600">
              プロジェクト: 新規 {worksheetResult.projects_created}件 / 更新 {worksheetResult.projects_updated}件
              　管理者: {worksheetResult.managers_registered}件
            </p>
            <p className="text-gray-600">
              勤怠: 新規 {worksheetResult.attendance_created}日 / 更新 {worksheetResult.attendance_updated}日
            </p>
            {worksheetResult.warnings.length > 0 && (
              <ul className="mt-2 space-y-1">
                {worksheetResult.warnings.map((w, i) => (
                  <li key={i} className="text-yellow-800 text-xs">{w}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        {result && (
          <div className={`mt-4 p-4 rounded-lg text-sm ${result.errors.length > 0 ? 'bg-yellow-50 border border-yellow-200' : 'bg-green-50 border border-green-200'}`}>
            <p className="font-semibold mb-1">
              {result.errors.length === 0 ? '✓ アップロード完了' : '⚠ 一部エラーがあります'}
            </p>
            <p className="text-gray-600">新規登録: {result.created}件　更新: {result.updated}件</p>
            {result.errors.length > 0 && (
              <ul className="mt-2 space-y-1">
                {result.errors.map((e, i) => (
                  <li key={i} className="text-red-600 text-xs">{e}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        {error && (
          <div className="mt-4 p-4 bg-red-50 border border-red-200 rounded-lg text-sm text-red-600">
            {error}
          </div>
        )}
      </div>
    </div>
  )
}

// ===== プロジェクト管理パネル =====
interface Manager {
  id: string
  full_name: string
}

interface Project {
  id: string
  code: string
  name: string
  primary_managers: Manager[]
  secondary_managers: Manager[]
  primary_manager_ids?: string[]
  secondary_manager_ids?: string[]
  start_date: string | null
  end_date: string | null
}

function ProjectsPanel() {
  const qc = useQueryClient()
  const [showNew, setShowNew]   = useState(false)
  const [editId, setEditId]     = useState<string | null>(null)
  const [editData, setEditData] = useState<Partial<Project>>({})

  const { data: projects = [], isLoading } = useQuery<Project[]>({
    queryKey: ['projects'],
    queryFn: () => api.get('/api/v1/attendance/projects/').then((r) => r.data.results ?? r.data),
  })

  // プロジェクト管理者選択用: 顧客ロール含む全社員
  const { data: employees = [] } = useQuery<any[]>({
    queryKey: ['employees-for-project'],
    queryFn: () => api.get('/api/v1/employees/?for_project=true').then((r) => r.data.results ?? r.data),
  })

  const deleteMut = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/attendance/projects/${id}/`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['projects'] }),
  })

  const updateMut = useMutation({
    mutationFn: ({ id, data }: { id: string; data: Partial<Project> }) =>
      api.patch(`/api/v1/attendance/projects/${id}/`, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['projects'] })
      setEditId(null)
    },
  })

  const startEdit = (p: Project) => {
    setEditId(p.id)
    setEditData({ code: p.code, name: p.name, manager: p.manager })
  }

  return (
    <div className="max-w-2xl">
      <div className="flex items-center justify-between mb-4">
        <h2 className="font-semibold text-gray-700">プロジェクト一覧</h2>
        <button
          onClick={() => setShowNew(true)}
          data-help="プロジェクト（件番・名称・管理者）を新しく登録する画面を開きます。"
          className="flex items-center gap-1.5 text-sm bg-blue-600 hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg"
        >
          <Plus size={14} /> 追加
        </button>
      </div>

      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        {isLoading ? (
          <p className="text-gray-400 text-sm p-6">読み込み中...</p>
        ) : projects.length === 0 ? (
          <p className="text-gray-400 text-sm p-6">プロジェクトが登録されていません</p>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-gray-50">
              <tr className="text-gray-500 text-xs">
                <th className="text-left px-4 py-3 font-medium">件番</th>
                <th className="text-left px-4 py-3 font-medium">プロジェクト名</th>
                <th className="text-left px-4 py-3 font-medium">管理者</th>
                <th className="px-4 py-3 w-20" />
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-50">
              {projects.map((p) => (
                <tr key={p.id} className="hover:bg-gray-50">
                  {editId === p.id ? (
                    <>
                      <td className="px-4 py-2">
                        <input
                          value={editData.code ?? ''}
                          onChange={(e) => setEditData((d) => ({ ...d, code: e.target.value }))}
                          className="w-full px-2 py-1 border border-gray-300 rounded text-sm"
                        />
                      </td>
                      <td className="px-4 py-2">
                        <input
                          value={editData.name ?? ''}
                          onChange={(e) => setEditData((d) => ({ ...d, name: e.target.value }))}
                          className="w-full px-2 py-1 border border-gray-300 rounded text-sm"
                        />
                      </td>
                      <td className="px-4 py-2 space-y-2">
                        <div>
                          <label className="text-xs text-gray-500 block mb-1">主管理者</label>
                          <select
                            multiple
                            value={editData.primary_manager_ids ?? []}
                            onChange={(e) => setEditData((d) => ({
                              ...d,
                              primary_manager_ids: Array.from(e.target.selectedOptions, (opt) => opt.value)
                            }))}
                            className="w-full px-2 py-1 border border-gray-300 rounded text-sm"
                            size={2}
                          >
                            {employees.map((e: any) => (
                              <option key={e.id} value={e.id}>{e.full_name}</option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <label className="text-xs text-gray-500 block mb-1">従管理者</label>
                          <select
                            multiple
                            value={editData.secondary_manager_ids ?? []}
                            onChange={(e) => setEditData((d) => ({
                              ...d,
                              secondary_manager_ids: Array.from(e.target.selectedOptions, (opt) => opt.value)
                            }))}
                            className="w-full px-2 py-1 border border-gray-300 rounded text-sm"
                            size={2}
                          >
                            {employees.map((e: any) => (
                              <option key={e.id} value={e.id}>{e.full_name}</option>
                            ))}
                          </select>
                        </div>
                      </td>
                      <td className="px-4 py-2">
                        <div className="flex gap-1.5">
                          <button
                            onClick={() => updateMut.mutate({ id: p.id, data: editData })}
                            data-help="このプロジェクトの変更内容を保存します。"
                            className="p-1 text-blue-600 hover:bg-blue-50 rounded"
                          >
                            <Check size={14} />
                          </button>
                          <button
                            onClick={() => setEditId(null)}
                            data-help="変更を保存せずに編集をやめます。"
                            className="p-1 text-gray-400 hover:bg-gray-100 rounded"
                          >
                            <X size={14} />
                          </button>
                        </div>
                      </td>
                    </>
                  ) : (
                    <>
                      <td className="px-4 py-3 font-mono text-gray-700">{p.code}</td>
                      <td className="px-4 py-3 text-gray-800">{p.name}</td>
                      <td className="px-4 py-3 text-gray-500">
                        <div className="space-y-1">
                          {p.primary_managers?.length > 0 && (
                            <div className="text-xs">
                              <span className="font-medium text-gray-600">主: </span>
                              {p.primary_managers.map(m => m.full_name).join(', ')}
                            </div>
                          )}
                          {p.secondary_managers?.length > 0 && (
                            <div className="text-xs">
                              <span className="font-medium text-gray-600">従: </span>
                              {p.secondary_managers.map(m => m.full_name).join(', ')}
                            </div>
                          )}
                          {!p.primary_managers?.length && !p.secondary_managers?.length && '—'}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex gap-1.5">
                          <button
                            onClick={() => startEdit(p)}
                            data-help="このプロジェクトを、この行の中で編集できる状態にします。"
                            className="p-1 text-gray-300 hover:text-blue-500 transition-colors"
                          >
                            <Pencil size={13} />
                          </button>
                          <button
                            onClick={() => confirm('このプロジェクトを削除しますか？') && deleteMut.mutate(p.id)}
                            data-help="このプロジェクトを削除します（確認メッセージが表示されます）。"
                            className="p-1 text-gray-300 hover:text-red-500 transition-colors"
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </td>
                    </>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {showNew && (
        <NewProjectModal
          employees={employees}
          onClose={() => setShowNew(false)}
          onSaved={() => {
            setShowNew(false)
            qc.invalidateQueries({ queryKey: ['projects'] })
          }}
        />
      )}
    </div>
  )
}

function NewProjectModal({
  employees,
  onClose,
  onSaved,
}: {
  employees: any[]
  onClose: () => void
  onSaved: () => void
}) {
  const [code,              setCode]              = useState('')
  const [name,              setName]              = useState('')
  const [primaryManagers,   setPrimaryManagers]   = useState<string[]>([])
  const [secondaryManagers, setSecondaryManagers] = useState<string[]>([])
  const [saving,            setSaving]            = useState(false)
  const [error,             setError]             = useState('')

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      await api.post('/api/v1/attendance/projects/', {
        code,
        name,
        primary_manager_ids: primaryManagers,
        secondary_manager_ids: secondaryManagers,
      })
      onSaved()
    } catch (e: any) {
      setError(
        e.response?.data?.code?.[0] ??
        e.response?.data?.name?.[0] ??
        e.response?.data?.primary_manager_ids?.[0] ??
        '登録に失敗しました'
      )
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-2xl shadow-xl w-full max-w-sm">
        <div className="flex items-center justify-between p-5 border-b border-gray-100">
          <h2 className="font-bold text-gray-800">プロジェクトを追加</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600 text-xl">×</button>
        </div>
        <div className="p-5 space-y-4">
          <div>
            <label className="text-sm font-medium text-gray-700 block mb-1">
              件番 <span className="text-red-500">*</span>
            </label>
            <input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="例: PJ-2026-001"
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 block mb-1">
              プロジェクト名 <span className="text-red-500">*</span>
            </label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="例: ○○システム開発"
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm"
            />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 block mb-1">
              主管理者 <span className="text-red-500">*</span>
            </label>
            <select
              multiple
              value={primaryManagers}
              onChange={(e) => setPrimaryManagers(Array.from(e.target.selectedOptions, (opt) => opt.value))}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm"
              size={3}
            >
              {employees.map((e: any) => (
                <option key={e.id} value={e.id}>{e.full_name}</option>
              ))}
            </select>
            <p className="text-xs text-gray-500 mt-1">Ctrl+クリックで複数選択</p>
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 block mb-1">
              従管理者
            </label>
            <select
              multiple
              value={secondaryManagers}
              onChange={(e) => setSecondaryManagers(Array.from(e.target.selectedOptions, (opt) => opt.value))}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm"
              size={3}
            >
              {employees.map((e: any) => (
                <option key={e.id} value={e.id}>{e.full_name}</option>
              ))}
            </select>
          </div>
          {error && <p className="text-sm text-red-600">{error}</p>}
        </div>
        <div className="flex gap-3 px-5 pb-5">
          <button
            onClick={onClose}
            className="flex-1 py-2.5 border border-gray-300 rounded-lg text-sm text-gray-600 hover:bg-gray-50 font-medium"
          >
            キャンセル
          </button>
          <button
            onClick={save}
            data-help="入力した内容でプロジェクトを登録します。件番・プロジェクト名・主管理者が必須です。"
            disabled={!code.trim() || !name.trim() || primaryManagers.length === 0 || saving}
            className="flex-1 py-2.5 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white rounded-lg text-sm font-medium"
          >
            {saving ? '登録中...' : '登録'}
          </button>
        </div>
      </div>
    </div>
  )
}

// ===== ガントチャートパネル =====
function GanttPanel() {
  const qc = useQueryClient()
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null)
  const [showTaskForm, setShowTaskForm] = useState(false)
  const [editTask, setEditTask] = useState<any | null>(null)
  const [taskForm, setTaskForm] = useState({ title: '', start_date: '', end_date: '', status: 'todo', progress: 0, assignee: '', description: '' })

  const { data: projects = [] } = useQuery<any[]>({
    queryKey: ['projects-all'],
    queryFn: () => api.get('/api/v1/attendance/projects/').then(r => r.data.results ?? r.data),
  })
  // ガントチャートのタスク担当者用: 顧客ロール含む全社員
  const { data: employees = [] } = useQuery<any[]>({
    queryKey: ['employees-for-project'],
    queryFn: () => api.get('/api/v1/employees/?for_project=true').then(r => r.data.results ?? r.data),
  })
  const { data: ganttData, isLoading } = useQuery<any>({
    queryKey: ['gantt', selectedProjectId],
    queryFn: () => api.get(`/api/v1/attendance/projects/${selectedProjectId}/gantt/`).then(r => r.data),
    enabled: !!selectedProjectId,
  })

  const createTaskMut = useMutation({
    mutationFn: (data: any) => api.post('/api/v1/attendance/project-tasks/', { ...data, project: selectedProjectId }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['gantt', selectedProjectId] }); setShowTaskForm(false); resetForm() },
  })
  const updateTaskMut = useMutation({
    mutationFn: ({ id, data }: any) => api.patch(`/api/v1/attendance/project-tasks/${id}/`, data),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['gantt', selectedProjectId] }); setEditTask(null) },
  })
  const deleteTaskMut = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/attendance/project-tasks/${id}/`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['gantt', selectedProjectId] }),
  })

  const resetForm = () => setTaskForm({ title: '', start_date: '', end_date: '', status: 'todo', progress: 0, assignee: '', description: '' })

  const tasks: any[] = ganttData?.tasks ?? []
  const project = ganttData?.project

  // ガントチャート描画用: 全タスクの日付範囲を計算
  const allDates = tasks.flatMap(t => [t.start_date, t.end_date].filter(Boolean))
  const minDate = allDates.length > 0 ? allDates.reduce((a, b) => a < b ? a : b) : new Date().toISOString().slice(0, 10)
  const maxDate = allDates.length > 0 ? allDates.reduce((a, b) => a > b ? a : b) : new Date().toISOString().slice(0, 10)
  const startMs = new Date(minDate).getTime()
  const endMs   = new Date(maxDate).getTime()
  const totalDays = Math.max(1, Math.ceil((endMs - startMs) / 86400000) + 1)

  const STATUS_COLOR: Record<string, string> = {
    todo: 'bg-gray-300', in_progress: 'bg-blue-400', review: 'bg-yellow-400', done: 'bg-green-400',
  }
  const STATUS_LABEL: Record<string, string> = {
    todo: '未着手', in_progress: '進行中', review: 'レビュー中', done: '完了',
  }

  const downloadTemplate = async () => {
    if (!selectedProjectId) return
    const res = await api.get(`/api/v1/attendance/projects/${selectedProjectId}/template-csv/`, { responseType: 'blob' })
    const url = URL.createObjectURL(res.data)
    const a = document.createElement('a')
    a.href = url; a.download = 'tasks_template.csv'; a.click()
    URL.revokeObjectURL(url)
  }

  const [importFile, setImportFile] = useState<File | null>(null)
  const importRef = useRef<HTMLInputElement>(null)
  const importMut = useMutation({
    mutationFn: (fd: FormData) => api.post(`/api/v1/attendance/projects/${selectedProjectId}/import-tasks/`, fd),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['gantt', selectedProjectId] }); setImportFile(null) },
  })

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <GanttChartSquare size={20} className="text-blue-500" />
        <h2 className="font-semibold text-gray-700">プロジェクト ガントチャート</h2>
        <select
          value={selectedProjectId ?? ''}
          onChange={e => setSelectedProjectId(e.target.value || null)}
          className="px-3 py-1.5 border border-gray-300 rounded-lg text-sm ml-auto"
        >
          <option value="">プロジェクトを選択</option>
          {projects.map(p => <option key={p.id} value={p.id}>{p.code} {p.name}</option>)}
        </select>
      </div>

      {selectedProjectId && (
        <>
          {/* プロジェクト情報 */}
          {project && (
            <div className="bg-white border border-gray-200 rounded-xl p-4 text-sm">
              <div className="flex items-center justify-between">
                <div>
                  <span className="font-semibold text-gray-800">{project.code} {project.name}</span>
                  <span className="ml-3 text-gray-500 text-xs">{project.start_date} 〜 {project.end_date}</span>
                </div>
                <div className="flex gap-2">
                  <button onClick={downloadTemplate} data-help="タスクを一括登録するための CSV のひな形（テンプレート）をダウンロードします。" className="text-xs border border-gray-300 px-2 py-1 rounded hover:bg-gray-50">テンプレートDL</button>
                  <button onClick={() => importRef.current?.click()} data-help="選んだ CSV ファイルの内容で、このプロジェクトのタスクをまとめて登録します。選択後すぐに実行されます。" className="text-xs border border-blue-300 text-blue-600 px-2 py-1 rounded hover:bg-blue-50">CSV一括登録</button>
                  <input ref={importRef} type="file" accept=".csv" className="hidden"
                    onChange={e => { const f = e.target.files?.[0]; if (f) { const fd = new FormData(); fd.append('file', f); importMut.mutate(fd) } }} />
                  <button onClick={() => setShowTaskForm(true)} data-help="このプロジェクトに作業項目（タスク）を追加する入力フォームを開きます。" className="text-xs bg-blue-600 text-white px-2 py-1 rounded hover:bg-blue-700">+ タスク追加</button>
                </div>
              </div>
            </div>
          )}

          {/* ガントチャート */}
          {isLoading ? <p className="text-gray-400 text-sm">読み込み中...</p> : tasks.length === 0 ? (
            <p className="text-gray-400 text-sm bg-white border rounded-xl p-8 text-center">タスクがありません。「タスク追加」から作業項目を登録してください。</p>
          ) : (
            <div className="bg-white border border-gray-200 rounded-xl overflow-hidden">
              <div className="overflow-x-auto">
                <table className="text-xs w-full">
                  <thead className="bg-gray-50">
                    <tr>
                      <th className="text-left px-3 py-2 font-medium text-gray-600 w-48 min-w-[12rem]">タスク名</th>
                      <th className="text-left px-3 py-2 font-medium text-gray-600 w-20">担当者</th>
                      <th className="text-left px-3 py-2 font-medium text-gray-600 w-20">ステータス</th>
                      <th className="text-right px-3 py-2 font-medium text-gray-600 w-12">進捗</th>
                      <th className="px-3 py-2 font-medium text-gray-600 min-w-[300px]">
                        <div className="flex justify-between text-gray-400">
                          <span>{minDate}</span><span>{maxDate}</span>
                        </div>
                      </th>
                      <th className="w-16" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    {tasks.map(task => {
                      const taskStart = task.start_date ? new Date(task.start_date).getTime() : startMs
                      const taskEnd   = task.end_date   ? new Date(task.end_date).getTime()   : taskStart
                      const leftPct   = totalDays > 1 ? ((taskStart - startMs) / (endMs - startMs)) * 100 : 0
                      const widthPct  = totalDays > 1 ? Math.max(2, ((taskEnd - taskStart) / (endMs - startMs)) * 100) : 100
                      return (
                        <tr key={task.id} className="hover:bg-gray-50">
                          <td className="px-3 py-2 font-medium text-gray-800 truncate max-w-[12rem]">{task.title}</td>
                          <td className="px-3 py-2 text-gray-500 truncate">{task.assignee_name ?? '—'}</td>
                          <td className="px-3 py-2">
                            <span className={`px-1.5 py-0.5 rounded text-white text-xs ${STATUS_COLOR[task.status]}`}>
                              {STATUS_LABEL[task.status]}
                            </span>
                          </td>
                          <td className="px-3 py-2 text-right text-gray-600">{task.progress}%</td>
                          <td className="px-3 py-2">
                            <div className="relative h-5 bg-gray-100 rounded">
                              {task.start_date && (
                                <div
                                  className={`absolute h-full rounded ${STATUS_COLOR[task.status]} opacity-80`}
                                  style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                                  title={`${task.start_date} 〜 ${task.end_date}`}
                                />
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-2 text-right">
                            <button onClick={() => { setEditTask(task); setTaskForm({ title: task.title, start_date: task.start_date ?? '', end_date: task.end_date ?? '', status: task.status, progress: task.progress, assignee: task.assignee ?? '', description: task.description }) }} data-help="このタスクの内容を編集するフォームを開きます。" className="p-1 text-gray-400 hover:text-blue-500"><Pencil size={12} /></button>
                            <button onClick={() => { if (confirm('削除しますか？')) deleteTaskMut.mutate(task.id) }} data-help="このタスクを削除します（確認メッセージが表示されます）。" className="p-1 text-gray-400 hover:text-red-500"><Trash2 size={12} /></button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* タスク追加フォーム */}
          {(showTaskForm || editTask) && (
            <div className="bg-white border border-gray-200 rounded-xl p-4">
              <h3 className="font-medium text-gray-700 mb-3 text-sm">{editTask ? 'タスク編集' : 'タスク追加'}</h3>
              <div className="grid grid-cols-2 gap-3 text-sm">
                <div className="col-span-2">
                  <label className="text-xs text-gray-500 block mb-1">タスク名 *</label>
                  <input value={taskForm.title} onChange={e => setTaskForm(f => ({...f, title: e.target.value}))} className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
                </div>
                <div>
                  <label className="text-xs text-gray-500 block mb-1">担当者</label>
                  <select value={taskForm.assignee} onChange={e => setTaskForm(f => ({...f, assignee: e.target.value}))} className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm">
                    <option value="">未割当</option>
                    {employees.map((emp: any) => <option key={emp.id} value={emp.id}>{emp.full_name}</option>)}
                  </select>
                </div>
                <div>
                  <label className="text-xs text-gray-500 block mb-1">ステータス</label>
                  <select value={taskForm.status} onChange={e => setTaskForm(f => ({...f, status: e.target.value}))} className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm">
                    {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </div>
                <div>
                  <label className="text-xs text-gray-500 block mb-1">開始予定日</label>
                  <input type="date" value={taskForm.start_date} onChange={e => setTaskForm(f => ({...f, start_date: e.target.value}))} className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
                </div>
                <div>
                  <label className="text-xs text-gray-500 block mb-1">終了予定日</label>
                  <input type="date" value={taskForm.end_date} onChange={e => setTaskForm(f => ({...f, end_date: e.target.value}))} className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
                </div>
                <div>
                  <label className="text-xs text-gray-500 block mb-1">進捗率 ({taskForm.progress}%)</label>
                  <input type="range" min={0} max={100} value={taskForm.progress} onChange={e => setTaskForm(f => ({...f, progress: Number(e.target.value)}))} className="w-full" />
                </div>
              </div>
              <div className="flex gap-2 mt-3">
                <button
                  onClick={() => {
                    const payload = { title: taskForm.title, start_date: taskForm.start_date || null, end_date: taskForm.end_date || null, status: taskForm.status, progress: taskForm.progress, assignee: taskForm.assignee || null, description: taskForm.description }
                    editTask ? updateTaskMut.mutate({ id: editTask.id, data: payload }) : createTaskMut.mutate(payload)
                  }}
                  disabled={!taskForm.title}
                  data-help={editTask ? '入力した内容でこのタスクを更新します。' : '入力した内容でタスクを追加します。タスク名は必須です。'}
                  className="px-3 py-1.5 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white text-xs rounded-lg font-medium"
                >
                  {editTask ? '更新' : '追加'}
                </button>
                <button onClick={() => { setShowTaskForm(false); setEditTask(null); resetForm() }} className="px-3 py-1.5 bg-gray-200 hover:bg-gray-300 text-gray-700 text-xs rounded-lg">キャンセル</button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  )
}

// ===== 36協定状況ダッシュボード =====
function OvertimeDashboardPanel() {
  const [yearMonth, setYearMonth] = useState(() => new Date().toISOString().slice(0, 7))

  const { data, isLoading } = useQuery<any>({
    queryKey: ['overtime-dashboard', yearMonth],
    queryFn: () => api.get(`/api/v1/attendance/overtime-dashboard/?year_month=${yearMonth}`).then((r) => r.data),
  })

  const RISK_CONFIG = {
    green:  { label: '正常',   badge: 'bg-green-100 text-green-700',  row: '' },
    yellow: { label: '警告',   badge: 'bg-yellow-100 text-yellow-700', row: 'bg-yellow-50' },
    red:    { label: '超過',   badge: 'bg-red-100 text-red-700',      row: 'bg-red-50' },
  }

  const employees: any[] = data?.employees ?? []
  const redCount    = employees.filter((e) => e.risk_level === 'red').length
  const yellowCount = employees.filter((e) => e.risk_level === 'yellow').length
  // 勤務間インターバル（前日の終業〜当日の始業の休息）が基準に満たない日があった人数
  const intervalCount  = employees.filter((e) => e.interval_shortage_count > 0).length
  const intervalHours  = data?.interval_threshold_hours ?? 11

  // 表と同じ内容を CSV でダウンロード
  const downloadCsv = async () => {
    const res = await api.get(`/api/v1/attendance/overtime-dashboard-csv/?year_month=${yearMonth}`, { responseType: 'blob' })
    const url = URL.createObjectURL(new Blob([res.data]))
    const a = document.createElement('a')
    a.href = url
    a.download = `overtime_${yearMonth}.csv`
    a.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="max-w-6xl">
      <div className="flex items-center justify-between mb-4">
        <div className="flex items-center gap-2">
          <ShieldAlert size={20} className="text-orange-500" />
          <h2 className="font-semibold text-gray-700">36協定 残業時間モニタリング</h2>
        </div>
        <div className="flex items-center gap-2">
          <input
            type="month"
            value={yearMonth}
            onChange={(e) => setYearMonth(e.target.value)}
            className="px-3 py-1.5 border border-gray-300 rounded-lg text-sm"
          />
          <button
            onClick={downloadCsv}
            data-help="表示中の月の一覧（残業・深夜・休日労働・インターバル不足）を CSV でダウンロードします。"
            className="flex items-center gap-1.5 px-3 py-1.5 border border-gray-300 rounded-lg text-sm text-gray-600 hover:bg-gray-50"
          >
            <Download size={14} /> CSV
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
        {[
          { label: '全社員', value: employees.length, cls: 'bg-white border-gray-200 text-gray-700' },
          { label: '⚠ 警告（45h超）', value: yellowCount, cls: 'bg-yellow-50 border-yellow-200 text-yellow-700' },
          { label: '🚨 超過（60h超/360h超）', value: redCount, cls: 'bg-red-50 border-red-200 text-red-700' },
          { label: `インターバル不足（${intervalHours}h未満）`, value: intervalCount, cls: 'bg-white border-gray-200 text-gray-700' },
        ].map((item) => (
          <div key={item.label} className={`rounded-xl border p-4 text-center ${item.cls}`}>
            <p className="text-2xl font-bold">{item.value}</p>
            <p className="text-xs mt-1">{item.label}</p>
          </div>
        ))}
      </div>

      <div className="bg-white rounded-xl border border-gray-200 overflow-x-auto">
        {isLoading ? (
          <p className="text-gray-400 text-sm p-6 text-center">読み込み中...</p>
        ) : (
          <table className="w-full text-sm whitespace-nowrap">
            <thead className="bg-gray-50">
              <tr className="text-gray-500 text-xs">
                <th className="text-left px-4 py-3 font-medium">社員番号</th>
                <th className="text-left px-4 py-3 font-medium">氏名</th>
                <th className="text-left px-4 py-3 font-medium">部署</th>
                <th className="text-left px-4 py-3 font-medium">代表者</th>
                <th className="text-right px-4 py-3 font-medium">月間残業(h)</th>
                <th className="text-right px-4 py-3 font-medium">年間残業(h)</th>
                <th className="text-center px-4 py-3 font-medium">状態</th>
                <th className="text-right px-4 py-3 font-medium">深夜(h)</th>
                <th className="text-right px-4 py-3 font-medium">休日(h)</th>
                <th className="text-right px-4 py-3 font-medium">インターバル不足</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {employees.map((emp) => {
                const cfg = RISK_CONFIG[emp.risk_level as keyof typeof RISK_CONFIG]
                return (
                  <tr key={emp.employee_id} className={`hover:brightness-95 transition-colors ${cfg.row}`}>
                    <td className="px-4 py-3 text-gray-500">{emp.employee_number}</td>
                    <td className="px-4 py-3 font-medium text-gray-800">{emp.full_name}</td>
                    <td className="px-4 py-3 text-gray-600">{emp.department}</td>
                    <td className="px-4 py-3 text-gray-500 text-xs">{emp.representative || '—'}</td>
                    <td className="px-4 py-3 text-right font-mono">{emp.monthly_overtime_hours}</td>
                    <td className="px-4 py-3 text-right font-mono">{emp.annual_overtime_hours}</td>
                    <td className="px-4 py-3 text-center">
                      <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium ${cfg.badge}`}>
                        {cfg.label}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right font-mono">{emp.night_hours}</td>
                    <td className="px-4 py-3 text-right font-mono">{emp.holiday_work_hours}</td>
                    {/* 不足があるときは色だけでなく「回」の文字と太字でも分かるようにする */}
                    <td className={`px-4 py-3 text-right font-mono ${emp.interval_shortage_count > 0 ? 'text-red-700 font-semibold' : 'text-gray-500'}`}>
                      {emp.interval_shortage_count > 0 ? `${emp.interval_shortage_count}回` : '—'}
                    </td>
                  </tr>
                )
              })}
              {employees.length === 0 && (
                <tr><td colSpan={10} className="px-4 py-8 text-center text-gray-400">データがありません</td></tr>
              )}
            </tbody>
          </table>
        )}
      </div>
      <p className="text-xs text-gray-400 mt-2">
        閾値: 月45h超で警告 / 月60h超または年360h超で超過（36協定基準）。
        深夜 = 22:00〜翌5:00 の労働、休日 = 土日・祝日の労働、
        インターバル不足 = 前日の終業から当日の始業までが {intervalHours} 時間未満だった日数。
      </p>
    </div>
  )
}

function StatusBadge({ status }: { status: AttendanceStatus }) {
  const config = {
    not_started: { label: '未出勤',  className: 'bg-gray-100 text-gray-600' },
    working:     { label: '出勤中',  className: 'bg-green-100 text-green-700' },
    break:       { label: '休憩中',  className: 'bg-yellow-100 text-yellow-700' },
    done:        { label: '退勤済',  className: 'bg-blue-100 text-blue-700' },
  }[status]
  return (
    <span className={`inline-block px-3 py-1 rounded-full text-sm font-medium ${config.className}`}>
      {config.label}
    </span>
  )
}
