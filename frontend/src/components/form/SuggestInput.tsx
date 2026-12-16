'use client'
import { useCallback, useId, useMemo, useRef, useState } from 'react'
import { History } from 'lucide-react'
import { useAuthStore } from '@/lib/store'
import { filterAndRank, normalize } from '@/lib/textMatch'
import { pushRecent, readRecent, useDropdownPosition, useListKeyboard, useScrollActiveIntoView } from './useDropdown'

export interface SuggestionItem<T = unknown> {
  value: string
  /** 候補リストに出す文言（省略時は value） */
  label?: string
  /** 右側に小さく出す補足（件数・カテゴリなど） */
  hint?: string
  /** 検索対象に加える語（読み・別名など） */
  keywords?: string
  /** 選んだときに onSelect へ渡す付加情報 */
  data?: T
}
export type Suggestion<T = unknown> = string | SuggestionItem<T>

const toItem = <T,>(s: Suggestion<T>): SuggestionItem<T> => (typeof s === 'string' ? { value: s } : s)
const MAX_SHOWN = 10

/**
 * 入力履歴（ログインユーザーごとに localStorage へ保存）
 * 保存した値は SuggestInput / SuggestionChips の候補の先頭に「履歴」として出る。
 */
export function useInputHistory(key: string, max = 10) {
  const uid = useAuthStore((s) => s.user?.id) ?? 'anon'
  const storageKey = `hrm.history.${uid}.${key}`
  const [version, setVersion] = useState(0)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const items = useMemo(() => readRecent(storageKey), [storageKey, version])
  const remember = useCallback((...values: (string | null | undefined)[]) => {
    values.forEach((v) => { if (v && v.trim()) pushRecent(storageKey, v.trim(), max) })
    setVersion((n) => n + 1)
  }, [storageKey, max])
  return { items, remember }
}

/**
 * 候補つきの 1 行入力。自由入力もできる（候補はあくまで補助）。
 */
export function SuggestInput<T = unknown>({
  value, onChange, suggestions = [], historyKey, onSelect, className = '', inputClassName, placeholder, disabled,
  id, name, maxLength, autoFocus, required,
}: {
  value: string
  onChange: (value: string) => void
  suggestions?: Suggestion<T>[]
  /** 指定すると、このキーで保存された入力履歴も候補に出す（保存は useInputHistory().remember で行う） */
  historyKey?: string
  onSelect?: (item: SuggestionItem<T>) => void
  className?: string
  inputClassName?: string
  placeholder?: string
  disabled?: boolean
  id?: string
  name?: string
  maxLength?: number
  autoFocus?: boolean
  required?: boolean
}) {
  const listId = useId()
  const listRef = useRef<HTMLUListElement>(null)
  const [open, setOpen] = useState(false)
  const { anchorRef, style } = useDropdownPosition(open, 260)
  const history = useInputHistory(historyKey ?? '__none__')

  const rows = useMemo(() => {
    const seen = new Set<string>()
    const hist: (SuggestionItem<T> & { _history?: boolean })[] = historyKey
      ? history.items.map((v) => ({ value: v, _history: true }))
      : []
    const all = [...hist, ...suggestions.map(toItem)].filter((s) => {
      const k = normalize(s.value)
      if (!k || seen.has(k)) return false
      seen.add(k)
      return true
    })
    const ranked = filterAndRank(all, value, (s) => [s.value, s.label, s.keywords])
    // 入力済みの値と完全に同じ候補しかないときは出さない
    if (ranked.length === 1 && normalize(ranked[0].value) === normalize(value)) return []
    return ranked.slice(0, MAX_SHOWN)
  }, [suggestions, history.items, historyKey, value])

  const pick = (s: SuggestionItem<T>) => {
    onChange(s.value)
    onSelect?.(s)
    setOpen(false)
  }
  const { active, setActive, onKeyDown } = useListKeyboard({ items: rows, open: open && rows.length > 0, setOpen, onPick: pick, resetKey: value })
  useScrollActiveIntoView(listRef, active, open)
  const showList = open && rows.length > 0

  return (
    <div ref={anchorRef} className={`relative ${className}`}>
      <input
        id={id}
        name={name}
        role="combobox"
        aria-expanded={showList}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={showList ? `${listId}-${active}` : undefined}
        autoComplete="off"
        value={value}
        disabled={disabled}
        maxLength={maxLength}
        autoFocus={autoFocus}
        required={required}
        placeholder={placeholder}
        onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onChange={(e) => { onChange(e.target.value); setOpen(true) }}
        onKeyDown={onKeyDown}
        className={inputClassName ?? 'w-full px-3 py-2 border border-gray-300 rounded-lg text-sm'}
      />
      {showList && (
        <ul
          id={listId}
          ref={listRef}
          role="listbox"
          style={style}
          onMouseDown={(e) => e.preventDefault()}
          className="bg-white border border-gray-200 rounded-lg shadow-lg overflow-y-auto py-1 text-sm"
        >
          {rows.map((s, i) => (
            <li
              key={`${s.value}-${i}`}
              id={`${listId}-${i}`}
              data-index={i}
              role="option"
              aria-selected={i === active}
              onMouseEnter={() => setActive(i)}
              onClick={() => pick(s)}
              className={`flex items-center gap-2 px-3 py-1.5 cursor-pointer ${i === active ? 'bg-blue-50' : ''}`}
            >
              {'_history' in s && s._history
                ? <History size={13} className="text-gray-400 shrink-0" aria-label="履歴" />
                : <span className="w-[13px] shrink-0" />}
              <span className="flex-1 truncate text-gray-800">{s.label ?? s.value}</span>
              {s.hint && <span className="text-[11px] text-gray-400 shrink-0">{s.hint}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/**
 * 複数行入力の下に並べる「定型文」ボタン。押すと入力欄に入る（空でなければ改行して追記）。
 */
export function SuggestionChips({
  value, onChange, templates = [], historyKey, label = '定型文', max = 8,
}: {
  value: string
  onChange: (value: string) => void
  templates?: string[]
  historyKey?: string
  label?: string
  max?: number
}) {
  const history = useInputHistory(historyKey ?? '__none__')
  const chips = useMemo(() => {
    const seen = new Set<string>()
    const hist = historyKey ? history.items.map((v) => ({ v, h: true })) : []
    return [...hist, ...templates.map((v) => ({ v, h: false }))]
      .filter(({ v }) => { const k = normalize(v); if (!k || seen.has(k)) return false; seen.add(k); return true })
      .slice(0, max)
  }, [history.items, historyKey, templates, max])

  if (!chips.length) return null
  const insert = (t: string) => {
    if (value.includes(t)) return
    onChange(value.trim() ? `${value.replace(/\s+$/, '')}\n${t}` : t)
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
      <span className="text-[11px] text-gray-400">{label}:</span>
      {chips.map(({ v, h }) => (
        <button
          key={v}
          type="button"
          onClick={() => insert(v)}
          title={v}
          className="inline-flex items-center gap-1 max-w-[16rem] text-xs px-2 py-0.5 rounded-full border border-gray-200 text-gray-600 hover:bg-blue-50 hover:border-blue-200 hover:text-blue-700"
        >
          {h && <History size={11} className="text-gray-400 shrink-0" />}
          <span className="truncate">{v}</span>
        </button>
      ))}
    </div>
  )
}
