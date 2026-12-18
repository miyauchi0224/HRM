'use client'
import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { clsx } from 'clsx'

/**
 * Tooltip（ツールチップ）= マウスカーソルを乗せたときに出る小さな説明ポップアップ。
 *
 * 使い方:
 *   <Tooltip content="この画面でできること">
 *     <button>ボタン</button>
 *   </Tooltip>
 *
 * 実装のポイント:
 * - createPortal で <body> 直下に描画する。
 *   → 親要素が overflow:auto（スクロール領域）でもポップアップが切り取られない。
 * - position:fixed + getBoundingClientRect() で「画面上の座標」を基準に配置する。
 * - キーボード操作（Tab でフォーカス）でも表示し、aria-describedby で
 *   スクリーンリーダー（画面読み上げソフト）にも説明文を伝える。
 */

type Placement = 'right' | 'top' | 'bottom'

type Props = {
  /** ポップアップに表示する説明文。空なら何も表示しない */
  content?: React.ReactNode
  /** 対象要素（この要素にカーソルを乗せると表示される） */
  children: React.ReactNode
  /** 表示位置（対象要素の 右 / 上 / 下） */
  placement?: Placement
  /** 表示までの待ち時間（ミリ秒）。通過しただけでチラつくのを防ぐ */
  delay?: number
  /** ラッパー要素に付ける追加クラス */
  className?: string
}

const GAP = 8 // 対象要素とポップアップの隙間(px)

export default function Tooltip({
  content, children, placement = 'right', delay = 300, className,
}: Props) {
  const id         = useId()                              // aria-describedby 用の一意なID
  const wrapperRef = useRef<HTMLDivElement>(null)
  const timerRef   = useRef<ReturnType<typeof setTimeout>>()
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null) // null = 非表示

  // 対象要素の位置からポップアップの基準座標を計算して表示する
  const show = () => {
    clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => {
      const rect = wrapperRef.current?.getBoundingClientRect()
      if (!rect) return
      if (placement === 'right') {
        setPos({ top: rect.top + rect.height / 2, left: rect.right + GAP })
      } else if (placement === 'top') {
        setPos({ top: rect.top - GAP, left: rect.left + rect.width / 2 })
      } else {
        setPos({ top: rect.bottom + GAP, left: rect.left + rect.width / 2 })
      }
    }, delay)
  }

  const hide = () => {
    clearTimeout(timerRef.current)
    setPos(null)
  }

  // 表示中: Esc キーで閉じる / スクロールされたら位置がずれるので閉じる
  useEffect(() => {
    if (!pos) return
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') hide() }
    window.addEventListener('keydown', onKey)
    window.addEventListener('scroll', hide, true) // true = 子要素のスクロールも拾う
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('scroll', hide, true)
    }
  }, [pos])

  // アンマウント（画面から消える）時にタイマーを後始末
  useEffect(() => () => clearTimeout(timerRef.current), [])

  if (!content) return <>{children}</>

  // 基準座標からの「ずらし方」を placement ごとに切り替える
  const transform = {
    right:  'translateY(-50%)',        // 縦方向の中央揃え
    top:    'translate(-50%, -100%)',  // 横中央揃え + 自分の高さ分だけ上へ
    bottom: 'translateX(-50%)',        // 横中央揃え
  }[placement]

  return (
    <div
      ref={wrapperRef}
      className={className}
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={hide}
      onClick={hide}
      aria-describedby={pos ? id : undefined}
    >
      {children}
      {pos && createPortal(
        <div
          id={id}
          role="tooltip"
          style={{ position: 'fixed', top: pos.top, left: pos.left, transform }}
          className={clsx(
            'z-[1000] max-w-xs px-3 py-2 rounded-lg shadow-lg pointer-events-none',
            'bg-gray-800 text-white text-xs leading-relaxed border border-gray-600',
          )}
        >
          {content}
        </div>,
        document.body,
      )}
    </div>
  )
}
