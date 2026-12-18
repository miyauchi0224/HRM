'use client'
import { useState, useRef } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { useAuthStore } from '@/lib/store'
import { useRouter } from 'next/navigation'
import { Calculator, Download, Upload, Play, Users, ClipboardCheck, AlertTriangle, CheckCircle2 } from 'lucide-react'

interface Employee { id: string; employee_number: string; full_name: string; department: string }
interface CalcResult { employee_number: string; employee_id: string; year: number; month: number; net_salary: number }

// 勤怠の月締め状況（給与計算は「承認済」の社員だけが対象）
type ClosingStatus = 'draft' | 'submitted' | 'approved' | 'rejected'
interface ClosingRow {
  closing_id: string | null
  employee_id: string
  employee_number: string
  full_name: string
  department: string
  status: ClosingStatus
  status_label: string
}
interface ClosingOverview {
  year_month: string
  total: number
  approved_count: number
  unapproved_count: number
  employees: ClosingRow[]
}
// 未承認のため給与計算されなかった社員
interface SkippedRow { employee_id: string; employee_number: string; full_name: string; status: ClosingStatus; status_label: string }

// 締め状態ごとのバッジの色（色だけでなく状態名の文字も必ず表示する）
const CLOSING_BADGE: Record<ClosingStatus, string> = {
  draft:     'bg-gray-100 text-gray-700',
  submitted: 'bg-blue-100 text-blue-700',
  approved:  'bg-green-100 text-green-700',
  rejected:  'bg-orange-100 text-orange-800',
}

