'use client'
import { useEffect, useRef, useState } from 'react'

/**
 * 画面全体のツールチップ（マウスを当てる・キーボードでフォーカスするとヘルプを表示）
 *
 * 使い方:
 *   <button data-tip="説明文">…</button>
 *   <span data-tip="…" data-tip-placement="right">…</span>   // 表示位置: top(既定) / bottom / right / left
 *   既存の title="…" もこの見た目で表示する（ブラウザ標準の小さいツールチップは出さない）
 *
 * 説明文の改行（\n）はそのまま改行して表示する。
 */
type Placement = 'top' | 'bottom' | 'right' | 'left'
interface TipState { text: string; rect: DOMRect; placement: Placement }

const SHOW_DELAY = 350
const GAP = 8

function findTarget(el: EventTarget | null): HTMLElement | null {
  if (!(el instanceof Element)) return null
  const t = el.closest<HTMLElement>('[data-tip],[title],[data-tip-title]')
  if (!t || t.closest('[data-tip-disabled]')) return null
  return t
}

function textOf(t: HTMLElement) {
  return t.dataset.tip ?? t.dataset.tipTitle ?? t.getAttribute('title') ?? ''
}

export default function TooltipLayer() {
  const [tip, setTip] = useState<TipState | null>(null)
  const [pos, setPos] = useState<{ left: number; top: number; placement: Placement } | null>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  const current = useRef<HTMLElement | null>(null)
  const timer = useRef<number | undefined>(undefined)

  useEffect(() => {
    // ブラウザ標準のツールチップと二重に出ないよう、表示中は title を data-tip-title に退避する
    const stash = (t: HTMLElement) => {
      const title = t.getAttribute('title')
      if (title) { t.dataset.tipTitle = title; t.removeAttribute('title') }
    }
    const restore = (t: HTMLElement | null) => {
      if (t && t.dataset.tipTitle !== undefined && !t.hasAttribute('title')) {
        t.setAttribute('title', t.dataset.tipTitle)
        delete t.dataset.tipTitle
      }
    }
    const hide = () => {
      window.clearTimeout(timer.current)
      restore(current.current)
      current.current = null
      setTip(null)
    }
    const show = (t: HTMLElement, immediate: boolean) => {
      if (current.current === t) return
      hide()
      const text = textOf(t).trim()
      if (!text) return
      stash(t)
      current.current = t
      const open = () => {
        if (current.current !== t || !t.isConnected) return
        setTip({ text, rect: t.getBoundingClientRect(), placement: (t.dataset.tipPlacement as Placement) || 'top' })
      }
      if (immediate) open()
      else timer.current = window.setTimeout(open, SHOW_DELAY)
    }

    const onOver = (e: PointerEvent) => {
      if (e.pointerType === 'touch') return
      const t = findTarget(e.target)
      if (t) show(t, false)
      else if (current.current) hide()
    }
    const onOut = (e: PointerEvent) => {
      const t = current.current
      if (t && !(e.relatedTarget instanceof Node && t.contains(e.relatedTarget))) hide()
    }
    const onFocusIn = (e: FocusEvent) => {
      const el = e.target as HTMLElement
      // マウスクリックでのフォーカスでは出さない（キーボード操作のときだけ）
      if (!el.matches?.(':focus-visible')) return
      const t = findTarget(el)
      if (t) show(t, true)
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') hide() }

    document.addEventListener('pointerover', onOver)
    document.addEventListener('pointerout', onOut)
    document.addEventListener('focusin', onFocusIn)
    document.addEventListener('focusout', hide)
    document.addEventListener('pointerdown', hide, true)
    document.addEventListener('keydown', onKey)
    window.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => {
      document.removeEventListener('pointerover', onOver)
      document.removeEventListener('pointerout', onOut)
      document.removeEventListener('focusin', onFocusIn)
      document.removeEventListener('focusout', hide)
      document.removeEventListener('pointerdown', hide, true)
      document.removeEventListener('keydown', onKey)
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('resize', hide)
      hide()
    }
  }, [])

  // 表示位置: 指定の向きに入らなければ反対側、画面の端からはみ出さないよう寄せる
  useEffect(() => {
    if (!tip || !boxRef.current) { setPos(null); return }
    const { width: w, height: h } = boxRef.current.getBoundingClientRect()
    const r = tip.rect
    const vw = window.innerWidth
    const vh = window.innerHeight
    let placement = tip.placement
    if (placement === 'top' && r.top - h - GAP < 0) placement = 'bottom'
    else if (placement === 'bottom' && r.bottom + h + GAP > vh) placement = 'top'
    else if (placement === 'right' && r.right + w + GAP > vw) placement = 'left'
    else if (placement === 'left' && r.left - w - GAP < 0) placement = 'right'
    let left: number
    let top: number
    if (placement === 'top' || placement === 'bottom') {
      left = r.left + r.width / 2 - w / 2
      top = placement === 'top' ? r.top - h - GAP : r.bottom + GAP
    } else {
      left = placement === 'right' ? r.right + GAP : r.left - w - GAP
      top = r.top + r.height / 2 - h / 2
    }
    left = Math.max(8, Math.min(left, vw - w - 8))
    top = Math.max(8, Math.min(top, vh - h - 8))
    setPos({ left, top, placement })
  }, [tip])

  if (!tip) return null
  return (
    <div
      ref={boxRef}
      role="tooltip"
      style={{ position: 'fixed', left: pos?.left ?? -9999, top: pos?.top ?? -9999, zIndex: 100, visibility: pos ? 'visible' : 'hidden' }}
      className="pointer-events-none max-w-xs px-3 py-2 rounded-lg bg-gray-800 text-white text-xs leading-relaxed shadow-lg whitespace-pre-line tooltip-in"
    >
      {tip.text}
    </div>
  )
}
