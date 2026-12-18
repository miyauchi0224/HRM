// 経営管理（PL・BS）画面で共通に使う型と小さな関数

/** レポートの列（期間） */
export type Period = { key: string; label: string; is_future: boolean }

/**
 * レポートの行
 * kind: heading（見出し） / section（区分の小計） / detail（科目の内訳）
 *       / profit（利益） / total（合計） / derived（差額で算出）
 */
export type ReportRow = {
  key: string
  label: string
  kind: 'heading' | 'section' | 'detail' | 'profit' | 'total' | 'derived'
  values: number[]
  auto: boolean   // 経費申請・給与明細・資産台帳から自動集計した科目か
}

export type Report = {
  report: 'pl' | 'bs'
  fiscal_year: number
  unit: 'month' | 'year'
  periods: Period[]
  rows: ReportRow[]
}

/** 金額を「¥1,234,567」形式にする。マイナスは会計の慣例に合わせて △ を付ける */
export function formatYen(v: number): string {
  const abs = Math.abs(Math.round(v)).toLocaleString('ja-JP')
  return v < 0 ? `△¥${abs}` : `¥${abs}`
}

/** グラフの目盛り用に、金額を「万」「億」単位の短い表記にする */
export function formatYenCompact(v: number): string {
  const abs = Math.abs(v)
  const sign = v < 0 ? '△' : ''
  // toLocaleString で不要な小数の 0 を落とす（例: 1.50 → 1.5）
  const num = (n: number) => n.toLocaleString('ja-JP', { maximumFractionDigits: 2 })
  if (abs >= 1e8) return `${sign}${num(abs / 1e8)}億`
  if (abs >= 1e4) return `${sign}${num(abs / 1e4)}万`
  return `${sign}${num(abs)}`
}

/** 今日が属する会計年度（4月始まり）。例: 2027年3月 → 2026 */
export function currentFiscalYear(): number {
  const now = new Date()
  return now.getMonth() + 1 >= 4 ? now.getFullYear() : now.getFullYear() - 1
}

/** レポートから、指定した key の行の値（期間ごとの配列）を取り出す */
export function rowValues(report: Report | undefined, key: string): number[] {
  return report?.rows.find((r) => r.key === key)?.values ?? []
}

/** API のエラー応答から、画面に出すメッセージを取り出す */
export function errorMessage(err: any): string {
  const data = err?.response?.data
  if (!data) return '通信エラーが発生しました'
  if (typeof data === 'string') return data
  if (data.detail) return data.detail
  // DRF の入力エラーは { 項目名: [メッセージ] } の形で返る
  return Object.values(data).flat().join(' ')
}

// PL の区分（バックエンドの FinanceEntry.Category と同じ並び）
export const ENTRY_CATEGORIES: { value: string; label: string; examples: string[] }[] = [
  { value: 'sales',          label: '売上高',               examples: ['受託開発', '保守運用', '製品販売'] },
  { value: 'cogs',           label: '売上原価',             examples: ['外注費', '仕入高', '材料費'] },
  { value: 'sga',            label: '販売費及び一般管理費', examples: ['地代家賃', '水道光熱費', '通信費', '広告宣伝費', '支払手数料', '法定福利費'] },
  { value: 'non_op_income',  label: '営業外収益',           examples: ['受取利息', '雑収入'] },
  { value: 'non_op_expense', label: '営業外費用',           examples: ['支払利息', '雑損失'] },
  { value: 'extra_income',   label: '特別利益',             examples: ['固定資産売却益'] },
  { value: 'extra_loss',     label: '特別損失',             examples: ['固定資産除却損'] },
  { value: 'tax',            label: '法人税等',             examples: ['法人税、住民税及び事業税'] },
]

// BS の区分（バックエンドの BalanceItem.Category と同じ並び）
export const BALANCE_CATEGORIES: { value: string; label: string; examples: string[] }[] = [
  { value: 'current_asset',     label: '流動資産', examples: ['現金預金', '売掛金', '棚卸資産'] },
  { value: 'fixed_asset',       label: '固定資産', examples: ['ソフトウェア', '敷金・保証金', '投資有価証券'] },
  { value: 'current_liability', label: '流動負債', examples: ['買掛金', '未払金', '短期借入金', '預り金'] },
  { value: 'fixed_liability',   label: '固定負債', examples: ['長期借入金'] },
  { value: 'capital',           label: '資本金等', examples: ['資本金', '資本剰余金'] },
]
