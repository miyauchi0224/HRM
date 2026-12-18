'use client'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useAuthStore } from '@/lib/store'
import { logout } from '@/lib/auth'
import {
  Home, Clock, Calendar, Target, Users, DollarSign,
  Receipt, Award, Bell, Settings, LogOut, Building2,
  CheckSquare, Newspaper, Calculator, FileText, MessageSquare,
  UserPlus, Package, BarChart2, Star, BookOpen, Bot,
  FolderOpen, ClipboardList, HeartPulse, GanttChartSquare, ShieldAlert, Landmark, ScrollText,
} from 'lucide-react'
import { clsx } from 'clsx'
import Tooltip from '@/components/ui/Tooltip'

type NavItem = { href: string; label: string; icon: React.ElementType }

// メニューにマウスカーソルを乗せたときに表示する簡易ヘルプ（何ができるか）。
// キーはメニューの表示名（label）。メニューを追加したらここにも1行追加する。
const NAV_HELP: Record<string, string> = {
  'ホーム':             '最新のお知らせやイントラ記事を確認できます。',
  'ダッシュボード':     '出勤・退勤の打刻、今月の勤務状況、TODO、カレンダー、最近のイントラ記事をまとめて確認できます。',
  '出退勤管理':         '出勤・退勤の打刻、勤怠の確認と編集、プロジェクトごとの作業時間の入力、作業表（XLSX/CSV/PDF）の出力・取込ができます。',
  '有給・休暇':         '有給休暇などの申請と、残日数・申請状況の確認ができます。',
  '給与明細':           '毎月の給与明細を確認し、PDFなどでダウンロードできます。',
  '経費申請':           '交通費や立替経費を、領収書を添付して申請できます。過去の申請履歴も確認できます。',
  '電子稟議':           '稟議書の起案（見積書などの添付可）と、承認フローの進み具合の確認、承認・却下ができます。',
  'ストレスチェック':   'ストレスチェックに回答し、結果を確認できます。',
  '通知':               '承認依頼やお知らせなど、自分宛ての通知を確認できます。',
  'チャット':           '社員同士の個別・グループチャットと、ファイルの共有ができます。',
  'TODO／日報':         'TODOをカンバン（未着手・作業中・実施済み）で管理し、日報を作成・提出できます。',
  '目標管理/月報':      '半期ごとの目標と達成水準を登録して上司に申請し、月報で進み具合を報告できます。',
  '360度評価':          '上司・同僚・部下など、複数の立場から5段階で相互に評価できます。',
  '取得資格登録':       '取得した資格や有効期限を登録し、認定証・領収書を添付できます。',
  '研修・e-Learning':   '研修コースの受講、教材の閲覧、理解度確認テストの受験ができます。',
  'イントラ':           '社内記事の閲覧と、記事の作成・投稿申請ができます。',
  'プロジェクト管理':   'プロジェクトの登録と、作業チケット・ガントチャート（工程表）での進み具合の管理ができます。',
  'ドキュメント':       '社内文書をアップロードし、公開範囲を決めて共有できます。',
  'オンボーディング':   '入社時の手続きや、やることリストの進み具合を確認できます。',
  'AIアシスタント':     'AIに質問したり、日報・月報などの文章作成を手伝ってもらえます（自分のAPIキーの登録が必要です）。',
  '社員情報':           '社員の連絡先・所属などの確認、社員の追加、自分の情報の編集ができます。',
  '組織図':             '部署と上司・部下の関係を、図で確認できます。',
  '36協定状況':         '36協定（時間外労働の上限ルール）に対する、残業時間の状況を確認できます。',
  'コンプライアンス':   '労務管理のチェックリストで、法令順守の対応状況を確認・記録できます。',
  '採用管理':           '求人の作成と、応募者の選考状況の管理ができます。',
  '分析ダッシュボード': '勤怠や人員などの人事データを、グラフで分析できます。',
  '資産管理':           'PCなどの情報機器の登録・編集と、CSVでの一括登録ができます。',
  '経営管理（PL・BS）': '売上・経費・資産を集計し、PL（損益計算書）とBS（貸借対照表）を月次・年次で確認できます。推移のグラフも表示します。',
  '給与計算':           '締め日の設定、給与計算の実行、明細の修正と、CSV/XLSX/PDFでの出力ができます。',
  'システムログ':       '社員がいつログインしたか、どんな操作をしたかを、グラフと表で確認できます。CSV・Excelでの出力もできます。',
  '管理サイト':         'アカウントやマスタデータを直接管理する、システム管理者向けの画面を新しいタブで開きます。',
  '設定':               'パスワードやAIのAPIキーなど、自分のアカウントの設定を変更できます。',
  'ログアウト':         'システムからログアウトして、ログイン画面に戻ります。',
}

