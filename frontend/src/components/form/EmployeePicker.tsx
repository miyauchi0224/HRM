'use client'
import { useId, useMemo, useRef, useState } from 'react'
import { ChevronDown, Search, X, Check } from 'lucide-react'
import { useAuthStore } from '@/lib/store'
import { EmployeeOption, employeeSearchFields, useEmployeeOptions } from '@/lib/employees'
import { filterAndRank } from '@/lib/textMatch'
import { pushRecent, readRecent, useDropdownPosition, useListKeyboard, useScrollActiveIntoView } from './useDropdown'

const MAX_ROWS = 50
const NONE: string[] = []

/** 選択値に使う項目。多くの API は社員 ID、チャットはユーザー ID を使う */
type ValueKey = 'id' | 'userId'
const keyOf = (e: EmployeeOption, k: ValueKey) => (k === 'userId' ? e.user?.id ?? '' : e.id)

interface CommonProps {
  /** 候補を渡さない場合は社員一覧 API から取得する */
  employees?: EmployeeOption[]
  /** true: 顧客を含む全社員から選ぶ（?for_project=true） */
  forProject?: boolean
  /** true: 退職者も候補に出す（給与計算など） */
  includeRetired?: boolean
  valueKey?: ValueKey
  /** 候補から外す値 */
  exclude?: string[]
  placeholder?: string
  disabled?: boolean
  className?: string
  id?: string
  /** 小さめの表示（表の中の編集欄など） */
  size?: 'sm' | 'md'
}

function useRecentKey() {
  const uid = useAuthStore((s) => s.user?.id) ?? 'anon'
  return `hrm.recentEmployees.${uid}`
}

/**
 * all: 選択済みの値の表示に使う（退職者も含む。過去に設定した担当者が退職していても名前を出すため）
 * candidates: 候補リストに出す社員
 */
function useCandidates(props: CommonProps) {
  const { data: fetched } = useEmployeeOptions({ forProject: props.forProject, includeRetired: true, enabled: !props.employees })
  const all = props.employees ?? fetched
  const candidates = useMemo(
    () => (props.includeRetired || props.employees ? all : all.filter((e) => e.is_active !== false)),
    [all, props.includeRetired, props.employees],
  )
  return { all, candidates }
}

function Avatar({ e }: { e: EmployeeOption }) {
  return (
    <span className="w-7 h-7 rounded-full bg-blue-100 text-blue-700 text-xs font-bold flex items-center justify-center shrink-0">
      {(e.last_name || e.full_name || '?').slice(0, 1)}
    </span>
  )
}

function OptionRow({ e, selected }: { e: EmployeeOption; selected?: boolean }) {
  const kana = `${e.last_name_kana ?? ''} ${e.first_name_kana ?? ''}`.trim()
  return (
    <>
      <Avatar e={e} />
      <span className="min-w-0 flex-1">
        <span className="flex items-baseline gap-1.5">
          <span className="font-medium text-gray-800 truncate">{e.full_name}</span>
          {kana && <span className="text-[11px] text-gray-400 truncate">{kana}</span>}
          {e.is_active === false && <span className="text-[10px] px-1 rounded bg-gray-100 text-gray-500 shrink-0">退職</span>}
        </span>
        <span className="block text-xs text-gray-500 truncate">
          {[e.department, e.position].filter(Boolean).join('・') || '—'}
        </span>
      </span>
      <span className="text-[11px] text-gray-400 shrink-0 tabular-nums">{e.employee_number}</span>
      {selected && <Check size={14} className="text-blue-600 shrink-0" />}
    </>
  )
}

/** 候補リスト（単一・複数選択で共通） */
function OptionList({
  listId, rows, active, setActive, onPick, isSelected, style, listRef, emptyText, hiddenCount, header, emptyLabel,
}: {
  listId: string
  rows: (EmployeeOption | null)[]
  active: number
  setActive: (i: number) => void
  onPick: (e: EmployeeOption | null) => void
  isSelected: (e: EmployeeOption) => boolean
  style: React.CSSProperties
  listRef: React.RefObject<HTMLUListElement>
  emptyText: string
  hiddenCount: number
  header?: { index: number; label: string }[]
  /** null 行（空の選択肢）に出す文言（全員・未割当など） */
  emptyLabel?: string
}) {
  return (
    <ul
      id={listId}
      ref={listRef}
      role="listbox"
      style={style}
      className="bg-white border border-gray-200 rounded-lg shadow-lg overflow-y-auto py-1 text-sm"
      // 候補をクリックしたときに入力欄のフォーカスが外れないようにする
      onMouseDown={(ev) => ev.preventDefault()}
    >
      {rows.length === 0 && <li className="px-3 py-3 text-gray-400 text-center">{emptyText}</li>}
      {rows.map((e, i) => (
        <li key={e ? e.id : '__empty__'}>
          {header?.filter((h) => h.index === i).map((h) => (
            <div key={h.label} className="px-3 pt-2 pb-1 text-[11px] font-semibold text-gray-400">{h.label}</div>
          ))}
          <div
            id={`${listId}-${i}`}
            data-index={i}
            role="option"
            aria-selected={i === active}
            onMouseEnter={() => setActive(i)}
            onClick={() => onPick(e)}
            className={`flex items-center gap-2 px-3 py-1.5 cursor-pointer ${i === active ? 'bg-blue-50' : ''}`}
          >
            {e ? <OptionRow e={e} selected={isSelected(e)} /> : <span className="text-gray-500 py-1">{emptyLabel}</span>}
          </div>
        </li>
      ))}
      {hiddenCount > 0 && (
        <li className="px-3 py-2 text-xs text-gray-400 border-t border-gray-100">
          ほか {hiddenCount} 名。氏名・部署・社員番号などを入力して絞り込んでください
        </li>
      )}
    </ul>
  )
}

