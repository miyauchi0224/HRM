'use client'
/**
 * 技術者検索（管理職以上向け）。
 *
 * 業務に配置する技術者（特定の資格を持つ社員）を探すための画面。
 * 資格名は部分一致で、「技術士 RCCM」のように複数入れると
 * AND 検索（すべての資格を持つ社員だけ）になる。
 */
import { useState } from 'react'
import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { Search, Download, Users } from 'lucide-react'
import api from '@/lib/api'

const BASE = '/api/v1/skills/engineer-search'

// ===== 型定義（API の戻り値の形） =====
export type ExpiryStatus = 'none' | 'valid' | 'expiring' | 'expired'

interface EngineerSkill {
  id: string
  skill_name: string
  category: string
  category_display: string
  level: string
  organizer: string
  certified_date: string | null
  expiry_date: string | null
  expiry_status: ExpiryStatus
  matched: boolean          // 検索条件に一致した資格かどうか
}

interface Engineer {
  employee_id: string
  employee_number: string
  employee_name: string
  department: string
  position: string
  matched_count: number
  skills: EngineerSkill[]
}

interface SearchResult {
  count: number
  results: Engineer[]
}

/** 検索条件（フォームの入力内容） */
interface Conditions {
  skillName: string
  category: string
  level: string
  department: string
  validOnly: boolean
}

const EMPTY: Conditions = { skillName: '', category: '', level: '', department: '', validOnly: true }

