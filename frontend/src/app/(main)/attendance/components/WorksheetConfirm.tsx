'use client'
/**
 * WorksheetConfirm — OC作業表アップロード後の「登録内容の確認画面」
 *
 * サーバーが作業表を解析した結果（preview）を一覧表示し、チェックが付いた項目だけを登録する。
 *   - 初期状態では全てにチェックが入っている
 *   - チェックを外した項目はサーバーに送らない（＝登録されない）
 *
 * 用語:
 *   - state（ステート）… 画面が覚えている値。変わると画面が再描画される
 *   - props（プロップス）… 親コンポーネントから渡される値
 */
import { useMemo, useState } from 'react'
import api from '@/lib/api'
import { AlertTriangle, ChevronDown, ChevronRight, ClipboardCheck } from 'lucide-react'

// ── サーバーから返る型（backend/apps/attendance/worksheet_import.py の build_preview と対応） ──

type ItemStatus = 'new' | 'update' | 'same'
type ManagerRole = 'primary' | 'secondary'

interface PreviewManager {
  name: string                      // 作業表に書かれていた名前（例: 「柏」）
  role: ManagerRole
  match: 'matched' | 'ambiguous' | 'not_found'
  employee_id: string | null        // 名前から自動で見つかった社員
  employee_name: string | null
  candidates: { id: string; full_name: string }[]
  registered: boolean               // すでに同じ役割で登録済みか
}

interface PreviewProject {
  code: string
  name: string
  manager_raw: string
  managers: PreviewManager[]
  used: boolean                     // 作業表の中で実際に作業時間が入力されているか
  status: ItemStatus
  existing_name: string | null
}

interface PreviewAttendance {
  date: string                      // YYYY-MM-DD
  sheet: string                     // シート名（「4月」など）
  clock_in: string | null
  clock_out: string | null
  break_minutes: number
  note: string
  projects: { code: string; minutes: number }[]
  status: ItemStatus
}

export interface WorksheetPreview {
  employee: { id: string; full_name: string }
  projects: PreviewProject[]
  attendance: PreviewAttendance[]
  warnings: string[]
}

export interface WorksheetCommitResult {
  projects_created: number
  projects_updated: number
  managers_registered: number
  attendance_created: number
  attendance_updated: number
  warnings: string[]
}

interface EmployeeOption {
  id: string
  full_name: string
}

interface Props {
  preview: WorksheetPreview
  employees: EmployeeOption[]       // 管理者を手動で選ぶためのプルダウン候補
  onCancel: () => void
  onDone: (result: WorksheetCommitResult) => void
}

// ── 表示用の小さな部品・関数 ──

const STATUS_STYLE: Record<ItemStatus, { label: string; cls: string }> = {
  new:    { label: '新規',     cls: 'bg-blue-100 text-blue-700' },
  update: { label: '更新',     cls: 'bg-amber-100 text-amber-700' },
  same:   { label: '変更なし', cls: 'bg-gray-100 text-gray-500' },
}

function StatusChip({ status }: { status: ItemStatus }) {
  const s = STATUS_STYLE[status]
  return <span className={`px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap ${s.cls}`}>{s.label}</span>
}

/** 分 → "9:45" 形式 */
function minutesToHM(min: number): string {
  return `${Math.floor(min / 60)}:${String(min % 60).padStart(2, '0')}`
}

const DAY_JP = ['日', '月', '火', '水', '木', '金', '土']
/** "2026-04-01" → "4/1(水)" */
function formatDate(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return `${m}/${d}(${DAY_JP[new Date(y, m - 1, d).getDay()]})`
}

/** 管理者 1 人を識別するキー（プロジェクトの件番 + 何番目か） */
const managerKey = (code: string, index: number) => `${code}|${index}`

