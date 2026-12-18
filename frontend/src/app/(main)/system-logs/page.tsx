'use client'
/**
 * システムログ画面（システム管理者専用）
 *
 * 「社員がいつログインしたか」「どんな操作をしたか」を、グラフと表で確認し、CSV / Excel で出力できる。
 *
 *   - 概要           : 主要な数字（KPI）とグラフ
 *   - 社員別         : 社員ごとの最終ログイン・ログイン回数・操作数
 *   - ログイン履歴   : ログイン成功・失敗・ログアウトの記録
 *   - 操作ログ       : 画面で行った操作（API リクエスト単位。閲覧も含む）
 *   - データ変更履歴 : データの作成・更新・削除の記録
 *
 * 画面上部の「期間」は、すべてのタブ（グラフ・表・ダウンロード）に共通で効く。
 */
import { useState } from 'react'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Download, LockKeyhole, ScrollText, Search } from 'lucide-react'
import { clsx } from 'clsx'
import api from '@/lib/api'
import { useAuthStore } from '@/lib/store'
import { CHART_COLORS, ColumnChart, RankedBarChart, TrendLineChart, formatCount } from '@/components/charts'

const BASE = '/api/v1/system-logs'

type Tab = 'overview' | 'users' | 'login' | 'access' | 'audit'
const TABS: { key: Tab; label: string }[] = [
  { key: 'overview', label: '概要' },
  { key: 'users',    label: '社員別' },
  { key: 'login',    label: 'ログイン履歴' },
  { key: 'access',   label: '操作ログ' },
  { key: 'audit',    label: 'データ変更履歴' },
]

// ── 日付の小道具 ──

/** Date → 'YYYY-MM-DD'（パソコンの現地時間で。toISOString は UTC になり日付がずれるので使わない） */
function toDateString(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}
function daysAgo(n: number): string {
  const d = new Date()
  d.setDate(d.getDate() - n)
  return toDateString(d)
}
/** ISO 形式の日時 → '2026/12/18 09:05:12' */
function formatDateTime(iso: string | null): string {
  if (!iso) return '-'
  return new Date(iso).toLocaleString('ja-JP', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
  })
}

const PRESETS = [
  { label: '今日',      days: 0 },
  { label: '直近7日',   days: 6 },
  { label: '直近30日',  days: 29 },
  { label: '直近90日',  days: 89 },
]

type Range = { from: string; to: string }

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

function DownloadButtons({ makeUrl, name }: { makeUrl: (fileType: 'csv' | 'xlsx') => string; name: string }) {
  return (
    <div className="flex gap-2">
      {(['csv', 'xlsx'] as const).map((type) => (
        <button
          key={type}
          type="button"
          onClick={() => downloadFile(makeUrl(type), `${name}.${type}`)}
          className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium border border-gray-300 rounded-lg text-gray-700 bg-white hover:bg-gray-50"
        >
          <Download size={14} /> {type === 'csv' ? 'CSV' : 'Excel'}
        </button>
      ))}
    </div>
  )
}

