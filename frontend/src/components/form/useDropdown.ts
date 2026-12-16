'use client'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

/**
 * 入力欄の下（入らなければ上）に候補リストを出すための位置計算。
 * position: fixed で描画するので、モーダルやスクロールするテーブルの中でも候補が切れない。
 */
export function useDropdownPosition(open: boolean, maxHeight = 288) {
  const anchorRef = useRef<HTMLDivElement>(null)
  const [style, setStyle] = useState<React.CSSProperties>({ display: 'none' })

  const update = useCallback(() => {
    const el = anchorRef.current
    if (!el) return
    const r = el.getBoundingClientRect()
    const below = window.innerHeight - r.bottom - 8
    const above = r.top - 8
    const placeAbove = below < Math.min(maxHeight, 160) && above > below
    setStyle({
      position: 'fixed',
      left: r.left,
      width: Math.max(r.width, 240),
      maxHeight: Math.max(120, Math.min(maxHeight, placeAbove ? above : below)),
      ...(placeAbove ? { bottom: window.innerHeight - r.top + 4 } : { top: r.bottom + 4 }),
      zIndex: 70,
    })
  }, [maxHeight])

  useLayoutEffect(() => { if (open) update() }, [open, update])
  useEffect(() => {
    if (!open) return
    window.addEventListener('resize', update)
    window.addEventListener('scroll', update, true)
    return () => {
      window.removeEventListener('resize', update)
      window.removeEventListener('scroll', update, true)
    }
  }, [open, update])

  return { anchorRef, style, update }
}

/**
 * ↑↓ で移動、Enter で決定、Esc で閉じる。
 * 日本語入力の変換中（Enter で確定する操作）は何もしない。
 */
export function useListKeyboard<T>({
  items, open, setOpen, onPick, onEscape, resetKey,
}: {
  items: T[]
  /** この値が変わったら選択位置を先頭に戻す（入力中の文字列など） */
  resetKey: string
  open: boolean
  setOpen: (v: boolean) => void
  onPick: (item: T) => void
  onEscape?: () => void
}) {
  const [active, setActive] = useState(0)
  useEffect(() => { setActive(0) }, [resetKey, open])

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.nativeEvent.isComposing || e.keyCode === 229) return
    switch (e.key) {
      case 'ArrowDown':
        e.preventDefault()
        if (!open) { setOpen(true); return }
        setActive((i) => (items.length ? (i + 1) % items.length : 0))
        break
      case 'ArrowUp':
        e.preventDefault()
        if (!open) { setOpen(true); return }
        setActive((i) => (items.length ? (i - 1 + items.length) % items.length : 0))
        break
      case 'Enter':
        if (open && active >= items.length && items.length) {
          e.preventDefault()
          onPick(items[items.length - 1])
          break
        }
        if (open && items[active] !== undefined) {
          e.preventDefault()
          onPick(items[active])
        }
        break
      case 'Escape':
        if (open) {
          e.preventDefault()
          e.stopPropagation()
          setOpen(false)
          onEscape?.()
        }
        break
      case 'Tab':
        setOpen(false)
        break
    }
  }
  return { active, setActive, onKeyDown }
}

/** 選択中の候補が見えるようにスクロールする */
export function useScrollActiveIntoView(listRef: React.RefObject<HTMLElement | null>, active: number, open: boolean) {
  useEffect(() => {
    if (!open) return
    const el = listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)
    el?.scrollIntoView({ block: 'nearest' })
  }, [listRef, active, open])
}

/** 最近選んだ値（localStorage）。社員ピッカーの「最近選択」と入力履歴に使う */
export function readRecent(key: string): string[] {
  if (typeof window === 'undefined') return []
  try {
    const v = JSON.parse(window.localStorage.getItem(key) ?? '[]')
    return Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []
  } catch {
    return []
  }
}

export function pushRecent(key: string, value: string, max = 8) {
  if (typeof window === 'undefined' || !value.trim()) return
  const next = [value, ...readRecent(key).filter((v) => v !== value)].slice(0, max)
  try { window.localStorage.setItem(key, JSON.stringify(next)) } catch { /* 容量超過などは無視 */ }
}
