'use client'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

/**
 * HelpTooltipLayer = 画面全体の「簡易ヘルプ」表示係。
 *
 * 使い方（各画面側）: 要素に data-help 属性を付けるだけ。
 *   <button data-help="今月の勤怠をExcelで出力します">エクスポート</button>
 *
 * 仕組み（イベント委譲 / event delegation）:
 * - ボタン1個ずつにイベントを付けるのではなく、document（ページ全体）に
 *   1つだけリスナーを付け、「カーソルの下に data-help を持つ要素があるか」を調べる。
 * - そのためボタンを div で包む必要がなく、既存のレイアウトを崩さない。
 * - このコンポーネントは providers.tsx で1回だけ配置する。
 */

const DELAY     = 400  // 表示までの待ち時間(ms)。通過しただけでチラつくのを防ぐ
const GAP       = 8    // 対象要素とポップアップの隙間(px)
const MAX_WIDTH = 320  // ポップアップの最大幅(px)
const TOOLTIP_ID = 'help-tooltip'

type State = { text: string; top: number; left: number; above: boolean }

export default function HelpTooltipLayer() {
  const [tip, setTip] = useState<State | null>(null)       // null = 非表示
  const currentRef = useRef<HTMLElement | null>(null)      // いま対象にしている要素
  const timerRef   = useRef<ReturnType<typeof setTimeout>>()

  useEffect(() => {
    // 非表示にして、対象要素に付けた aria 属性も元に戻す
    const hide = () => {
      clearTimeout(timerRef.current)
      currentRef.current?.removeAttribute('aria-describedby')
      currentRef.current = null
      setTip(null)
    }

    // el の位置からポップアップの座標を計算して、少し待ってから表示する
    const schedule = (el: HTMLElement) => {
      hide()
      currentRef.current = el
      timerRef.current = setTimeout(() => {
        const text = el.getAttribute('data-help')
        if (!text || !el.isConnected) return // 待っている間に要素が消えた場合は何もしない
        const rect = el.getBoundingClientRect()

        // 上に十分な余白があれば上に、無ければ下に表示する
        const above = rect.top > 90
        // 横位置は要素の中央。ただし画面の左右からはみ出さないように範囲を制限する
        const half = Math.min(MAX_WIDTH, window.innerWidth - 16) / 2
        const center = rect.left + rect.width / 2
        const left = Math.max(half + 8, Math.min(center, window.innerWidth - half - 8))

        // スクリーンリーダー（画面読み上げソフト）にも説明文を伝える
        el.setAttribute('aria-describedby', TOOLTIP_ID)
        setTip({ text, left, above, top: above ? rect.top - GAP : rect.bottom + GAP })
      }, DELAY)
    }

    // イベントが起きた場所から親方向にたどり、data-help を持つ最も近い要素を探す
    const findTarget = (node: EventTarget | null) =>
      node instanceof Element ? (node.closest('[data-help]') as HTMLElement | null) : null

    const onOver = (e: Event) => {
      const el = findTarget(e.target)
      if (el === currentRef.current) return // 同じ要素の中を動いているだけ
      if (el) schedule(el); else hide()
    }
    const onOut = (e: MouseEvent | FocusEvent) => {
      const cur = currentRef.current
      // 移動先がまだ同じ要素の中なら閉じない
      if (cur && e.relatedTarget instanceof Node && cur.contains(e.relatedTarget)) return
      hide()
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') hide() }

    document.addEventListener('mouseover', onOver)
    document.addEventListener('mouseout', onOut)
    document.addEventListener('focusin', onOver)    // Tab キーでのフォーカスでも表示
    document.addEventListener('focusout', onOut)
    document.addEventListener('mousedown', hide)    // クリックしたら閉じる
    document.addEventListener('keydown', onKey)
    window.addEventListener('scroll', hide, true)   // スクロールで位置がずれるので閉じる
    return () => {
      hide()
      document.removeEventListener('mouseover', onOver)
      document.removeEventListener('mouseout', onOut)
      document.removeEventListener('focusin', onOver)
      document.removeEventListener('focusout', onOut)
      document.removeEventListener('mousedown', hide)
      document.removeEventListener('keydown', onKey)
      window.removeEventListener('scroll', hide, true)
    }
  }, [])

  if (!tip) return null

  // createPortal で <body> 直下に描画 → モーダルやスクロール領域に切り取られない
  return createPortal(
    <div
      id={TOOLTIP_ID}
      role="tooltip"
      style={{
        position: 'fixed',
        top: tip.top,
        left: tip.left,
        maxWidth: MAX_WIDTH,
        transform: tip.above ? 'translate(-50%, -100%)' : 'translateX(-50%)',
      }}
      className="z-[1000] px-3 py-2 rounded-lg shadow-lg pointer-events-none bg-gray-800 text-white text-xs leading-relaxed border border-gray-600 whitespace-pre-line"
    >
      {tip.text}
    </div>,
    document.body,
  )
}