export default function SystemLogsPage() {
  const user = useAuthStore((s) => s.user)
  const isAdmin = user?.role === 'admin'

  const [tab, setTab] = useState<Tab>('overview')
  const [range, setRange] = useState<Range>({ from: daysAgo(29), to: toDateString(new Date()) })

  // 社員の絞り込みプルダウン用（社員別タブの表にも同じデータを使う）
  const usage = useQuery<{ users: UsageRow[] }>({
    queryKey: ['system-logs', 'users', range],
    queryFn: () => api.get(`${BASE}/users/?date_from=${range.from}&date_to=${range.to}`).then((r) => r.data),
    enabled: isAdmin,
    placeholderData: keepPreviousData,   // 期間を変えて再取得する間も、前の表示を残す（画面のちらつき防止）
  })

  if (!user) return null   // ユーザー情報の読み込み待ち
  if (!isAdmin) {
    return (
      <div className="p-6 flex items-center justify-center min-h-96">
        <div className="text-center text-gray-400">
          <ScrollText size={48} className="mx-auto mb-3 opacity-30" />
          <p>システムログはシステム管理者のみ利用できます</p>
        </div>
      </div>
    )
  }

  const userOptions = (usage.data?.users ?? []).map((u) => ({ value: u.user_id, label: u.full_name }))
  const activePreset = PRESETS.find((p) => range.to === toDateString(new Date()) && range.from === daysAgo(p.days))

  return (
    <div className="p-6 max-w-7xl mx-auto">
      <div className="flex items-center gap-3 mb-5">
        <ScrollText className="text-indigo-600" size={28} />
        <div>
          <h1 className="text-2xl font-bold text-gray-800">システムログ</h1>
          <p className="text-sm text-gray-500">社員のログイン状況と操作内容を確認できます</p>
        </div>
      </div>

      {/* ===== 期間（この下のグラフ・表・ダウンロードすべてに効く） ===== */}
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <span className="text-sm text-gray-600 mr-1">期間</span>
        {PRESETS.map((p) => (
          <button
            key={p.label}
            type="button"
            onClick={() => setRange({ from: daysAgo(p.days), to: toDateString(new Date()) })}
            aria-pressed={activePreset === p}
            className={clsx(
              'px-3 py-1.5 text-xs rounded-lg border',
              activePreset === p
                ? 'bg-indigo-600 border-indigo-600 text-white font-medium'
                : 'bg-white border-gray-300 text-gray-700 hover:bg-gray-50',
            )}
          >
            {p.label}
          </button>
        ))}
        <input
          type="date" aria-label="開始日" value={range.from} max={range.to}
          onChange={(e) => e.target.value && setRange((r) => ({ ...r, from: e.target.value }))}
          className="ml-2 px-2 py-1.5 text-xs border border-gray-300 rounded-lg"
        />
        <span className="text-gray-400 text-xs">〜</span>
        <input
          type="date" aria-label="終了日" value={range.to} min={range.from}
          onChange={(e) => e.target.value && setRange((r) => ({ ...r, to: e.target.value }))}
          className="px-2 py-1.5 text-xs border border-gray-300 rounded-lg"
        />
      </div>

      {/* ===== タブ ===== */}
      <div className="flex gap-1 border-b border-gray-200 mb-5" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={tab === t.key}
            onClick={() => setTab(t.key)}
            className={clsx(
              'px-4 py-2 text-sm border-b-2 -mb-px',
              tab === t.key
                ? 'border-indigo-600 text-indigo-700 font-semibold'
                : 'border-transparent text-gray-500 hover:text-gray-700',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === 'overview' && <OverviewPanel range={range} />}
      {tab === 'users' && <UsersPanel range={range} rows={usage.data?.users ?? []} loading={usage.isLoading} />}
      {tab === 'login' && <LockedAccountsPanel />}
      {tab === 'login' && (
        <LogTable
          key="login" range={range} endpoint="login-logs" name="login_logs" userOptions={userOptions}
          searchPlaceholder="氏名・メールアドレス・IPアドレス"
          filters={[{ param: 'event', label: '種別', options: [
            { value: 'login', label: 'ログイン成功' }, { value: 'failed', label: 'ログイン失敗' }, { value: 'logout', label: 'ログアウト' },
            { value: 'locked', label: 'ロック中の拒否' }, { value: 'unlock', label: 'ロック解除' },
          ] }]}
          columns={[
            { header: '日時', cell: (r) => formatDateTime(r.timestamp), nowrap: true },
            { header: '氏名', cell: (r) => r.user_name || '（不明）' },
            { header: 'メールアドレス', cell: (r) => r.email },
            { header: '種別', cell: (r) => <EventBadge event={r.event} label={r.event_label} /> },
            { header: 'IPアドレス', cell: (r) => r.ip_address ?? '-', nowrap: true },
            { header: 'ブラウザ情報', cell: (r) => <span className="block max-w-xs truncate" title={r.user_agent}>{r.user_agent}</span> },
          ]}
        />
      )}
      {tab === 'access' && (
        <LogTable
          key="access" range={range} endpoint="access-logs" name="access_logs" userOptions={userOptions}
          searchPlaceholder="氏名・メールアドレス・パス"
          filters={[
            { param: 'method', label: '操作', options: [
              { value: 'GET', label: '閲覧' }, { value: 'POST', label: '登録・実行' },
              { value: 'PATCH', label: '更新' }, { value: 'DELETE', label: '削除' },
            ] },
            { param: 'result', label: '結果', options: [{ value: 'ok', label: '成功' }, { value: 'error', label: '失敗' }] },
          ]}
          columns={[
            { header: '日時', cell: (r) => formatDateTime(r.timestamp), nowrap: true },
            { header: '氏名', cell: (r) => r.user_name || '（未ログイン）' },
            { header: '機能', cell: (r) => r.resource_label },
            { header: '操作', cell: (r) => r.method_label, nowrap: true },
            { header: 'パス', cell: (r) => <span className="font-mono text-[11px] break-all">{r.method} {r.path}</span> },
            { header: '結果', cell: (r) => <ResultBadge status={r.status_code} />, nowrap: true },
            { header: '処理時間', cell: (r) => `${formatCount(r.duration_ms)} ms`, nowrap: true, right: true },
          ]}
        />
      )}
      {tab === 'audit' && (
        <LogTable
          key="audit" range={range} endpoint="audit-logs" name="audit_logs" userOptions={userOptions}
          searchPlaceholder="氏名・メールアドレス・対象"
          filters={[{ param: 'action', label: '操作', options: [
            { value: 'create', label: '作成' }, { value: 'update', label: '更新' },
            { value: 'delete', label: '削除（非表示）' }, { value: 'restore', label: '復元' },
          ] }]}
          columns={[
            { header: '日時', cell: (r) => formatDateTime(r.timestamp), nowrap: true },
            { header: '氏名', cell: (r) => r.user_name || '（システム）' },
            { header: '操作', cell: (r) => r.action_label, nowrap: true },
            { header: '機能', cell: (r) => r.resource_label },
            { header: 'データ種別', cell: (r) => <span className="font-mono text-[11px]">{r.model_name}</span> },
            { header: '対象', cell: (r) => <span className="block max-w-md truncate" title={r.object_repr}>{r.object_repr}</span> },
          ]}
        />
      )}
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 概要タブ（KPI とグラフ）
// ─────────────────────────────────────────────────────────────────────────────

interface Summary {
  kpi: {
    login_count: number; failed_count: number; active_users: number; total_users: number
    operation_count: number; error_count: number; change_count: number
  }
  daily: { date: string; login: number; failed: number; login_users: number; views: number; writes: number }[]
  hourly: { hour: number; count: number }[]
  by_resource: { label: string; count: number }[]
  by_user: { label: string; count: number }[]
  by_action: { label: string; count: number }[]
}

function StatTile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="bg-white rounded-xl border shadow-sm p-4">
      <p className="text-xs text-gray-500">{label}</p>
      <p className="text-2xl font-semibold text-gray-900 mt-1">{value}</p>
      {sub && <p className="text-xs text-gray-500 mt-1">{sub}</p>}
    </div>
  )
}

function OverviewPanel({ range }: { range: Range }) {
  const { data, isLoading, isFetching, isError } = useQuery<Summary>({
    queryKey: ['system-logs', 'summary', range],
    queryFn: () => api.get(`${BASE}/summary/?date_from=${range.from}&date_to=${range.to}`).then((r) => r.data),
    placeholderData: keepPreviousData,
  })

  if (isError) return <p className="text-sm text-red-600">集計データの取得に失敗しました</p>
  if (isLoading || !data) return <p className="text-sm text-gray-400">読み込み中...</p>

  const { kpi } = data
  // '2026-12-18' → '12/18'
  const dayLabels = data.daily.map((d) => `${Number(d.date.slice(5, 7))}/${Number(d.date.slice(8, 10))}`)

  return (
    // 再取得中は前の表示を薄くして残す（レイアウトが跳ねない）
    <div className={clsx('space-y-5 transition-opacity', isFetching && 'opacity-60')}>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatTile label="ログイン回数" value={formatCount(kpi.login_count)} sub={`失敗 ${formatCount(kpi.failed_count)} 回`} />
        <StatTile label="利用した人数" value={`${formatCount(kpi.active_users)} 人`} sub={`有効なアカウント ${formatCount(kpi.total_users)} 件中`} />
        <StatTile label="操作数" value={formatCount(kpi.operation_count)} sub={`うち失敗 ${formatCount(kpi.error_count)} 件`} />
        <StatTile label="データ変更数" value={formatCount(kpi.change_count)} sub="作成・更新・削除の合計" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <TrendLineChart
          title="日別のログイン回数"
          note="失敗が急に増えた日は、不正アクセスの試みの可能性があります"
          labels={dayLabels}
          series={[
            { name: 'ログイン成功', color: CHART_COLORS.blue,   values: data.daily.map((d) => d.login) },
            { name: 'ログイン失敗', color: CHART_COLORS.orange, values: data.daily.map((d) => d.failed) },
          ]}
        />
        <TrendLineChart
          title="日別の操作数"
          note="閲覧 = 画面を開く・一覧を見る／登録・更新・削除 = データを書き換える操作"
          labels={dayLabels}
          series={[
            { name: '閲覧',             color: CHART_COLORS.blue,   values: data.daily.map((d) => d.views) },
            { name: '登録・更新・削除', color: CHART_COLORS.orange, values: data.daily.map((d) => d.writes) },
          ]}
        />
        <ColumnChart
          title="時間帯別のログイン回数"
          note="期間内の合計（0〜23時）"
          labels={data.hourly.map((h) => String(h.hour))}
          values={data.hourly.map((h) => h.count)}
          unit="回"
          tooltipLabel={(hour) => `${hour} 時台`}
        />
        <RankedBarChart title="機能別の操作数（上位10件）" note="よく使われている機能" items={data.by_resource} unit="件" />
        <RankedBarChart title="社員別の操作数（上位10人）" note="全員分は「社員別」タブで確認できます" items={data.by_user} unit="件" />
        <RankedBarChart title="データ変更の内訳" note="詳細は「データ変更履歴」タブで確認できます" items={data.by_action} unit="件" />
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// 社員別タブ
// ─────────────────────────────────────────────────────────────────────────────

interface UsageRow {
  user_id: string; full_name: string; email: string; employee_number: string; department: string
  role: string; is_active: boolean; last_login_at: string | null; last_access_at: string | null
  login_count: number; failed_count: number; operation_count: number; write_count: number; change_count: number
}

type SortKey = 'last_login_at' | 'login_count' | 'failed_count' | 'operation_count' | 'change_count'

function UsersPanel({ range, rows, loading }: { range: Range; rows: UsageRow[]; loading: boolean }) {
  const [keyword, setKeyword] = useState('')
  const [sortKey, setSortKey] = useState<SortKey>('last_login_at')

  const filtered = rows
    .filter((r) => !keyword || `${r.full_name}${r.email}${r.department}${r.employee_number}`.includes(keyword))
    // 多い順・新しい順。最終ログインが無い人（null）は最後に並べる
    .sort((a, b) => String(b[sortKey] ?? '').localeCompare(String(a[sortKey] ?? ''), undefined, { numeric: true }))

  const sortable = (key: SortKey, label: string) => (
    <th className="px-3 py-2 text-right">
      <button
        type="button"
        onClick={() => setSortKey(key)}
        className={clsx('hover:text-gray-900', sortKey === key && 'text-indigo-700 font-semibold')}
        aria-label={`${label}の多い順に並べ替え`}
      >
        {label}{sortKey === key && ' ▼'}
      </button>
    </th>
  )

  return (
    <div className="bg-white rounded-xl border shadow-sm overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-gray-100">
        <SearchBox value={keyword} onChange={setKeyword} placeholder="氏名・メールアドレス・部署" />
        <DownloadButtons
          name="user_usage"
          makeUrl={(type) => `${BASE}/users/?date_from=${range.from}&date_to=${range.to}&file_type=${type}`}
        />
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-xs text-gray-500">
            <tr>
              <th className="px-3 py-2 text-left">氏名</th>
              <th className="px-3 py-2 text-left">部署</th>
              <th className="px-3 py-2 text-left">ロール</th>
              {sortable('last_login_at', '最終ログイン')}
              {sortable('login_count', 'ログイン回数')}
              {sortable('failed_count', 'ログイン失敗')}
              {sortable('operation_count', '操作数')}
              {sortable('change_count', 'データ変更数')}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {filtered.map((r) => (
              <tr key={r.user_id} className={r.is_active ? '' : 'text-gray-400'}>
                <td className="px-3 py-2">
                  <p className="font-medium">{r.full_name}{!r.is_active && '（無効）'}</p>
                  <p className="text-xs text-gray-500">{r.email}</p>
                </td>
                <td className="px-3 py-2">{r.department || '-'}</td>
                <td className="px-3 py-2 whitespace-nowrap">{r.role}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap tabular-nums">
                  {r.last_login_at ? formatDateTime(r.last_login_at) : <span className="text-gray-400">記録なし</span>}
                </td>
                <td className="px-3 py-2 text-right tabular-nums">{formatCount(r.login_count)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatCount(r.failed_count)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatCount(r.operation_count)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatCount(r.change_count)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {filtered.length === 0 && (
        <p className="p-8 text-center text-sm text-gray-400">{loading ? '読み込み中...' : '該当する社員がいません'}</p>
      )}
      <p className="px-4 py-2 border-t border-gray-100 text-xs text-gray-500">
        回数・件数は選択した期間内の値です。最終ログインは期間に関係なく、記録が残っている中で最後の日時です。
      </p>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// ログ一覧（ログイン履歴・操作ログ・データ変更履歴で共通）
// ─────────────────────────────────────────────────────────────────────────────

type Option = { value: string; label: string }
type Column = { header: string; cell: (row: any) => React.ReactNode; nowrap?: boolean; right?: boolean }

const PAGE_SIZE = 50

function LogTable({ range, endpoint, name, columns, filters, userOptions, searchPlaceholder }: {
  range: Range
  endpoint: string                 // 'login-logs' など
  name: string                     // ダウンロードファイル名
  columns: Column[]
  filters: { param: string; label: string; options: Option[] }[]
  userOptions: Option[]
  searchPlaceholder: string
}) {
  const [page, setPage]       = useState(1)
  const [userId, setUserId]   = useState('')
  const [keyword, setKeyword] = useState('')
  const [selected, setSelected] = useState<Record<string, string>>({})

  // 絞り込み条件を URL のクエリ文字列にまとめる（一覧とダウンロードで同じ条件を使う）
  const params = new URLSearchParams({ date_from: range.from, date_to: range.to })
  if (userId) params.set('user', userId)
  if (keyword.trim()) params.set('q', keyword.trim())
  for (const [param, value] of Object.entries(selected)) if (value) params.set(param, value)
  const query = params.toString()

  // 条件が変わったら 1 ページ目に戻す（描画中に state を直す React の定石。useEffect より 1 回分描画が少ない）
  const [lastQuery, setLastQuery] = useState(query)
  if (lastQuery !== query) {
    setLastQuery(query)
    setPage(1)
  }

  const { data, isLoading, isFetching, isError } = useQuery<{ count: number; results: any[] }>({
    queryKey: ['system-logs', endpoint, query, page],
    queryFn: () => api.get(`${BASE}/${endpoint}/?${query}&page=${page}&page_size=${PAGE_SIZE}`).then((r) => r.data),
    placeholderData: keepPreviousData,
  })

  const total = data?.count ?? 0
  const lastPage = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const selectClass = 'px-2 py-1.5 text-xs border border-gray-300 rounded-lg bg-white max-w-[12rem]'

  return (
    <div className="bg-white rounded-xl border shadow-sm overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-gray-100">
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="社員で絞り込み" value={userId} onChange={(e) => setUserId(e.target.value)} className={selectClass}>
            <option value="">社員: すべて</option>
            {userOptions.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
          {filters.map((f) => (
            <select
              key={f.param}
              aria-label={`${f.label}で絞り込み`}
              value={selected[f.param] ?? ''}
              onChange={(e) => setSelected((prev) => ({ ...prev, [f.param]: e.target.value }))}
              className={selectClass}
            >
              <option value="">{f.label}: すべて</option>
              {f.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          ))}
          <SearchBox value={keyword} onChange={setKeyword} placeholder={searchPlaceholder} />
        </div>
        <DownloadButtons name={name} makeUrl={(type) => `${BASE}/${endpoint}/export/?${query}&file_type=${type}`} />
      </div>

      <div className={clsx('overflow-x-auto transition-opacity', isFetching && 'opacity-60')}>
        <table className="w-full text-sm">
          <thead className="bg-gray-50 text-xs text-gray-500">
            <tr>
              {columns.map((c) => (
                <th key={c.header} className={clsx('px-3 py-2', c.right ? 'text-right' : 'text-left')}>{c.header}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100">
            {(data?.results ?? []).map((row) => (
              <tr key={row.id}>
                {columns.map((c) => (
                  <td
                    key={c.header}
                    className={clsx('px-3 py-2 align-top', c.nowrap && 'whitespace-nowrap', c.right && 'text-right tabular-nums')}
                  >
                    {c.cell(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {isError && <p className="p-8 text-center text-sm text-red-600">ログの取得に失敗しました</p>}
      {!isError && total === 0 && (
        <p className="p-8 text-center text-sm text-gray-400">{isLoading ? '読み込み中...' : '条件に合う記録はありません'}</p>
      )}

      <div className="flex items-center justify-between px-4 py-2.5 border-t border-gray-100 text-xs text-gray-600">
        <span>全 {formatCount(total)} 件</span>
        <div className="flex items-center gap-2">
          <button
            type="button" aria-label="前のページ" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}
            className="p-1.5 border border-gray-300 rounded-lg disabled:opacity-40 hover:bg-gray-50"
          >
            <ChevronLeft size={14} />
          </button>
          <span>{page} / {formatCount(lastPage)} ページ</span>
          <button
            type="button" aria-label="次のページ" disabled={page >= lastPage} onClick={() => setPage((p) => p + 1)}
            className="p-1.5 border border-gray-300 rounded-lg disabled:opacity-40 hover:bg-gray-50"
          >
            <ChevronRight size={14} />
          </button>
        </div>
      </div>
    </div>
  )
}

// ─────────────────────────────────────────────────────────────────────────────
// ロック中のアカウント（ログイン履歴タブの上部）
// ─────────────────────────────────────────────────────────────────────────────

interface LockedAccounts {
  max_failures: number
  lock_minutes: number
  accounts: { email: string; locked_until: string; remaining_minutes: number }[]
}

/**
 * ログインに連続で失敗してロックされているアカウントの一覧。
 * ロックは時間が経てば自動で解けるが、本人から連絡があったときはここからすぐ解除できる。
 */
function LockedAccountsPanel() {
  const qc = useQueryClient()
  const { data } = useQuery<LockedAccounts>({
    queryKey: ['system-logs', 'locked-accounts'],
    queryFn: () => api.get(`${BASE}/locked-accounts/`).then((r) => r.data),
    refetchInterval: 60_000,   // 残り時間が変わるので 1 分ごとに取り直す
  })
  // useMutation = データを書き換える操作（ここではロック解除）を扱う React Query の機能
  const unlock = useMutation({
    mutationFn: (email: string) => api.post(`${BASE}/locked-accounts/`, { email }),
    // 解除したら、ロック一覧とログイン履歴の両方を取り直す
    onSuccess: () => qc.invalidateQueries({ queryKey: ['system-logs'] }),
    onError: (e: any) => alert(e.response?.data?.error ?? 'ロックの解除に失敗しました'),
  })

  if (!data) return null
  return (
    <div className="bg-white rounded-xl border shadow-sm p-4 mb-4">
      <h2 className="text-sm font-semibold text-gray-800 flex items-center gap-2">
        <LockKeyhole size={15} /> ロック中のアカウント
        <span className="text-xs font-normal text-gray-500">
          {data.max_failures}回連続でログインに失敗すると、{data.lock_minutes}分間ロックされます
        </span>
      </h2>
      {data.accounts.length === 0 ? (
        <p className="text-xs text-gray-400 mt-2">現在ロックされているアカウントはありません</p>
      ) : (
        <ul className="mt-2 divide-y divide-gray-100">
          {data.accounts.map((a) => (
            <li key={a.email} className="flex flex-wrap items-center justify-between gap-3 py-2 text-sm">
              <span>
                <span className="font-medium text-gray-900">{a.email}</span>
                <span className="ml-3 text-xs text-gray-500">
                  あと約{a.remaining_minutes}分で自動解除（{formatDateTime(a.locked_until)}）
                </span>
              </span>
              <button
                type="button"
                disabled={unlock.isPending}
                onClick={() => { if (window.confirm(`${a.email} のロックを解除しますか？`)) unlock.mutate(a.email) }}
                className="px-3 py-1.5 text-xs font-medium border border-gray-300 rounded-lg text-gray-700 bg-white hover:bg-gray-50 disabled:opacity-50"
              >
                ロックを解除
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

// ── 表の中で使う小さな部品 ──

function SearchBox({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <label className="relative block">
      <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-400" />
      <input
        type="search" value={value} onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder} aria-label={`${placeholder}で検索`}
        className="pl-8 pr-3 py-1.5 text-xs border border-gray-300 rounded-lg w-64"
      />
    </label>
  )
}

/** ログインの種別。色だけでなく文字でも区別できるようにする */
function EventBadge({ event, label }: { event: string; label: string }) {
  const cls = event === 'failed' || event === 'locked' ? 'bg-red-100 text-red-700'
    : event === 'login' ? 'bg-green-100 text-green-700'
    : 'bg-gray-100 text-gray-600'
  return <span className={clsx('px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap', cls)}>{label}</span>
}

/** 操作の結果（HTTP ステータスコード: 400 以上は失敗） */
function ResultBadge({ status }: { status: number }) {
  const failed = status >= 400
  return (
    <span className={clsx(
      'px-2 py-0.5 rounded-full text-[11px] font-medium',
      failed ? 'bg-red-100 text-red-700' : 'bg-green-100 text-green-700',
    )}>
      {failed ? '失敗' : '成功'} {status}
    </span>
  )
}
