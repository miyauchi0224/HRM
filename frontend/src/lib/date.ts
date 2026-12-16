/**
 * ブラウザのローカル時刻（日本時間）で日付文字列を作る。
 *
 * Date#toISOString() は UTC なので、日本時間の 0:00〜8:59 に使うと前日の日付になる。
 * 「今日」「今月」を API に送る・入力欄の初期値にするときは、こちらを使う。
 */
const pad = (n: number) => String(n).padStart(2, '0')

/** YYYY-MM-DD（ローカル日付） */
export function localDate(d: Date = new Date()): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

/** YYYY-MM（ローカルの年月） */
export function localMonth(d: Date = new Date()): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}`
}