/** 条件を URL のクエリ文字列（?a=1&b=2 の形）にする。空の条件は送らない */
function toQuery(c: Conditions): string {
  const params = new URLSearchParams()
  if (c.skillName.trim()) params.set('skill_name', c.skillName.trim())
  if (c.category) params.set('category', c.category)
  if (c.level.trim()) params.set('level', c.level.trim())
  if (c.department.trim()) params.set('department', c.department.trim())
  if (c.validOnly) params.set('valid_only', 'true')
  return params.toString()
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

export default function EngineerSearchPanel({ categories }: { categories: { value: string; label: string }[] }) {
  // form = 入力中の条件、applied = 「検索」を押して確定した条件（null はまだ検索していない）
  const [form, setForm] = useState<Conditions>(EMPTY)
  const [applied, setApplied] = useState<Conditions | null>(null)
  const query = applied ? toQuery(applied) : ''

  const { data, isFetching, isError } = useQuery<SearchResult>({
    queryKey: ['engineer-search', query],
    queryFn: () => api.get(`${BASE}/?${query}`).then((r) => r.data),
    enabled: applied !== null,           // 「検索」を押すまでは通信しない
    placeholderData: keepPreviousData,   // 再検索の間も前の結果を残す（ちらつき防止）
  })

  const set = <K extends keyof Conditions>(key: K, value: Conditions[K]) =>
    setForm((f) => ({ ...f, [key]: value }))

  return (
    <div>
      {/* ===== 検索条件 ===== */}
      <form
        onSubmit={(e) => { e.preventDefault(); setApplied({ ...form }) }}
        className="bg-white rounded-xl border border-gray-200 p-4 mb-5"
      >
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3">
          <div className="md:col-span-2">
            <label htmlFor="es-name" className="text-sm font-medium text-gray-700 block mb-1">
              資格名 <span className="text-xs font-normal text-gray-400">（部分一致。空白やカンマで区切ると「すべて持つ人」を検索）</span>
            </label>
            <input id="es-name" value={form.skillName} onChange={(e) => set('skillName', e.target.value)}
              placeholder="例: 技術士 RCCM"
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
          </div>
          <div>
            <label htmlFor="es-category" className="text-sm font-medium text-gray-700 block mb-1">カテゴリ</label>
            <select id="es-category" value={form.category} onChange={(e) => set('category', e.target.value)}
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm bg-white">
              <option value="">すべて</option>
              {categories.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="es-level" className="text-sm font-medium text-gray-700 block mb-1">レベル</label>
            <input id="es-level" value={form.level} onChange={(e) => set('level', e.target.value)}
              placeholder="例: 1級"
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
          </div>
          <div>
            <label htmlFor="es-dept" className="text-sm font-medium text-gray-700 block mb-1">部署</label>
            <input id="es-dept" value={form.department} onChange={(e) => set('department', e.target.value)}
              placeholder="例: 道路"
              className="w-full px-3 py-2 border border-gray-300 rounded-lg text-sm" />
          </div>
          <label className="flex items-center gap-2 text-sm text-gray-700 md:col-span-2 xl:col-span-1 xl:pt-7"
            data-help="チェックすると、有効期限が切れた資格は「持っていない」ものとして検索します。">
            <input type="checkbox" checked={form.validOnly} onChange={(e) => set('validOnly', e.target.checked)} />
            有効な資格のみ（期限切れを除く）
          </label>
        </div>

        <div className="flex flex-wrap gap-2 mt-4">
          <button type="submit" data-help="入力した条件で技術者（社員）を検索します。"
            className="flex items-center gap-1.5 bg-blue-600 hover:bg-blue-700 text-white text-sm font-medium px-4 py-2 rounded-lg">
            <Search size={15} /> 検索
          </button>
          <button type="button" onClick={() => { setForm(EMPTY); setApplied(null) }}
            className="px-4 py-2 border border-gray-300 rounded-lg text-sm text-gray-600 hover:bg-gray-50">
            条件をクリア
          </button>
          {applied && (data?.count ?? 0) > 0 && (
            <button type="button"
              onClick={() => downloadFile(`${BASE}/export/?${query}`, 'engineer_search.csv')}
              data-help="検索結果を CSV ファイルでダウンロードします（Excel で開けます）。1行が1つの資格です。"
              className="flex items-center gap-1.5 ml-auto px-3 py-2 text-xs font-medium border border-gray-300 rounded-lg text-gray-700 bg-white hover:bg-gray-50">
              <Download size={14} /> CSV
            </button>
          )}
        </div>
      </form>

      {/* ===== 検索結果 ===== */}
      {applied === null ? (
        <div className="bg-white rounded-xl border border-dashed border-gray-300 p-12 text-center">
          <Users size={32} className="mx-auto text-gray-300 mb-3" />
          <p className="text-gray-400 text-sm">条件を入力して「検索」を押してください</p>
        </div>
      ) : isError ? (
        <p className="text-red-500 text-sm">検索に失敗しました</p>
      ) : !data ? (
        <p className="text-gray-400 text-sm">検索中...</p>
      ) : data.count === 0 ? (
        <div className="bg-white rounded-xl border border-dashed border-gray-300 p-12 text-center">
          <p className="text-gray-400 text-sm">条件に合う社員が見つかりませんでした</p>
        </div>
      ) : (
        <div className={isFetching ? 'opacity-60' : ''}>
          <p className="text-sm text-gray-600 mb-3">
            <span className="font-bold text-gray-800">{data.count}</span> 名が見つかりました
          </p>
          <div className="space-y-3">
            {data.results.map((emp) => (
              <div key={emp.employee_id} className="bg-white rounded-xl border border-gray-200 p-4">
                <div className="flex items-baseline gap-3 flex-wrap mb-3">
                  <p className="font-semibold text-gray-800">{emp.employee_name}</p>
                  <p className="text-xs text-gray-400">{emp.employee_number}</p>
                  <p className="text-xs text-gray-500">{emp.department}　{emp.position}</p>
                </div>
                {/* 保有資格。条件に一致した資格は青い枠＋「一致」の文字で強調する */}
                <ul className="flex flex-wrap gap-2">
                  {emp.skills.map((s) => (
                    <li key={s.id}
                      className={`text-xs rounded-lg border px-2.5 py-1.5 ${
                        s.matched ? 'border-blue-300 bg-blue-50' : 'border-gray-200 bg-gray-50'
                      }`}>
                      <span className={`font-medium ${s.matched ? 'text-blue-800' : 'text-gray-600'}`}>{s.skill_name}</span>
                      {s.level && <span className="text-gray-500 ml-1.5">{s.level}</span>}
                      {s.matched && <span className="ml-1.5 text-blue-600">一致</span>}
                      {s.expiry_status === 'expired' && (
                        <span className="ml-1.5 px-1.5 py-0.5 rounded-full font-bold bg-red-100 text-red-700">期限切れ</span>
                      )}
                      {s.expiry_status === 'expiring' && (
                        <span className="ml-1.5 px-1.5 py-0.5 rounded-full font-medium bg-yellow-100 text-yellow-700">まもなく期限</span>
                      )}
                      {s.expiry_date && <span className="text-gray-400 ml-1.5">〜{s.expiry_date}</span>}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