export default function WorksheetConfirm({ preview, employees, onCancel, onDone }: Props) {
  // ── チェック状態（初期値は「全てチェック」） ──
  const [projectChecked, setProjectChecked] = useState<Record<string, boolean>>(
    () => Object.fromEntries(preview.projects.map((p) => [p.code, true])),
  )
  // 管理者ごとに選ばれている社員ID（自動一致したものが初期値。見つからなければ空）
  const [managerEmployee, setManagerEmployee] = useState<Record<string, string>>(
    () => Object.fromEntries(
      preview.projects.flatMap((p) => p.managers.map((m, i) => [managerKey(p.code, i), m.employee_id ?? ''])),
    ),
  )
  const [managerChecked, setManagerChecked] = useState<Record<string, boolean>>(
    () => Object.fromEntries(
      preview.projects.flatMap((p) => p.managers.map((m, i) => [managerKey(p.code, i), true])),
    ),
  )
  const [attendanceChecked, setAttendanceChecked] = useState<Record<string, boolean>>(
    () => Object.fromEntries(preview.attendance.map((a) => [a.date, true])),
  )
  const [openSheets, setOpenSheets] = useState<Record<string, boolean>>({})
  const [saving, setSaving] = useState(false)
  const [error, setError]   = useState<string | null>(null)

  // 勤怠をシート（月）ごとにまとめる。useMemo = preview が変わらない限り再計算しない
  const sheets = useMemo(() => {
    const map = new Map<string, PreviewAttendance[]>()
    for (const a of preview.attendance) {
      if (!map.has(a.sheet)) map.set(a.sheet, [])
      map.get(a.sheet)!.push(a)
    }
    return Array.from(map, ([name, rows]) => ({ name, rows }))
  }, [preview.attendance])

  // 件番 → 件名（勤怠の行でプロジェクト名をツールチップ表示するため）
  const projectNames = useMemo(
    () => Object.fromEntries(preview.projects.map((p) => [p.code, p.name])),
    [preview.projects],
  )

  /** この管理者は登録対象か（プロジェクト・本人の両方にチェックがあり、社員が選ばれている） */
  const isManagerSelected = (code: string, index: number) => {
    const key = managerKey(code, index)
    return projectChecked[code] && managerChecked[key] && !!managerEmployee[key]
  }

  // ── 登録件数の集計（ボタンやヘッダーに表示） ──
  const selectedProjects   = preview.projects.filter((p) => projectChecked[p.code])
  const selectedAttendance = preview.attendance.filter((a) => attendanceChecked[a.date])
  const selectedManagerCount = preview.projects.reduce(
    (n, p) => n + p.managers.filter((_, i) => isManagerSelected(p.code, i)).length, 0,
  )
  const unresolvedManagerCount = preview.projects.reduce(
    (n, p) => n + p.managers.filter((_, i) => !managerEmployee[managerKey(p.code, i)]).length, 0,
  )
  const nothingSelected = selectedProjects.length === 0 && selectedAttendance.length === 0

  // チェックを外したプロジェクトのうち、未登録（新規）のものに作業時間が付いていると
  // その作業時間は登録できない。事前に知らせる。
  const droppedCodes = useMemo(() => {
    const unavailable = new Set(
      preview.projects.filter((p) => p.status === 'new' && !projectChecked[p.code]).map((p) => p.code),
    )
    const hit = new Set<string>()
    for (const a of preview.attendance) {
      if (!attendanceChecked[a.date]) continue
      for (const pj of a.projects) if (unavailable.has(pj.code)) hit.add(pj.code)
    }
    return Array.from(hit)
  }, [preview, projectChecked, attendanceChecked])

  // ── 一括チェック操作 ──
  const setAllProjects = (value: boolean) =>
    setProjectChecked(Object.fromEntries(preview.projects.map((p) => [p.code, value])))
  const setAllAttendance = (value: boolean) =>
    setAttendanceChecked(Object.fromEntries(preview.attendance.map((a) => [a.date, value])))
  const setSheet = (rows: PreviewAttendance[], value: boolean) =>
    setAttendanceChecked((prev) => ({ ...prev, ...Object.fromEntries(rows.map((a) => [a.date, value])) }))

  // ── 登録 ──
  const handleCommit = async () => {
    setSaving(true)
    setError(null)
    // チェックが付いたものだけを送信データに入れる
    const payload = {
      employee_id: preview.employee.id,
      projects: selectedProjects.map((p) => ({
        code: p.code,
        name: p.name,
        managers: p.managers
          .map((m, i) => ({ employee_id: managerEmployee[managerKey(p.code, i)], role: m.role, index: i }))
          .filter((m) => isManagerSelected(p.code, m.index))
          .map(({ employee_id, role }) => ({ employee_id, role })),
      })),
      attendance: selectedAttendance.map((a) => ({
        date: a.date,
        clock_in: a.clock_in,
        clock_out: a.clock_out,
        break_minutes: a.break_minutes,
        note: a.note,
        projects: a.projects,
      })),
    }
    try {
      const res = await api.post('/api/v1/attendance/worksheet-commit/', payload)
      onDone(res.data)
    } catch (e: any) {
      const data = e.response?.data
      // detail = 月締めでロック中の月が含まれるときなどにサーバーが返す日本語メッセージ
      setError(data?.error ?? data?.detail ?? (data ? JSON.stringify(data) : '登録に失敗しました'))
    } finally {
      setSaving(false)
    }
  }

  const allProjectsChecked   = selectedProjects.length === preview.projects.length
  const allAttendanceChecked = selectedAttendance.length === preview.attendance.length

  return (
    <div className="space-y-5">
      {/* ===== 見出し ===== */}
      <div className="bg-white rounded-xl border border-gray-200 p-5">
        <h2 className="font-semibold text-gray-700 flex items-center gap-2">
          <ClipboardCheck size={16} /> 登録内容の確認
        </h2>
        <p className="text-xs text-gray-500 mt-1">
          {preview.employee.full_name} さんの作業表から読み取った内容です。
          チェックが付いている項目だけが登録されます。登録しない項目はチェックを外してください。
        </p>
        {preview.warnings.length > 0 && (
          <div className="mt-3 p-3 bg-yellow-50 border border-yellow-200 rounded-lg text-xs text-yellow-800">
            <p className="font-semibold flex items-center gap-1 mb-1">
              <AlertTriangle size={13} /> 作業表の中で登録できない行があります
            </p>
            <ul className="list-disc pl-5 space-y-0.5">
              {preview.warnings.map((w, i) => <li key={i}>{w}</li>)}
            </ul>
          </div>
        )}
      </div>

      {/* ===== プロジェクトと管理者 ===== */}
      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="px-5 py-3 border-b border-gray-100 flex items-center justify-between">
          <h3 className="font-semibold text-gray-700 text-sm">
            プロジェクト・管理者
            <span className="ml-2 text-xs font-normal text-gray-500">
              {selectedProjects.length} / {preview.projects.length} 件を登録
            </span>
          </h3>
          <label data-help="すべてのプロジェクトを、登録する／しないでまとめて切り替えます。" className="flex items-center gap-2 text-xs text-gray-600 cursor-pointer">
            <input
              type="checkbox"
              checked={allProjectsChecked}
              onChange={(e) => setAllProjects(e.target.checked)}
            />
            全て選択
          </label>
        </div>

        {preview.projects.length === 0 ? (
          <p className="p-5 text-sm text-gray-400">登録できるプロジェクトはありません</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-gray-50 text-xs text-gray-500">
                <tr>
                  <th className="w-10 px-3 py-2"></th>
                  <th className="px-3 py-2 text-left">件番</th>
                  <th className="px-3 py-2 text-left">件名</th>
                  <th className="px-3 py-2 text-left">状態</th>
                  <th className="px-3 py-2 text-left">管理者（作業表の記載 → 登録する社員）</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {preview.projects.map((p) => {
                  const checked = projectChecked[p.code]
                  return (
                    <tr key={p.code} className={checked ? '' : 'bg-gray-50 text-gray-400'}>
                      <td className="px-3 py-2 text-center align-top">
                        <input
                          type="checkbox"
                          aria-label={`${p.code} を登録する`}
                          checked={checked}
                          onChange={(e) => setProjectChecked((prev) => ({ ...prev, [p.code]: e.target.checked }))}
                        />
                      </td>
                      <td className="px-3 py-2 align-top font-mono text-xs whitespace-nowrap">{p.code}</td>
                      <td className="px-3 py-2 align-top">
                        {p.name}
                        {p.status === 'update' && p.existing_name && (
                          <p className="text-[11px] text-gray-400">現在の登録名: {p.existing_name}</p>
                        )}
                      </td>
                      <td className="px-3 py-2 align-top"><StatusChip status={p.status} /></td>
                      <td className="px-3 py-2 align-top">
                        {p.managers.length === 0 ? (
                          <span className="text-xs text-gray-400">記載なし</span>
                        ) : (
                          <ul className="space-y-1.5">
                            {p.managers.map((m, i) => {
                              const key = managerKey(p.code, i)
                              const employeeId = managerEmployee[key]
                              return (
                                <li key={key} className="flex flex-wrap items-center gap-2 text-xs">
                                  <input
                                    type="checkbox"
                                    aria-label={`${p.code} の管理者 ${m.name} を登録する`}
                                    // 社員が選ばれていない間は登録できないのでチェックも付けられない
                                    disabled={!checked || !employeeId}
                                    checked={checked && managerChecked[key] && !!employeeId}
                                    onChange={(e) => setManagerChecked((prev) => ({ ...prev, [key]: e.target.checked }))}
                                  />
                                  <span className={`px-1.5 py-0.5 rounded ${m.role === 'primary' ? 'bg-indigo-100 text-indigo-700' : 'bg-gray-100 text-gray-600'}`}>
                                    {m.role === 'primary' ? '主' : '従'}
                                  </span>
                                  <span className="font-medium">{m.name}</span>
                                  <span className="text-gray-400">→</span>
                                  <select
                                    aria-label={`${m.name} に対応する社員`}
                                    disabled={!checked}
                                    value={employeeId}
                                    onChange={(e) => setManagerEmployee((prev) => ({ ...prev, [key]: e.target.value }))}
                                    className={`px-2 py-1 border rounded text-xs max-w-[12rem] ${employeeId ? 'border-gray-300' : 'border-amber-400 bg-amber-50'}`}
                                  >
                                    <option value="">
                                      {m.match === 'ambiguous' ? '候補が複数あります — 選択' : '該当する社員なし — 選択'}
                                    </option>
                                    {/* 名前が一致した候補を先頭に、その後に全社員を並べる */}
                                    {m.candidates.length > 1 && (
                                      <optgroup label="候補">
                                        {m.candidates.map((c) => <option key={c.id} value={c.id}>{c.full_name}</option>)}
                                      </optgroup>
                                    )}
                                    <optgroup label="全社員">
                                      {employees.map((emp) => <option key={emp.id} value={emp.id}>{emp.full_name}</option>)}
                                    </optgroup>
                                  </select>
                                  {m.registered && employeeId === m.employee_id && (
                                    <span className="text-gray-400">登録済み</span>
                                  )}
                                </li>
                              )
                            })}
                          </ul>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {unresolvedManagerCount > 0 && (
          <p className="px-5 py-3 border-t border-gray-100 text-xs text-amber-700 bg-amber-50">
            社員が見つからない管理者が {unresolvedManagerCount} 件あります。
            プルダウンで社員を選ぶと登録できます（選ばない場合、その管理者は登録されません）。
          </p>
        )}
      </div>

      {/* ===== 勤怠（月ごとに折りたたみ） ===== */}
      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="px-5 py-3 border-b border-gray-100 flex items-center justify-between">
          <h3 className="font-semibold text-gray-700 text-sm">
            勤怠・プロジェクト別作業時間
            <span className="ml-2 text-xs font-normal text-gray-500">
              {selectedAttendance.length} / {preview.attendance.length} 日を登録
            </span>
          </h3>
          <label data-help="すべての日の勤怠を、登録する／しないでまとめて切り替えます。" className="flex items-center gap-2 text-xs text-gray-600 cursor-pointer">
            <input
              type="checkbox"
              checked={allAttendanceChecked}
              onChange={(e) => setAllAttendance(e.target.checked)}
            />
            全て選択
          </label>
        </div>

        {sheets.length === 0 && (
          <p className="p-5 text-sm text-gray-400">登録できる勤怠データはありません</p>
        )}

        {sheets.map(({ name, rows }) => {
          const checkedCount = rows.filter((a) => attendanceChecked[a.date]).length
          const open = !!openSheets[name]
          return (
            <div key={name} className="border-b border-gray-100 last:border-b-0">
              <div className="flex items-center gap-3 px-5 py-2.5 bg-gray-50">
                <input
                  type="checkbox"
                  aria-label={`${name} の勤怠を全て登録する`}
                  checked={checkedCount === rows.length}
                  // indeterminate = 一部だけチェックされている状態（「－」表示）
                  ref={(el) => { if (el) el.indeterminate = checkedCount > 0 && checkedCount < rows.length }}
                  onChange={(e) => setSheet(rows, e.target.checked)}
                />
                <button
                  type="button"
                  onClick={() => setOpenSheets((prev) => ({ ...prev, [name]: !open }))}
                  data-help="この月（シート）の日ごとの勤怠明細を開いたり閉じたりします。"
                  className="flex-1 flex items-center gap-2 text-left text-sm font-medium text-gray-700"
                >
                  {open ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                  {name}
                  <span className="text-xs font-normal text-gray-500">
                    {checkedCount} / {rows.length} 日
                  </span>
                </button>
              </div>

              {open && (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead className="text-gray-500">
                      <tr>
                        <th className="w-10 px-3 py-1.5"></th>
                        <th className="px-3 py-1.5 text-left">日付</th>
                        <th className="px-3 py-1.5 text-left">始業</th>
                        <th className="px-3 py-1.5 text-left">終業</th>
                        <th className="px-3 py-1.5 text-left">休憩</th>
                        <th className="px-3 py-1.5 text-left">プロジェクト別作業時間</th>
                        <th className="px-3 py-1.5 text-left">備考</th>
                        <th className="px-3 py-1.5 text-left">状態</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-100">
                      {rows.map((a) => {
                        const checked = attendanceChecked[a.date]
                        return (
                          <tr key={a.date} className={checked ? '' : 'bg-gray-50 text-gray-400'}>
                            <td className="px-3 py-1.5 text-center">
                              <input
                                type="checkbox"
                                aria-label={`${a.date} の勤怠を登録する`}
                                checked={checked}
                                onChange={(e) => setAttendanceChecked((prev) => ({ ...prev, [a.date]: e.target.checked }))}
                              />
                            </td>
                            <td className="px-3 py-1.5 whitespace-nowrap">{formatDate(a.date)}</td>
                            <td className="px-3 py-1.5">{a.clock_in ?? '-'}</td>
                            <td className="px-3 py-1.5">{a.clock_out ?? '-'}</td>
                            <td className="px-3 py-1.5">{minutesToHM(a.break_minutes)}</td>
                            <td className="px-3 py-1.5">
                              <div className="flex flex-wrap gap-1">
                                {a.projects.length === 0 && <span className="text-gray-400">-</span>}
                                {a.projects.map((pj) => (
                                  <span
                                    key={pj.code}
                                    title={projectNames[pj.code] ?? ''}
                                    className="px-1.5 py-0.5 rounded bg-gray-100 font-mono"
                                  >
                                    {pj.code} {minutesToHM(pj.minutes)}
                                  </span>
                                ))}
                              </div>
                            </td>
                            <td className="px-3 py-1.5 max-w-[10rem] truncate" title={a.note}>{a.note}</td>
                            <td className="px-3 py-1.5"><StatusChip status={a.status} /></td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )
        })}
      </div>

      {/* ===== 登録ボタン ===== */}
      <div className="bg-white rounded-xl border border-gray-200 p-5">
        {droppedCodes.length > 0 && (
          <p className="mb-3 p-3 bg-yellow-50 border border-yellow-200 rounded-lg text-xs text-yellow-800">
            チェックを外した未登録プロジェクト（{droppedCodes.join(', ')}）の作業時間は登録されません。
          </p>
        )}
        {error && (
          <p className="mb-3 p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-600 break-all">{error}</p>
        )}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-gray-600">
            プロジェクト <b>{selectedProjects.length}</b> 件 ／ 管理者 <b>{selectedManagerCount}</b> 件 ／
            勤怠 <b>{selectedAttendance.length}</b> 日 を登録します
          </p>
          <div className="flex gap-3">
            <button
              type="button"
              onClick={onCancel}
              data-help="何も登録せずに、ファイルを選ぶ画面へ戻ります。"
              disabled={saving}
              className="px-4 py-2 text-sm border border-gray-300 rounded-lg text-gray-600 hover:bg-gray-50"
            >
              キャンセル
            </button>
            <button
              type="button"
              onClick={handleCommit}
              data-help="チェックを付けたプロジェクト・管理者・勤怠だけを登録します。"
              disabled={saving || nothingSelected}
              className="px-5 py-2 text-sm font-medium rounded-lg text-white bg-blue-600 hover:bg-blue-700 disabled:bg-gray-300"
            >
              {saving ? '登録中...' : 'チェックした内容を登録'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