/** 最近選んだ人を先頭にまとめた候補を作る */
function buildRows(candidates: EmployeeOption[], query: string, recentIds: string[], valueKey: ValueKey) {
  const ranked = filterAndRank(candidates, query, employeeSearchFields)
  let recent: EmployeeOption[] = []
  let rest = ranked
  if (!query.trim() && recentIds.length) {
    const byKey = new Map(ranked.map((e) => [keyOf(e, valueKey), e]))
    recent = recentIds.map((k) => byKey.get(k)).filter((e): e is EmployeeOption => !!e).slice(0, 5)
    const rs = new Set(recent)
    rest = ranked.filter((e) => !rs.has(e))
  }
  const shown = rest.slice(0, MAX_ROWS)
  return { recent, shown, hidden: rest.length - shown.length }
}

/* ────────────────────────────────────────────
 * 1 名を選ぶ
 * ──────────────────────────────────────────── */
export function EmployeePicker({
  value, onChange, emptyLabel, ...props
}: CommonProps & {
  value: string
  onChange: (value: string, employee: EmployeeOption | null) => void
  /** 指定すると先頭に「空の選択肢」を出す（例: 全員、未割当）。未指定なら × で選択解除 */
  emptyLabel?: string
}) {
  const { valueKey = 'id', exclude = NONE, placeholder = '氏名・社員番号・部署で検索', disabled, className = '', size = 'md' } = props
  const { all, candidates } = useCandidates(props)
  const recentKey = useRecentKey()
  const listId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLUListElement>(null)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const { anchorRef, style } = useDropdownPosition(open)

  const selected = useMemo(() => all.find((e) => keyOf(e, valueKey) === value) ?? null, [all, value, valueKey])
  const pool = useMemo(() => candidates.filter((e) => !exclude.includes(keyOf(e, valueKey))), [candidates, exclude, valueKey])

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const recentIds = useMemo(() => (open ? readRecent(recentKey) : []), [open, recentKey])
  const { recent, shown, hidden } = useMemo(() => buildRows(pool, query, recentIds, valueKey), [pool, query, recentIds, valueKey])
  const rows = useMemo<(EmployeeOption | null)[]>(
    () => [...(emptyLabel !== undefined && !query.trim() ? [null] : []), ...recent, ...shown],
    [emptyLabel, query, recent, shown],
  )
  const offset = emptyLabel !== undefined && !query.trim() ? 1 : 0
  const header = recent.length
    ? [{ index: offset, label: '最近選択' }, { index: offset + recent.length, label: 'すべての社員' }]
    : undefined

  const pick = (e: EmployeeOption | null) => {
    const v = e ? keyOf(e, valueKey) : ''
    if (e) pushRecent(recentKey, v)
    onChange(v, e)
    setQuery('')
    setOpen(false)
    inputRef.current?.blur()
  }
  const { active, setActive, onKeyDown } = useListKeyboard({ items: rows, open, setOpen, onPick: pick, onEscape: () => setQuery(''), resetKey: query })
  useScrollActiveIntoView(listRef, active, open)

  const pad = size === 'sm' ? 'py-1 text-sm' : 'py-2 text-sm'
  const shownText = open ? query : selected ? selected.full_name : ''
  const emptyDisplay = !open && !selected && emptyLabel ? emptyLabel : placeholder

  return (
    <div ref={anchorRef} className={`relative ${className}`}>
      <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
      <input
        ref={inputRef}
        id={props.id}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={open && rows.length ? `${listId}-${active}` : undefined}
        autoComplete="off"
        disabled={disabled}
        value={shownText}
        placeholder={open && selected ? selected.full_name : emptyDisplay}
        onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)}
        onBlur={() => { setOpen(false); setQuery('') }}
        onChange={(e) => { setQuery(e.target.value); setOpen(true) }}
        onKeyDown={onKeyDown}
        className={`w-full pl-8 pr-14 ${pad} border border-gray-300 rounded-lg bg-white disabled:bg-gray-100 ${!open && !selected && emptyLabel ? 'placeholder:text-gray-700' : ''}`}
      />
      {!open && selected?.department && (
        <span className="absolute right-12 top-1/2 -translate-y-1/2 text-xs text-gray-400 pointer-events-none truncate max-w-[40%]">
          {selected.department}
        </span>
      )}
      {value && !disabled && (
        <button
          type="button"
          aria-label="選択を解除"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => { onChange('', null); setQuery('') }}
          className="absolute right-7 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 p-0.5"
        >
          <X size={14} />
        </button>
      )}
      <ChevronDown size={14} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 pointer-events-none" />
      {open && (
        <OptionList
          listId={listId}
          rows={rows}
          active={active}
          setActive={setActive}
          onPick={pick}
          isSelected={(e) => keyOf(e, valueKey) === value}
          style={style}
          listRef={listRef}
          emptyText={candidates.length ? '該当する社員がいません' : '読み込み中...'}
          hiddenCount={hidden}
          header={header}
          emptyLabel={emptyLabel}
        />
      )}
    </div>
  )
}

