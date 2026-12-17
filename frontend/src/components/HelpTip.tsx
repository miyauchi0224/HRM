import { HelpCircle } from 'lucide-react'

/**
 * 項目名の横に置く「?」アイコン。マウスを当てる・Tab でフォーカスすると説明を表示する。
 * （表示は TooltipLayer が行う）
 *
 *   <label>日数 <HelpTip text="半日の場合は 0.5 と入力します" /></label>
 */
export default function HelpTip({
  text, placement, size = 14, className = '',
}: {
  text: string
  placement?: 'top' | 'bottom' | 'right' | 'left'
  size?: number
  className?: string
}) {
  return (
    <span
      role="img"
      tabIndex={0}
      aria-label={`ヘルプ: ${text}`}
      data-tip={text}
      data-tip-placement={placement}
      className={`inline-flex align-middle text-gray-400 hover:text-blue-500 focus:text-blue-500 cursor-help ml-1 ${className}`}
      onClick={(e) => e.preventDefault()}
    >
      <HelpCircle size={size} aria-hidden />
    </span>
  )
}