const ADMIN_URL = (process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8000') + '/admin/'

// ロール判定
const SUPERVISOR_ROLES = ['supervisor', 'manager', 'hr', 'accounting', 'admin']
const ACCOUNTING_ROLES = ['accounting', 'hr', 'admin']
const HR_ROLES         = ['hr', 'admin']
const MANAGER_ROLES    = ['manager', 'hr', 'accounting', 'admin']

export default function Sidebar() {
  const pathname     = usePathname()
  const user         = useAuthStore((s) => s.user)
  const role         = user?.role ?? 'employee'
  const isCustomer   = role === 'customer'
  const isSupervisor = SUPERVISOR_ROLES.includes(role)
  const isManager    = MANAGER_ROLES.includes(role)
  const isAccounting = ACCOUNTING_ROLES.includes(role)
  const isHR         = HR_ROLES.includes(role)
  const isAdmin      = role === 'admin'

  const active = (href: string) =>
    href === '/' ? pathname === '/' : pathname.startsWith(href)

  if (isCustomer) {
    return (
      <aside className="w-60 bg-gray-900 text-white flex flex-col min-h-screen">
        <SidebarHeader user={user} role={role} />
        <nav className="flex-1 p-2 space-y-0.5 overflow-y-auto">
          <NavLink href="/"              label="ホーム"   icon={Home}      active={active('/')} />
          <NavLink href="/intra"         label="イントラ" icon={Newspaper} active={active('/intra')} />
          <NavLink href="/notifications" label="通知"     icon={Bell}      active={active('/notifications')} />
        </nav>
        <SidebarFooter pathname={pathname} />
      </aside>
    )
  }

  return (
    <aside className="w-60 bg-gray-900 text-white flex flex-col min-h-screen">
      <SidebarHeader user={user} role={role} />

      <nav className="flex-1 p-2 overflow-y-auto space-y-0.5">
        {/* ━━━ 社員の機能・基本機能 ━━━ */}
        <SectionLabel>社員の機能・基本機能</SectionLabel>
        <NavLink href="/"              label="ダッシュボード"    icon={Home}          active={active('/')} />
        <NavLink href="/attendance"    label="出退勤管理"        icon={Clock}         active={active('/attendance')} />
        <NavLink href="/leave"         label="有給・休暇"        icon={Calendar}      active={active('/leave')} />
        <NavLink href="/salary"        label="給与明細"          icon={DollarSign}    active={active('/salary')} />
        <NavLink href="/expense"       label="経費申請"          icon={Receipt}       active={active('/expense')} />
        <NavLink href="/approval"      label="電子稟議"          icon={FileText}      active={active('/approval')} />
        <NavLink href="/stress-check"  label="ストレスチェック"  icon={HeartPulse}    active={active('/stress-check')} />
        <NavLink href="/notifications" label="通知"              icon={Bell}          active={active('/notifications')} />
        <NavLink href="/chat"          label="チャット"          icon={MessageSquare} active={active('/chat')} />

        {/* ━━━ 業務・スキル ━━━ */}
        <SectionLabel>業務・スキル</SectionLabel>
        <NavLink href="/todo"       label="TODO／日報"        icon={CheckSquare} active={active('/todo')} />
        <NavLink href="/mbo"        label="目標管理/月報"     icon={Target}      active={active('/mbo')} />
        <NavLink href="/evaluation" label="360度評価"         icon={Star}        active={active('/evaluation')} />
        <NavLink href="/skills"     label="取得資格登録"      icon={Award}       active={active('/skills')} />
        <NavLink href="/learning"   label="研修・e-Learning"  icon={BookOpen}    active={active('/learning')} />
        <NavLink href="/intra"      label="イントラ"          icon={Newspaper}   active={active('/intra')} />

        {/* ━━━ プロジェクト・ドキュメント ━━━ */}
        <SectionLabel>プロジェクト・ドキュメント</SectionLabel>
        <NavLink href="/project"    label="プロジェクト管理"  icon={GanttChartSquare} active={active('/project')} />
        <NavLink href="/documents"  label="ドキュメント"      icon={FolderOpen}       active={active('/documents')} />
        <NavLink href="/onboarding" label="オンボーディング"  icon={ClipboardList}    active={active('/onboarding')} />
        <NavLink href="/ai"         label="AIアシスタント"    icon={Bot}              active={active('/ai')} />

        {/* ━━━ 社員 ━━━ */}
        {(isHR || isManager || isSupervisor) && (
          <>
            <SectionLabel>社員</SectionLabel>
            <NavLink href="/employees"           label="社員情報" icon={Users}     active={active('/employees')} />
            <NavLink href="/employees/org-chart" label="組織図"   icon={Building2} active={active('/employees/org-chart')} />
          </>
        )}

        {/* ━━━ 労務部 ━━━ */}
        {isHR && (
          <>
            <SectionLabel>管理部門（労務部）</SectionLabel>
            <NavLink href="/attendance"   label="36協定状況"       icon={ShieldAlert}  active={active('/attendance')} />
            <NavLink href="/compliance"   label="コンプライアンス" icon={CheckSquare}  active={active('/compliance')} />
          </>
        )}

        {/* ━━━ 人事部 ━━━ */}
        {isHR && (
          <>
            <SectionLabel>管理部門（人事部）</SectionLabel>
            <NavLink href="/recruitment"  label="採用管理"           icon={UserPlus}  active={active('/recruitment')} />
            <NavLink href="/analytics"    label="分析ダッシュボード" icon={BarChart2} active={active('/analytics')} />
          </>
        )}

        {/* ━━━ 管理職 ━━━ */}
        {isManager && (
          <>
            <SectionLabel>管理部門（管理職）</SectionLabel>
            <NavLink href="/assets" label="資産管理" icon={Package} active={active('/assets')} />
            <NavLink href="/finance" label="経営管理（PL・BS）" icon={Landmark} active={active('/finance')} />
          </>
        )}

        {/* ━━━ 経理部 ━━━ */}
        {isAccounting && (
          <>
            <SectionLabel>管理部門（経理職）</SectionLabel>
            <NavLink href="/salary/manage" label="給与計算" icon={Calculator} active={active('/salary/manage')} />
          </>
        )}

        {/* ━━━ システム管理 ━━━ */}
        {isAdmin && (
          <>
            <SectionLabel>システム管理機能</SectionLabel>
            <NavLink href="/system-logs" label="システムログ" icon={ScrollText} active={active('/system-logs')} />
            <Tooltip content={NAV_HELP['管理サイト']}>
              <a
                href={ADMIN_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-2 px-3 py-2 rounded-lg transition-colors text-sm text-gray-400 hover:text-white hover:bg-gray-700"
              >
                <Settings size={16} />
                管理サイト
              </a>
            </Tooltip>
          </>
        )}
      </nav>

      <SidebarFooter pathname={pathname} />
    </aside>
  )
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div className="pt-4 pb-1 px-2">
      <p className="text-xs font-semibold text-gray-500 tracking-wider uppercase">{children}</p>
    </div>
  )
}

function SidebarHeader({ user, role }: { user: any; role: string }) {
  return (
    <>
      <div className="p-4 border-b border-gray-700">
        <h1 className="text-lg font-bold">HRM</h1>
        <p className="text-xs text-gray-400 mt-0.5">人事管理システム</p>
      </div>
      <div className="p-4 border-b border-gray-700">
        <p className="text-sm font-medium truncate">{user?.full_name ?? user?.email}</p>
        <p className="text-xs text-gray-400 mt-0.5">{roleLabel(role)}</p>
      </div>
    </>
  )
}

function SidebarFooter({ pathname }: { pathname: string }) {
  return (
    <div className="p-2 border-t border-gray-700 space-y-0.5">
      <NavLink href="/settings" label="設定" icon={Settings} active={pathname === '/settings'} />
      <Tooltip content={NAV_HELP['ログアウト']}>
        <button
          onClick={logout}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-gray-400 hover:text-white hover:bg-gray-700 transition-colors text-sm"
        >
          <LogOut size={16} />
          ログアウト
        </button>
      </Tooltip>
    </div>
  )
}

function NavLink({ href, label, icon: Icon, active }: {
  href: string; label: string; icon: React.ElementType; active: boolean
}) {
  // NAV_HELP に説明文があれば、カーソルを乗せたときに右側へポップアップ表示する
  return (
    <Tooltip content={NAV_HELP[label]}>
      <Link
        href={href}
        className={clsx(
          'flex items-center gap-2 px-3 py-2 rounded-lg transition-colors text-sm',
          active
            ? 'bg-blue-600 text-white'
            : 'text-gray-400 hover:text-white hover:bg-gray-700'
        )}
      >
        <Icon size={16} />
        {label}
      </Link>
    </Tooltip>
  )
}

function roleLabel(role?: string) {
  const map: Record<string, string> = {
    employee:   '社員',
    supervisor: '上司',
    manager:    '管理職',
    hr:         '人事',
    accounting: '経理',
    admin:      'システム管理者',
    customer:   '顧客',
  }
  return map[role ?? ''] ?? ''
}
