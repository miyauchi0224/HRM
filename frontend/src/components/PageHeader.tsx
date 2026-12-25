'use client'
import Link from 'next/link'
import clsx from 'clsx'
import { ChevronLeft, type LucideIcon } from 'lucide-react'

interface Props {
  /** 見出しの左に出すアイコン（lucide-react） */
  icon?: LucideIcon
  title: React.ReactNode
  /** タイトルの下に出す 1 行の説明 */
  description?: React.ReactNode
  /** 右側に並べるボタンなど。よく使う操作（青いボタン）を一番右に置く */
  actions?: React.ReactNode
  /** タイトルの横に出す件数バッジなど */
  badge?: React.ReactNode
  /** 一覧へ戻るリンク（詳細画面用） */
  back?: { href: string; label: string }
  className?: string
}

/**
 * 各画面の見出し。アイコン・タイトル・説明・操作ボタンの並びと余白をすべての画面で揃える。
 * 幅が足りないときは、タイトルを折り返さずにボタンのほうを次の行へ回す。
 */
export default function PageHeader({ icon: Icon, title, description, actions, badge, back, className }: Props) {
  return (
    <header className={clsx('mb-6', className)}>
      {back && (
        <Link
          href={back.href}
          className="inline-flex items-center gap-0.5 text-sm text-gray-500 hover:text-gray-800 mb-3 -ml-1"
        >
          <ChevronLeft size={16} /> {back.label}
        </Link>
      )}
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div className="flex items-center gap-3 min-w-0">
          {Icon && (
            <div className="w-10 h-10 shrink-0 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center">
              <Icon size={20} aria-hidden />
            </div>
          )}
          <div className="min-w-0">
            <h1 className="text-xl md:text-2xl font-bold text-gray-800 leading-tight flex items-center gap-2 flex-wrap">
              {title}
              {badge}
            </h1>
            {description && <p className="text-sm text-gray-500 mt-1">{description}</p>}
          </div>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </header>
  )
}
