'use client'
import { useState, useRef } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { useAuthStore } from '@/lib/store'
import { Receipt, Plus, X, Upload, Download, Paperclip, Image as ImageIcon, File, Sparkles } from 'lucide-react'

interface AccountItem { id: string; code: string; name: string; category: string }

interface AttachmentItem {
  id: string
  file: string
  file_name: string
  file_size: number
  content_type: string
  uploaded_at: string
}

interface ExpenseRequest {
  id: string
  expense_date: string
  account_item: string        // 勘定科目の ID
  account_item_name: string   // 勘定科目の名前（API が返す表示用の項目）
  amount: number
  description: string
  status: 'pending' | 'approved' | 'rejected' | 'cancelled'
  created_at: string
  attachments: AttachmentItem[]
}

const STATUS_CONFIG: Record<string, { label: string; color: string }> = {
  pending:   { label: '申請中', color: 'bg-yellow-100 text-yellow-700' },
  approved:  { label: '承認済', color: 'bg-green-100 text-green-700' },
  rejected:  { label: '却下',   color: 'bg-red-100 text-red-600' },
  cancelled: { label: '取消',   color: 'bg-gray-100 text-gray-500' },
}

const ACCOUNTING_ROLES = ['hr', 'accounting', 'admin']

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes}B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)}KB`
  return `${(bytes / 1024 / 1024).toFixed(1)}MB`
}

export default function ExpensePage() {
  const user         = useAuthStore((s) => s.user)
  const isAccounting = ACCOUNTING_ROLES.includes(user?.role ?? '')
  const [showNew, setShowNew]           = useState(false)
  const [uploading, setUploading]       = useState(false)
  const [uploadResult, setUploadResult] = useState<any>(null)
  const [expandedId, setExpandedId]     = useState<string | null>(null)
  const [attachUploading, setAttachUploading] = useState<string | null>(null)
  const fileRef    = useRef<HTMLInputElement>(null)
  const attachRefs = useRef<Record<string, HTMLInputElement | null>>({})
  const qc = useQueryClient()

  const { data: requests = [], isLoading } = useQuery<ExpenseRequest[]>({
    queryKey: ['expense-requests'],
    queryFn: () => api.get('/api/v1/expense/requests/').then((r) => r.data.results ?? r.data),
  })

  const cancelMut = useMutation({
    mutationFn: (id: string) => api.patch(`/api/v1/expense/requests/${id}/`, { status: 'cancelled' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['expense-requests'] }),
  })

  const deleteAttachMut = useMutation({
    mutationFn: ({ reqId, attachId }: { reqId: string; attachId: string }) =>
      api.delete(`/api/v1/expense/requests/${reqId}/attachments/${attachId}/`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['expense-requests'] }),
  })

  const totalPending  = requests.filter((r) => r.status === 'pending').reduce((s, r) => s + r.amount, 0)
  const totalApproved = requests.filter((r) => r.status === 'approved').reduce((s, r) => s + r.amount, 0)

  const downloadTemplate = async () => {
    const res = await api.get('/api/v1/expense/requests/template-csv/', { responseType: 'blob' })
    const a = document.createElement('a')
    a.href = window.URL.createObjectURL(new Blob([res.data]))
    a.download = 'expense_upload_template.csv'
    a.click()
  }

  const uploadCsv = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setUploading(true)
    setUploadResult(null)
    try {
      const form = new FormData()
      form.append('file', file)
      const res = await api.post('/api/v1/expense/requests/import-csv/', form)
      setUploadResult(res.data)
      qc.invalidateQueries({ queryKey: ['expense-requests'] })
    } catch {
      alert('アップロードに失敗しました')
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const uploadAttachment = async (reqId: string, e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setAttachUploading(reqId)
    try {
      const form = new FormData()
      form.append('file', file)
      await api.post(`/api/v1/expense/requests/${reqId}/attachments/`, form)
      qc.invalidateQueries({ queryKey: ['expense-requests'] })
    } catch {
      alert('ファイルのアップロードに失敗しました')
    } finally {
      setAttachUploading(null)
      const ref = attachRefs.current[reqId]
      if (ref) ref.value = ''
    }
  }

  const downloadAttachment = async (reqId: string, attachId: string, fileName: string) => {
    const res = await api.get(
      `/api/v1/expense/requests/${reqId}/attachments/${attachId}/download/`,
      { responseType: 'blob' }
    )
    const a = document.createElement('a')
    a.href = window.URL.createObjectURL(new Blob([res.data]))
    a.download = fileName
    a.click()
  }

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <h1 className="text-2xl font-bold text-gray-800 flex items-center gap-2">
          <Receipt size={22} /> 経費申請
        </h1>
        <button
          onClick={() => setShowNew(true)}
          data-help="経費の発生日・勘定科目・金額を入力する申請画面を開きます。"
          className="flex items-center gap-2 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium px-4 py-2 rounded-lg"
        >
          <Plus size={16} /> 申請する
        </button>
      </div>

      {/* 一括登録セクション（経理・人事・管理者のみ）*/}
      {isAccounting && (
        <div className="bg-white rounded-xl border border-gray-200 p-5 mb-6">
          <h2 className="font-semibold text-gray-700 mb-3 flex items-center gap-2">
            <Upload size={16} /> 経費申請 一括登録
          </h2>
          <div className="flex flex-wrap gap-3 items-center">
            <button
              onClick={downloadTemplate}
              data-help="一括登録に使う CSV のひな形（テンプレート）をダウンロードします。"
              className="flex items-center gap-2 px-4 py-2 border border-gray-300 rounded-lg text-sm text-gray-600 hover:bg-gray-50"
            >
              <Download size={15} /> テンプレートCSVダウンロード
            </button>
            <label data-help="CSV ファイルを選ぶと、経費申請をまとめて登録します。選択後すぐに実行されます。" className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium cursor-pointer transition-colors ${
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
              <p className="font-medium text-gray-800 mb-1">
                登録: {uploadResult.created}件
                {uploadResult.errors > 0 && (
                  <span className="text-red-600 ml-2">エラー: {uploadResult.errors}件</span>
                )}
              </p>
              {uploadResult.error_details?.length > 0 && (
                <ul className="mt-2 space-y-1">
                  {uploadResult.error_details.map((e: any, i: number) => (
                    <li key={i} className="text-red-600 text-xs">
                      {e.row}行目: {e.error}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      )}

      {/* サマリー */}
      <div className="grid grid-cols-2 gap-4 mb-6">
        <div className="bg-white rounded-xl border border-gray-200 p-4">
          <p className="text-xs text-gray-400 mb-1">申請中合計</p>
          <p className="text-xl font-bold text-yellow-600">¥{totalPending.toLocaleString()}</p>
        </div>
        <div className="bg-white rounded-xl border border-gray-200 p-4">
          <p className="text-xs text-gray-400 mb-1">承認済合計</p>
          <p className="text-xl font-bold text-green-600">¥{totalApproved.toLocaleString()}</p>
        </div>
      </div>

      {/* 申請一覧 */}
      <div className="bg-white rounded-xl border border-gray-200 overflow-hidden">
        <div className="px-5 py-4 border-b border-gray-100">
          <h2 className="font-semibold text-gray-700">申請履歴</h2>
        </div>
        {isLoading ? (
          <p className="text-center text-gray-400 text-sm py-10">読み込み中...</p>
        ) : requests.length === 0 ? (
          <p className="text-center text-gray-400 text-sm py-10">申請履歴がありません</p>
        ) : (
          <div className="divide-y divide-gray-50">
            {requests.map((req) => {
              const st = STATUS_CONFIG[req.status]
              const isExpanded = expandedId === req.id
              return (
                <div key={req.id}>
                  {/* メイン行 */}
                  <div className="flex items-center gap-2 px-5 py-3 hover:bg-gray-50">
                    <div className="flex-1 grid grid-cols-5 gap-2 text-sm">
                      <span className="text-gray-600">{req.expense_date}</span>
                      <span className="text-gray-700">{req.account_item_name ?? '—'}</span>
                      <span className="font-medium text-gray-800">¥{req.amount.toLocaleString()}</span>
                      <span className="text-gray-500 truncate">{req.description || '—'}</span>
                      <span>
                        <span className={`text-xs px-2.5 py-1 rounded-full font-medium ${st.color}`}>
                          {st.label}
                        </span>
                      </span>
                    </div>
                    {/* 添付ファイルボタン */}
                    <div className="flex items-center gap-2 shrink-0">
                      {req.attachments?.length > 0 && (
                        <button
                          onClick={() => setExpandedId(isExpanded ? null : req.id)}
                          data-help="この申請の添付ファイルの一覧を開いたり閉じたりします。"
                          className="flex items-center gap-1 text-xs text-blue-600 hover:text-blue-800"
                        >
                          <Paperclip size={13} />
                          {req.attachments.length}件
                        </button>
                      )}
                      <label data-help="ファイルを選ぶと、この申請の添付ファイルとしてアップロードします。選択後すぐに実行されます。" className={`flex items-center gap-1 text-xs px-2 py-1 rounded border cursor-pointer transition-colors ${
                        attachUploading === req.id
                          ? 'border-gray-200 text-gray-400 cursor-not-allowed'
                          : 'border-gray-300 text-gray-500 hover:bg-gray-50'
                      }`}>
                        <Paperclip size={12} />
                        {attachUploading === req.id ? '...' : '添付'}
                        <input
                          type="file"
                          className="hidden"
                          disabled={attachUploading === req.id}
                          ref={(el) => { attachRefs.current[req.id] = el }}
                          onChange={(e) => uploadAttachment(req.id, e)}
                        />
                      </label>
                      {req.status === 'pending' && (
                        <button
                          onClick={() => confirm('取り消しますか？') && cancelMut.mutate(req.id)}
                          data-help="この経費申請を取り消します（確認メッセージが表示されます）。申請中のものだけ取り消せます。"
                          className="text-xs text-gray-400 hover:text-red-500 flex items-center gap-1"
                        >
                          <X size={12} /> 取消
                        </button>
                      )}
                    </div>
                  </div>

                  {/* 添付ファイル展開エリア */}
                  {isExpanded && req.attachments?.length > 0 && (
                    <div className="bg-gray-50 px-8 py-3 border-t border-gray-100">
                      <p className="text-xs font-medium text-gray-500 mb-2">添付ファイル</p>
                      <div className="flex flex-wrap gap-3">
                        {req.attachments.map((att) => {
                          const isImage = att.content_type.startsWith('image/')
                          return (
                            <div key={att.id}
                              className="flex items-center gap-2 bg-white border border-gray-200 rounded-lg px-3 py-2 text-xs">
                              {isImage ? (
                                <ImageIcon size={14} className="text-blue-400 shrink-0" />
                              ) : (
                                <File size={14} className="text-gray-400 shrink-0" />
                              )}
                              <span className="text-gray-700 max-w-[160px] truncate">{att.file_name}</span>
                              <span className="text-gray-400">{formatFileSize(att.file_size)}</span>
                              <button
                                onClick={() => downloadAttachment(req.id, att.id, att.file_name)}
                                className="text-blue-500 hover:text-blue-700 ml-1"
                                aria-label="ダウンロード"
                                data-help="この添付ファイルをダウンロードします。"
                              >
                                <Download size={13} />
                              </button>
                              <button
                                onClick={() => confirm('削除しますか？') && deleteAttachMut.mutate({ reqId: req.id, attachId: att.id })}
                                className="text-gray-300 hover:text-red-400 ml-1"
                                aria-label="削除"
                                data-help="この添付ファイルを削除します（確認メッセージが表示されます）。"
                              >
                                <X size={12} />
                              </button>
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </div>

      {showNew && (
        <NewExpenseModal
          onClose={() => setShowNew(false)}
          onSaved={() => { setShowNew(false); qc.invalidateQueries({ queryKey: ['expense-requests'] }) }}
        />
      )}
    </div>
  )
}

// ===== 領収書の AI 読み取り結果（POST /api/v1/expense/receipt-read/ の応答）=====
interface ReceiptReadResult {
  is_ai_generated: boolean
  fields: {
    expense_date: string | null
    amount: number | null
    vendor: string | null
    summary: string | null
    expense_type: string | null
    account_item: { id: string; code: string; name: string } | null
    invoice_number: string | null
  }
  description: string
  unreadable: { field: string; label: string }[]
  confidence: 'high' | 'medium' | 'low'
  warnings: string[]
}

// フォームの項目を表すキー（AI が入力した項目に印を付けるために使う）
type FormField = 'date' | 'account' | 'expenseType' | 'amount' | 'desc'

const CONFIDENCE_LABEL: Record<string, string> = { high: '高', medium: '中', low: '低' }
const RECEIPT_ACCEPT = 'image/jpeg,image/png,image/webp,application/pdf'
const RECEIPT_MAX_BYTES = 5 * 1024 * 1024  // AI 読み取りの上限（サーバー側と同じ 5MB）

/** AI が入力した項目に付ける小さな印 */
function AiBadge() {
  return (
    <span className="ml-2 inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded bg-purple-100 text-purple-700 align-middle">
      <Sparkles size={10} /> AI入力・要確認
    </span>
  )
}

function NewExpenseModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const today = new Date().toISOString().slice(0, 10)
  const [date, setDate]         = useState(today)
  const [accountId, setAccount] = useState('')
  const [expenseType, setExpenseType] = useState('general')
  const [paymentType, setPaymentType] = useState('reimbursement')
  const [amount, setAmount]     = useState('')
  const [desc, setDesc]         = useState('')
  const [saving, setSaving]     = useState(false)

  // ── 領収書の AI 読み取り用の状態 ──
  const [receiptFile, setReceiptFile] = useState<File | null>(null)   // 選択中の領収書（申請時に添付にも使う）
  const [reading, setReading]         = useState(false)               // 読み取り中かどうか
  const [readError, setReadError]     = useState('')                  // 読み取り失敗時のメッセージ
  const [aiResult, setAiResult]       = useState<ReceiptReadResult | null>(null)
  const [aiFields, setAiFields]       = useState<Set<FormField>>(new Set())  // AI が入力した項目
  const [touched, setTouched]         = useState<Set<FormField>>(new Set())  // ユーザーが手で触った項目

  const { data: items = [] } = useQuery<AccountItem[]>({
    queryKey: ['account-items'],
    queryFn: () => api.get('/api/v1/expense/account-items/').then((r) => r.data.results ?? r.data),
  })

  // ユーザーが項目を手で編集したとき: 「AI入力」の印を外し、「入力済み」として覚える
  const markEdited = (field: FormField) => {
    setAiFields((prev) => { const next = new Set(prev); next.delete(field); return next })
    setTouched((prev) => new Set(prev).add(field))
  }

  const selectReceipt = (e: React.ChangeEvent<HTMLInputElement>) => {
    setReceiptFile(e.target.files?.[0] ?? null)
    setReadError('')
    setAiResult(null)
  }

  // 読み取り結果をフォームに反映する。入力済みの項目を上書きする前に必ず確認する
  const applyResult = (data: ReceiptReadResult) => {
    const f = data.fields
    const candidates: {
      field: FormField; label: string; value: string | null; entered: boolean; current: string
      apply: (v: string) => void
    }[] = [
      { field: 'date', label: '経費発生日', value: f.expense_date,
        entered: touched.has('date'), current: date, apply: setDate },
      { field: 'account', label: '勘定科目', value: f.account_item?.id ?? null,
        entered: accountId !== '', current: accountId, apply: setAccount },
      { field: 'expenseType', label: '経費種別', value: f.expense_type,
        entered: touched.has('expenseType'), current: expenseType, apply: setExpenseType },
      { field: 'amount', label: '金額', value: f.amount != null ? String(f.amount) : null,
        entered: amount !== '', current: amount, apply: setAmount },
      { field: 'desc', label: '説明・用途', value: data.description || null,
        entered: desc.trim() !== '', current: desc, apply: setDesc },
    ]

    // 「ユーザーが入力済み」かつ「AI の値と違う」項目 = 上書きになる項目
    const conflicts = candidates.filter((c) => c.value !== null && c.entered && c.current !== c.value)
    const overwrite = conflicts.length === 0 || confirm(
      `入力済みの項目があります: ${conflicts.map((c) => c.label).join('、')}\n` +
      'AI の読み取り結果で上書きしますか？\n（キャンセルを押すと、未入力の項目だけに反映します）'
    )

    const filled = new Set(aiFields)
    for (const c of candidates) {
      if (c.value === null) continue                 // 読み取れなかった項目は触らない
      if (c.entered && !overwrite && c.current !== c.value) continue
      c.apply(c.value)
      filled.add(c.field)
    }
    setAiFields(filled)
  }

  const readReceipt = async () => {
    if (!receiptFile) return
    if (receiptFile.size > RECEIPT_MAX_BYTES) {
      setReadError('ファイルが大きすぎます（AI 読み取りは 5MB まで）。画像を縮小するか、手入力してください。')
      return
    }
    setReading(true)
    setReadError('')
    try {
      const form = new FormData()
      form.append('file', receiptFile)
      const res = await api.post<ReceiptReadResult>('/api/v1/expense/receipt-read/', form)
      setAiResult(res.data)
      applyResult(res.data)
    } catch (e: any) {
      setAiResult(null)
      setReadError(e.response?.data?.error ?? '領収書の読み取りに失敗しました。手入力するか、もう一度お試しください。')
    } finally {
      setReading(false)
    }
  }

  const save = async () => {
    setSaving(true)
    try {
      const res = await api.post('/api/v1/expense/requests/', {
        expense_date: date,
        account_item: accountId,
        expense_type: expenseType,
        payment_type: paymentType,
        amount: Number(amount),
        description: desc,
      })
      // 領収書を選んでいれば、そのまま申請の添付ファイルとして登録する（既存の添付 API を利用）
      if (receiptFile) {
        try {
          const form = new FormData()
          form.append('file', receiptFile)
          await api.post(`/api/v1/expense/requests/${res.data.id}/attachments/`, form)
        } catch {
          alert('申請は登録されましたが、領収書の添付に失敗しました。申請履歴の「添付」から付け直してください。')
        }
      }
      onSaved()
    } catch (e: any) {
      alert(e.response?.data?.error ?? '申請に失敗しました。入力内容を確認してください。')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 bg-black/40 flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-2xl shadow-xl w-full max-w-md max-h-[90vh] flex flex-col">
        <div className="flex items-center justify-between p-6 border-b border-gray-100">
          <h2 className="font-bold text-gray-800">経費申請</h2>
          <button onClick={onClose} className="text-gray-400 hover:text-gray-600 text-xl">×</button>
        </div>
        <div className="p-6 space-y-4 overflow-y-auto">
          {/* 領収書の選択と AI 読み取り */}
          <div className="bg-gray-50 border border-gray-200 rounded-lg p-3 space-y-2">
            <label className="text-sm font-medium text-gray-700 block">領収書（画像または PDF・任意）</label>
            <input type="file" accept={RECEIPT_ACCEPT} onChange={selectReceipt} disabled={reading}
              className="block w-full text-xs text-gray-600 file:mr-3 file:px-3 file:py-1.5 file:rounded-lg file:border file:border-gray-300 file:bg-white file:text-xs file:text-gray-700" />
            {receiptFile && (
              <p className="text-xs text-gray-500 flex items-center gap-1">
                <Paperclip size={12} /> {receiptFile.name}（{formatFileSize(receiptFile.size)}）は申請時に添付されます
              </p>
            )}
            <button type="button" onClick={readReceipt} disabled={!receiptFile || reading}
              data-help="選んだ領収書を AI が読み取り、日付・金額・勘定科目などの候補を下の入力欄に入れます。内容は必ず確認してください。設定画面で登録した自分の API キーを使います。"
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-purple-600 hover:bg-purple-700 disabled:bg-gray-300 text-white">
              {reading
                ? <><span className="animate-spin inline-block">⟳</span> 読み取り中...（数十秒かかることがあります）</>
                : <><Sparkles size={13} /> 領収書から読み取る</>}
            </button>
            {readError && (
              <p role="alert" className="text-xs text-red-600 bg-red-50 border border-red-200 rounded px-2 py-1.5">{readError}</p>
            )}
            {aiResult && (
              <div className="text-xs bg-purple-50 border border-purple-200 rounded px-2 py-2 space-y-1">
                <p className="font-medium text-purple-800 flex items-center gap-1">
                  <Sparkles size={12} /> AI が作成した内容です。必ず確認してください。
                </p>
                <p className="text-gray-600">
                  読み取りの確からしさ: {CONFIDENCE_LABEL[aiResult.confidence] ?? '低'}
                  {aiResult.fields.vendor && <> ／ 支払先: {aiResult.fields.vendor}</>}
                  {aiResult.fields.invoice_number && <> ／ 登録番号: {aiResult.fields.invoice_number}</>}
                </p>
                {aiResult.unreadable.length > 0 && (
                  <p className="text-amber-700">
                    読み取れませんでした（手入力してください）: {aiResult.unreadable.map((u) => u.label).join('、')}
                  </p>
                )}
                {aiResult.warnings.length > 0 && (
                  <ul className="list-disc pl-4 text-amber-700">
                    {aiResult.warnings.map((w, i) => <li key={i}>{w}</li>)}
                  </ul>
                )}
              </div>
            )}
          </div>

          <div>
            <label className="text-sm font-medium text-gray-700 block mb-1">
              経費発生日{aiFields.has('date') && <AiBadge />}
            </label>
            <input type="date" value={date}
              onChange={(e) => { setDate(e.target.value); markEdited('date') }}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-sm font-medium text-gray-700 block mb-1">
                経費種別{aiFields.has('expenseType') && <AiBadge />}
              </label>
              <select value={expenseType}
                onChange={(e) => { setExpenseType(e.target.value); markEdited('expenseType') }}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm">
                <option value="general">一般経費</option>
                <option value="transportation">交通費</option>
              </select>
            </div>
            <div>
              <label className="text-sm font-medium text-gray-700 block mb-1">支払方法</label>
              <select value={paymentType} onChange={(e) => setPaymentType(e.target.value)}
                className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm">
                <option value="reimbursement">立替払い</option>
                <option value="advance">先払い申請</option>
              </select>
            </div>
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 block mb-1">
              勘定科目{aiFields.has('account') && <AiBadge />}
            </label>
            <select value={accountId}
              onChange={(e) => { setAccount(e.target.value); markEdited('account') }}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm">
              <option value="">選択してください</option>
              {items.map((it) => <option key={it.id} value={it.id}>{it.name}</option>)}
            </select>
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 block mb-1">
              金額（円）{aiFields.has('amount') && <AiBadge />}
            </label>
            <input type="number" min={1} value={amount}
              onChange={(e) => { setAmount(e.target.value); markEdited('amount') }}
              placeholder="例: 5000"
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
          </div>
          <div>
            <label className="text-sm font-medium text-gray-700 block mb-1">
              説明・用途{aiFields.has('desc') && <AiBadge />}
            </label>
            <textarea value={desc}
              onChange={(e) => { setDesc(e.target.value); markEdited('desc') }} rows={3}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm resize-none"
              placeholder="例: ○○社との打ち合わせ時の飲食代" />
          </div>
        </div>
        <div className="flex gap-3 px-6 pb-6 pt-2">
          <button onClick={onClose}
            className="flex-1 py-2.5 border border-gray-300 rounded-lg text-sm text-gray-600 hover:bg-gray-50 font-medium">
            キャンセル
          </button>
          <button onClick={save} disabled={saving || reading || !date || !accountId || !amount || !desc.trim()}
            data-help="入力した内容で経費を申請します。発生日・勘定科目・金額・説明が必須です。領収書を選んでいる場合は一緒に添付されます。"
            className="flex-1 py-2.5 bg-blue-600 hover:bg-blue-700 disabled:bg-blue-300 text-white rounded-lg text-sm font-medium">
            {saving ? '申請中...' : '申請する'}
          </button>
        </div>
      </div>
    </div>
  )
}