/* ────────────────────────────────────────────
 * 複数名を選ぶ（選んだ人はチップで表示）
 * ──────────────────────────────────────────── */
export function EmployeeMultiPicker({
  value, onChange, ...props
}: CommonProps & {
  value: string[]
  onChange: (value: string[]) => void
}) {
  const { valueKey = 'id', exclude = NONE, placeholder = '氏名・社員番号・部署で検索して追加', disabled, className = '', size = 'md' } = props
  const { all, candidates } = useCandidates(props)
  const recentKey = useRecentKey()
  const listId = useId()
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLUListElement>(null)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const { anchorRef, style, update } = useDropdownPosition(open)

  const byKey = useMemo(() => new Map(all.map((e) => [keyOf(e, valueKey), e])), [all, valueKey])
  const pool = useMemo(
    () => candidates.filter((e) => { const k = keyOf(e, valueKey); return k && !value.includes(k) && !exclude.includes(k) }),
    [candidates, value, exclude, valueKey],
  )
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const recentIds = useMemo(() => (open ? readRecent(recentKey) : []), [open, recentKey])
  const { recent, shown, hidden } = useMemo(() => buildRows(pool, query, recentIds, valueKey), [pool, query, recentIds, valueKey])
  const rows = useMemo(() => [...recent, ...shown], [recent, shown])
  const header = recent.length ? [{ index: 0, label: '最近選択' }, { index: recent.length, label: 'すべての社員' }] : undefined

  const add = (e: EmployeeOption | null) => {
    if (!e) return
    const k = keyOf(e, valueKey)
    pushRecent(recentKey, k)
    onChange([...value, k])
    setQuery('')
    requestAnimationFrame(update)
  }
  const remove = (k: string) => onChange(value.filter((v) => v !== k))
  const kb = useListKeyboard({ items: rows, open, setOpen, onPick: add, onEscape: () => setQuery(''), resetKey: `${query}|${value.length}` })
  useScrollActiveIntoView(listRef, kb.active, open)

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Backspace' && !query && value.length && !e.nativeEvent.isComposing) {
      remove(value[value.length - 1])
      return
    }
    kb.onKeyDown(e)
  }

  const chipPad = size === 'sm' ? 'min-h-[32px] py-0.5' : 'min-h-[38px] py-1'
  return (
    <div ref={anchorRef} className={className}>
      <div
        onClick={() => inputRef.current?.focus()}
        className={`flex flex-wrap items-center gap-1 px-2 ${chipPad} border border-gray-300 rounded-lg bg-white cursor-text ${open ? 'ring-2 ring-blue-200 border-blue-400' : ''} ${disabled ? 'bg-gray-100' : ''}`}
      >
        {value.map((k) => {
          const e = byKey.get(k)
          return (
            <span key={k} className="inline-flex items-center gap-1 bg-blue-50 text-blue-700 border border-blue-200 rounded-full pl-2 pr-1 py-0.5 text-xs">
              {e ? e.full_name : '（不明な社員）'}
              {!disabled && (
                <button
                  type="button"
                  aria-label={`${e?.full_name ?? ''}を外す`}
                  onMouseDown={(ev) => ev.preventDefault()}
                  onClick={(ev) => { ev.stopPropagation(); remove(k) }}
                  className="rounded-full hover:bg-blue-100 p-0.5"
                >
                  <X size={11} />
                </button>
              )}
            </span>
          )
        })}
        <input
          ref={inputRef}
          id={props.id}
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={open && rows.length ? `${listId}-${kb.active}` : undefined}
          autoComplete="off"
          disabled={disabled}
          value={query}
          placeholder={value.length ? '' : placeholder}
          onFocus={() => setOpen(true)}
          onBlur={() => { setOpen(false); setQuery('') }}
          onChange={(e) => { setQuery(e.target.value); setOpen(true) }}
          onKeyDown={onKeyDown}
          className="flex-1 min-w-[8rem] text-sm py-0.5 outline-none bg-transparent"
          style={{ outline: 'none' }}
        />
      </div>
      {open && (
        <OptionList
          listId={listId}
          rows={rows}
          active={kb.active}
          setActive={kb.setActive}
          onPick={add}
          isSelected={() => false}
          style={style}
          listRef={listRef}
          emptyText={candidates.length ? (query ? '該当する社員がいません' : '全員選択済みです') : '読み込み中...'}
          hiddenCount={hidden}
          header={header}
        />
      )}
    </div>
  )
}
