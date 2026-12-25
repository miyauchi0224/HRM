'use client'
import { Suspense, useEffect, useState } from 'react'
import Link from 'next/link'
import { usePathname, useRouter } from 'next/navigation'
import { Clock, Menu } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import Sidebar from '@/components/layout/Sidebar'
import { useAuthStore } from '@/lib/store'
import api from '@/lib/api'
import InitialPasswordChangeModal from '@/components/InitialPasswordChangeModal'
import { localMonth } from '@/lib/date'

/**
 * 画面いっぱいを使うアプリ型の画面（チャット・プロジェクト・記事エディタ）。
 * 余白を付けず、画面の高さちょうどに収める。それ以外の画面は共通の余白と最大幅で揃える。
 */
const FULL_BLEED = ['/chat', '/project', '/intra/new']

export default function MainLayout({ children }: { children: React.ReactNode }) {
  const { user, setUser } = useAuthStore()
  const router      = useRouter()
  const pathname    = usePathname()
  const queryClient = useQueryClient()
  const [menuOpen, setMenuOpen] = useState(false)
  const fullBleed = FULL_BLEED.some((p) => pathname === p || pathname?.startsWith(p + '/'))

  // 画面を移動したらスマホ用メニューを閉じる
  useEffect(() => { setMenuOpen(false) }, [pathname])

  useEffect(() => {
    // ログイン状態は HttpOnly Cookie にあるため、/auth/me/ の結果で判断する
    if (!user) {
      api.get('/api/v1/auth/me/', { skipAuthRedirect: true }).then(({ data }) => {
        setUser({
          id:         data.id,
          email:      data.email,
          role:       data.role,
          full_name:  data.full_name ?? data.email,
          department: data.department,
          must_change_password: data.must_change_password,
        })

        // ユーザー情報取得後、よく使う共通データをバックグラウンドでプリフェッチ
        // → 各ページに遷移した時点でキャッシュが温まっており即座に表示される
        const role = data.role
        queryClient.prefetchQuery({
          queryKey: ['notifications'],
          queryFn:  () => api.get('/api/v1/notifications/').then((r) => r.data),
          staleTime: 5 * 60 * 1000,
        })
        // 顧客以外は勤怠・プロジェクトもプリフェッチ
        if (role !== 'customer') {
          const ym = localMonth()
          queryClient.prefetchQuery({
            queryKey: ['attendance', ym],
            queryFn:  () => api.get(`/api/v1/attendance/?year_month=${ym}`).then((r) => r.data.results ?? r.data),
            staleTime: 5 * 60 * 1000,
          })
          queryClient.prefetchQuery({
            queryKey: ['projects'],
            queryFn:  () => api.get('/api/v1/attendance/projects/').then((r) => r.data.results ?? r.data),
            staleTime: 5 * 60 * 1000,
          })
        }
      }).catch(() => {
        // 未ログイン・ログイン期限切れ
        router.replace('/login')
      })
    }
  }, [])

  return (
    <div className="flex min-h-screen bg-gray-50">
      {/* PC: 常に表示 */}
      <div className="hidden md:flex">
        <Suspense fallback={<div className="w-60 bg-gray-900" />}>
          <Sidebar />
        </Suspense>
      </div>

      {/* スマホ: メニューボタンで開くドロワー */}
      {menuOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div className="absolute inset-0 bg-black/40" onClick={() => setMenuOpen(false)} />
          <div className="relative z-10 overflow-y-auto">
            <Suspense fallback={null}>
              <Sidebar />
            </Suspense>
          </div>
        </div>
      )}

      <div className={fullBleed ? 'flex-1 min-w-0 flex flex-col h-[100dvh] sticky top-0' : 'flex-1 min-w-0 flex flex-col'}>
        <header className="md:hidden sticky top-0 z-30 flex items-center gap-3 bg-gray-900 text-white px-4 py-3">
          <button onClick={() => setMenuOpen(true)} aria-label="メニューを開く">
            <Menu size={22} />
          </button>
          <span className="font-bold">HRM</span>
          <Link href="/clock" className="ml-auto flex items-center gap-1 text-sm bg-blue-600 px-3 py-1.5 rounded-lg">
            <Clock size={14} /> 打刻
          </Link>
        </header>
        {fullBleed ? (
          <main className="flex-1 min-h-0 overflow-hidden">
            <Suspense fallback={null}>{children}</Suspense>
          </main>
        ) : (
          <main className="flex-1 px-4 py-5 md:px-8 md:py-7">
            <div className="mx-auto w-full max-w-[1400px]">
              <Suspense fallback={null}>{children}</Suspense>
            </div>
          </main>
        )}
      </div>

      {/* 初回ログイン（初期パスワードのまま）の場合は、変更するまで操作できない */}
      {user?.must_change_password && <InitialPasswordChangeModal />}
    </div>
  )
}
