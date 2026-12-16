import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import api from '@/lib/api'

/** 社員選択・入力補完に使う社員の項目（一覧 API の戻り値） */
export interface EmployeeOption {
  id: string
  employee_number: string
  last_name: string
  first_name: string
  last_name_kana?: string
  first_name_kana?: string
  full_name: string
  department: string
  position: string
  is_active: boolean
  avatar_url?: string | null
  user?: { id: string; email: string }
}

const PAGE_SIZE = 100

/** 役職の選択肢（新規登録の選択肢・発令の入力補完で共通） */
export const POSITION_OPTIONS = [
  '社員', '主任', '係長', '次長', '課長', '部長', '取締役', '副社長', '社長',
]

/**
 * 社員一覧をすべてのページから取得する。
 * 一覧 API は 1 ページ 20 件なので、ページ指定なしで呼ぶと 21 人目以降が取れない。
 *
 * forProject=true: 顧客ロールを含む全社員（プロジェクト管理者・代理人などの選択用）
 * forProject=false: 通常の一覧（管理職未満は自分だけ）
 */
export async function fetchAllEmployees(forProject: boolean): Promise<EmployeeOption[]> {
  const all: EmployeeOption[] = []
  for (let page = 1; page <= 50; page++) {
    const params: Record<string, string | number> = { page, page_size: PAGE_SIZE }
    if (forProject) params.for_project = 'true'
    const { data } = await api.get('/api/v1/employees/', { params })
    const rows: EmployeeOption[] = data.results ?? data
    all.push(...rows)
    if (!data.next || rows.length < PAGE_SIZE) break
  }
  return all
}

export function employeeOptionsKey(forProject: boolean) {
  return ['employee-options', forProject ? 'all' : 'visible'] as const
}

/**
 * 社員選択用の一覧（全件）。画面間でキャッシュを共有する。
 * includeRetired=false（既定）のときは退職者を除く。
 */
export function useEmployeeOptions(
  { forProject = false, includeRetired = false, enabled = true }:
  { forProject?: boolean; includeRetired?: boolean; enabled?: boolean } = {},
) {
  const q = useQuery({
    queryKey: employeeOptionsKey(forProject),
    queryFn: () => fetchAllEmployees(forProject),
    enabled,
  })
  const data = useMemo(
    () => (q.data ?? []).filter((e) => includeRetired || e.is_active !== false),
    [q.data, includeRetired],
  )
  return { ...q, data }
}

/** 登録済みの部署名・役職名（重複なし・件数の多い順）。部署や役職の入力補完に使う */
export function useOrgVocabulary() {
  const { data } = useEmployeeOptions({ forProject: true })
  return useMemo(() => {
    const count = (key: 'department' | 'position') => {
      const m = new Map<string, number>()
      data.forEach((e) => { const v = e[key]?.trim(); if (v) m.set(v, (m.get(v) ?? 0) + 1) })
      return [...m.entries()].sort((a, b) => b[1] - a[1]).map(([v, n]) => ({ value: v, hint: `${n}名` }))
    }
    return { departments: count('department'), positions: count('position') }
  }, [data])
}

/** 検索対象にする項目 */
export function employeeSearchFields(e: EmployeeOption) {
  return [
    e.full_name,
    `${e.last_name_kana ?? ''}${e.first_name_kana ?? ''}`,
    e.employee_number,
    e.department,
    e.position,
    e.user?.email,
  ]
}