export default function SalaryManagePage() {
  const user   = useAuthStore((s) => s.user)
  const router = useRouter()
  const qc     = useQueryClient()

  // 経理・人事・管理者以外はリダイレクト
  const ACCOUNTING_ROLES = ['hr', 'accounting', 'admin']
  if (user && !ACCOUNTING_ROLES.includes(user.role ?? '')) {
    router.replace('/salary')
    return null
  }

  const today     = new Date()
  const [year, setYear]   = useState(today.getFullYear())
  const [month, setMonth] = useState(today.getMonth() + 1)
  const [empId, setEmpId] = useState('')        // 空 = 全員
  const [running, setRunning]   = useState(false)
  const [calcResult, setCalcResult] = useState<CalcResult[] | null>(null)
  const [skipped, setSkipped]       = useState<SkippedRow[]>([])     // 未承認で計算されなかった社員
  const [calcError, setCalcError]   = useState('')
  const [showAllClosing, setShowAllClosing] = useState(false)        // 承認済の社員も一覧に出すか
  const [uploading, setUploading]   = useState(false)
  const [uploadResult, setUploadResult] = useState<any>(null)
  const fileRef = useRef<HTMLInputElement>(null)

  const { data: employees = [] } = useQuery<Employee[]>({
    queryKey: ['employees-list'],
    queryFn: () => api.get('/api/v1/employees/').then((r) => r.data.results ?? r.data),
  })

  // ===== 勤怠の締め状況（対象月が変わるたびに取り直す）=====
  const yearMonth = `${year}-${String(month).padStart(2, '0')}`
  const { data: closing } = useQuery<ClosingOverview>({
    queryKey: ['closing-overview', yearMonth],
    queryFn: () => api.get(`/api/v1/attendance/closings/overview/?year_month=${yearMonth}`).then((r) => r.data),
  })
  const unapproved   = (closing?.employees ?? []).filter((e) => e.status !== 'approved')
  const closingRows  = showAllClosing ? (closing?.employees ?? []) : unapproved
  // 承認取消ができるのは人事・システム管理者だけ
  const canReopen    = ['hr', 'admin'].includes(user?.role ?? '')
  // 対象社員を 1 人に絞っているとき、その人が承認済かどうか
  const selectedRow  = empId ? closing?.employees.find((e) => e.employee_id === empId) : undefined

  // 承認取消: 承認済 → 差戻し に戻して、本人が勤怠を修正・再申請できるようにする
  const reopenClosing = async (row: ClosingRow) => {
    if (!row.closing_id) return
    const comment = prompt(`${row.full_name}さんの ${year}年${month}月の勤怠の承認を取り消します。\n本人に伝える理由を入力してください。`)
    if (comment === null) return   // キャンセル
    try {
      await api.post(`/api/v1/attendance/closings/${row.closing_id}/reopen/`, { comment })
      qc.invalidateQueries({ queryKey: ['closing-overview'] })
    } catch (e: any) {
      alert(e.response?.data?.error ?? '承認取消に失敗しました')
    }
  }

  // ===== 給与計算（自動算出）=====
  // 勤怠の締めが「承認済」の社員だけ計算される。未承認の社員はサーバーが skipped で返してくる。
  const runCalc = async () => {
    setRunning(true)
    setCalcResult(null)
    setSkipped([])
    setCalcError('')
    try {
      const body: any = { year, month }
      if (empId) body.employee_id = empId
      const res = await api.post('/api/v1/salary/payslips/calculate/', body)
      setCalcResult(res.data.payslips ?? [])
      setSkipped(res.data.skipped ?? [])
      qc.invalidateQueries({ queryKey: ['payslips'] })
    } catch (e: any) {
      // 1 人も計算できなかった場合（全員が未承認など）は 400 エラーで理由と未承認者の一覧が返る
      setCalcError(e.response?.data?.error ?? '給与計算に失敗しました')
      setSkipped(e.response?.data?.skipped ?? [])
    } finally {
      setRunning(false)
    }
  }

  // ===== テンプレートダウンロード =====
  const downloadTemplate = async () => {
    const res = await api.get('/api/v1/salary/payslips/template-csv/', { responseType: 'blob' })
    const a = document.createElement('a')
    a.href = window.URL.createObjectURL(new Blob([res.data]))
    a.download = 'payslip_upload_template.csv'
    a.click()
  }

  // ===== CSVアップロード（一括登録）=====
  const uploadCsv = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setUploading(true)
    setUploadResult(null)
    try {
      const form = new FormData()
      form.append('file', file)
      const res = await api.post('/api/v1/salary/payslips/import-csv/', form)
      setUploadResult(res.data)
      qc.invalidateQueries({ queryKey: ['payslips'] })
    } catch {
      alert('アップロードに失敗しました')
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  return (
    <div className="max-w-4xl">
      <h1 className="text-2xl font-bold text-gray-800 mb-6 flex items-center gap-2">
        <Calculator size={22} /> 給与計算管理
      </h1>

      {/* ===== 自動計算 ===== */}
      <section className="bg-white rounded-xl border border-gray-200 p-6 mb-6">
        <h2 className="font-semibold text-gray-700 mb-4 flex items-center gap-2">
          <Play size={16} className="text-green-600" /> 自動給与計算
        </h2>
        <p className="text-xs text-gray-400 mb-4">
          勤怠記録・等級・手当マスタをもとに給与を自動計算します。既存の明細は上書きされます。
          計算できるのは、対象月の勤怠の締めが「承認済」の社員だけです。
        </p>

        <div className="flex flex-wrap gap-4 items-end">
          <div>
            <label className="text-xs font-medium text-gray-600 block mb-1">年</label>
            <input
              type="number"
              value={year}
              onChange={(e) => setYear(Number(e.target.value))}
              className="w-24 px-3 py-2 border border-gray-300 rounded-lg text-sm"
              min={2020} max={2099}
            />
          </div>
          <div>
            <label className="text-xs font-medium text-gray-600 block mb-1">月</label>
            <select
              value={month}
              onChange={(e) => setMonth(Number(e.target.value))}
              className="w-24 px-3 py-2 border border-gray-300 rounded-lg text-sm"
            >
              {Array.from({ length: 12 }, (_, i) => i + 1).map((m) => (
                <option key={m} value={m}>{m}月</option>
              ))}
            </select>
          </div>
          <div className="flex-1 min-w-40">
            <label className="text-xs font-medium text-gray-600 block mb-1">
              対象社員（空欄 = 全員）
            </label>
            <select
              value={empId}
              onChange={(e) => setEmpId(e.target.value)}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm"
            >
              <option value="">全員</option>
              {employees.map((emp) => (
                <option key={emp.id} value={emp.id}>
                  [{emp.employee_number}] {emp.full_name}（{emp.department}）
                </option>
              ))}
            </select>
          </div>
          <button
            onClick={runCalc}
            data-help="指定した年月・対象社員の給与を自動計算します。既存の明細は上書きされます。"
            disabled={running}
            className="flex items-center gap-2 px-5 py-2 bg-green-600 hover:bg-green-700 disabled:bg-green-300 text-white text-sm font-medium rounded-lg transition-colors"
          >
            <Play size={15} />
            {running ? '計算中...' : '給与計算を実行'}
          </button>
        </div>

        {/* ===== 対象月の勤怠の締め状況 ===== */}
        {closing && (
          <div className="mt-5 border border-gray-200 rounded-lg p-4 bg-gray-50">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
              <h3 className="text-sm font-semibold text-gray-700 flex items-center gap-1.5">
                <ClipboardCheck size={15} className="text-blue-600" />
                {year}年{month}月の勤怠の締め状況
              </h3>
              <span className="text-sm text-green-800 flex items-center gap-1">
                <CheckCircle2 size={14} /> 承認済 <strong>{closing.approved_count}</strong>人
              </span>
              <span className={`text-sm flex items-center gap-1 ${closing.unapproved_count > 0 ? 'text-orange-800' : 'text-gray-600'}`}>
                {closing.unapproved_count > 0 && <AlertTriangle size={14} />}
                未承認 <strong>{closing.unapproved_count}</strong>人
              </span>
              <span className="text-xs text-gray-500">（対象 {closing.total}人）</span>
              <label className="ml-auto text-xs text-gray-600 flex items-center gap-1 cursor-pointer">
                <input type="checkbox" checked={showAllClosing} onChange={(e) => setShowAllClosing(e.target.checked)} />
                承認済の社員も表示
              </label>
            </div>

            {selectedRow && selectedRow.status !== 'approved' && (
              <p className="mt-2 text-sm text-orange-900 flex items-center gap-1.5">
                <AlertTriangle size={14} />
                選択中の {selectedRow.full_name}さんは「{selectedRow.status_label}」のため、まだ給与計算できません。
              </p>
            )}

            {closingRows.length > 0 ? (
              <div className="mt-3 max-h-56 overflow-auto bg-white border border-gray-200 rounded-lg">
                <table className="w-full text-xs">
                  <thead className="bg-gray-50 sticky top-0">
                    <tr className="text-gray-500">
                      <th className="text-left px-3 py-2 font-medium">社員番号</th>
                      <th className="text-left px-3 py-2 font-medium">氏名</th>
                      <th className="text-left px-3 py-2 font-medium">部署</th>
                      <th className="text-left px-3 py-2 font-medium">締め状態</th>
                      {canReopen && <th className="px-3 py-2" />}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100">
                    {closingRows.map((row) => (
                      <tr key={row.employee_id}>
                        <td className="px-3 py-1.5 text-gray-500">{row.employee_number}</td>
                        <td className="px-3 py-1.5 text-gray-800">{row.full_name}</td>
                        <td className="px-3 py-1.5 text-gray-600">{row.department}</td>
                        <td className="px-3 py-1.5">
                          <span className={`inline-block px-2 py-0.5 rounded-full font-medium ${CLOSING_BADGE[row.status]}`}>
                            {row.status_label}
                          </span>
                        </td>
                        {canReopen && (
                          <td className="px-3 py-1.5 text-right">
                            {row.status === 'approved' && (
                              <button
                                onClick={() => reopenClosing(row)}
                                data-help="承認を取り消して差戻しの状態に戻します。本人が勤怠を修正して再申請できるようになります（人事・システム管理者のみ）。"
                                className="text-orange-700 hover:underline"
                              >
                                承認取消
                              </button>
                            )}
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="mt-2 text-xs text-gray-600">
                {closing.total === 0 ? '対象の社員がいません。' : '全員が承認済です。給与計算を実行できます。'}
              </p>
            )}
            {closing.unapproved_count > 0 && (
              <p className="mt-2 text-xs text-gray-500">
                未承認の社員は給与計算されません。本人に出退勤管理での「締め申請」を、上司に「締め承認」を依頼してください。
              </p>
            )}
          </div>
        )}

        {/* 計算できなかったとき（全員が未承認など） */}
        {calcError && (
          <p className="mt-4 text-sm text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2 flex items-start gap-2">
            <AlertTriangle size={16} className="mt-0.5 flex-shrink-0" />
            {calcError}
          </p>
        )}

        {/* 未承認のため計算されなかった社員 */}
        {skipped.length > 0 && (
          <div className="mt-4 text-sm text-orange-900 bg-orange-50 border border-orange-200 rounded-lg px-3 py-2">
            <p className="font-medium flex items-center gap-1.5">
              <AlertTriangle size={15} />
              勤怠が未承認のため、{skipped.length}人は計算されませんでした
            </p>
            <ul className="mt-1 text-xs grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-0.5">
              {skipped.map((s) => (
                <li key={s.employee_id}>
                  [{s.employee_number}] {s.full_name} … {s.status_label}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* 計算結果 */}
        {calcResult && (
          <div className="mt-5 border-t border-gray-100 pt-4">
            <p className="text-sm font-medium text-gray-700 mb-3">
              計算完了 — {calcResult.length}件
            </p>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-xs text-gray-400 border-b border-gray-100">
                    <th className="text-left py-2 pr-4 font-medium">社員番号</th>
                    <th className="text-left py-2 pr-4 font-medium">対象月</th>
                    <th className="text-right py-2 font-medium">手取額</th>
                  </tr>
                </thead>
                <tbody>
                  {calcResult.map((r, i) => (
                    <tr key={i} className="border-b border-gray-50">
                      <td className="py-2 pr-4 text-gray-700">{r.employee_number ?? '—'}</td>
                      <td className="py-2 pr-4 text-gray-500">{r.year}年{r.month}月</td>
                      <td className="py-2 text-right font-medium text-gray-800">
                        ¥{Number(r.net_salary ?? 0).toLocaleString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </section>

      {/* ===== CSV一括登録 ===== */}
      <section className="bg-white rounded-xl border border-gray-200 p-6 mb-6">
        <h2 className="font-semibold text-gray-700 mb-4 flex items-center gap-2">
          <Upload size={16} className="text-blue-600" /> CSV一括登録
        </h2>
        <p className="text-xs text-gray-400 mb-4">
          CSVファイルで給与明細を一括登録・更新します。同一社員・年月の明細は上書きされます。
        </p>
        <div className="flex flex-wrap gap-3 items-center">
          <button
            onClick={downloadTemplate}
            data-help="一括登録に使う CSV のひな形（テンプレート）をダウンロードします。"
            className="flex items-center gap-2 px-4 py-2 border border-gray-300 rounded-lg text-sm text-gray-600 hover:bg-gray-50"
          >
            <Download size={15} /> テンプレートCSVダウンロード
          </button>
          <label data-help="CSV ファイルを選ぶと、給与明細をまとめて登録・更新します。同じ社員・年月の明細は上書きされます。" className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium cursor-pointer transition-colors ${
            uploading
              ? 'bg-gray-300 text-gray-500 cursor-not-allowed'
              : 'bg-blue-600 hover:bg-blue-700 text-white'
          }`}>
            <Upload size={15} />
            {uploading ? 'アップロード中...' : 'CSVをアップロード'}
            <input
              ref={fileRef}
              type="file"
              accept=".csv"
              className="hidden"
              disabled={uploading}
              onChange={uploadCsv}
            />
          </label>
        </div>
        {uploadResult && (
          <div className="mt-4 p-4 bg-gray-50 rounded-lg text-sm">
            <p className="font-medium text-gray-800">
              登録: {uploadResult.created}件　更新: {uploadResult.updated}件
              {uploadResult.errors > 0 && (
                <span className="text-red-600 ml-2">エラー: {uploadResult.errors}件</span>
              )}
            </p>
            {uploadResult.error_details?.length > 0 && (
              <ul className="mt-2 space-y-1">
                {uploadResult.error_details.map((e: any, i: number) => (
                  <li key={i} className="text-red-600 text-xs">{e.row}行目: {e.error}</li>
                ))}
              </ul>
            )}
          </div>
        )}
      </section>

      {/* ===== テンプレートの列説明 ===== */}
      <section className="bg-white rounded-xl border border-gray-200 p-6">
        <h2 className="font-semibold text-gray-700 mb-4">CSVテンプレート 列の説明</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-gray-400 border-b border-gray-100">
                <th className="text-left py-2 pr-4 font-medium">列名</th>
                <th className="text-left py-2 pr-4 font-medium">必須</th>
                <th className="text-left py-2 font-medium">説明</th>
              </tr>
            </thead>
            <tbody>
              {[
                ['社員番号', '○', '登録済みの社員番号'],
                ['年', '○', '例: 2026'],
                ['月', '○', '例: 4'],
                ['基本給', '○', '金額（円）'],
                ['技術手当〜時間外手当', '—', '各手当（円、省略時は0）'],
                ['健康保険料〜住民税', '—', '各控除（円、省略時は0）'],
                ['出勤日数・欠勤日数・有給取得日数', '—', '日数（省略時は0）'],
                ['締め日・支給日', '—', 'YYYY/MM/DD 形式（例: 2026/04/15）'],
                ['備考', '—', '任意テキスト'],
              ].map(([col, req, desc]) => (
                <tr key={col} className="border-b border-gray-50">
                  <td className="py-1.5 pr-4 font-mono text-gray-700">{col}</td>
                  <td className="py-1.5 pr-4 text-center">
                    {req === '○'
                      ? <span className="text-red-500 font-medium">○</span>
                      : <span className="text-gray-300">—</span>}
                  </td>
                  <td className="py-1.5 text-gray-500">{desc}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  )
}
