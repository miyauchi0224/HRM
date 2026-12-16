/**
 * 入力補完用のあいまい一致
 *
 * - 全角・半角（ＡＢＣ / ABC、ｶﾅ / カナ）を同一視する（NFKC 正規化）
 * - ひらがなとカタカナを同一視する（「さとう」で「サトウ」に一致）
 * - 大文字・小文字、空白を無視する
 * - 空白区切りで複数語を入れると、すべての語を含むものだけに絞る（「開発 佐藤」）
 */
export function normalize(s: string | null | undefined): string {
  if (!s) return ''
  return s
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[ぁ-ゖ]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 0x60))
    .replace(/\s+/g, '')
}

function tokens(query: string): string[] {
  return query.normalize('NFKC').split(/\s+/).map(normalize).filter(Boolean)
}

/**
 * 一致度を返す。一致しない場合は -1。
 * 大きいほど上位に並べる（前方一致 > 部分一致、先頭の項目ほど重い）。
 */
export function matchScore(query: string, fields: (string | null | undefined)[]): number {
  const qs = tokens(query)
  if (qs.length === 0) return 0
  const norm = fields.map(normalize)
  let score = 0
  for (const q of qs) {
    let best = -1
    norm.forEach((f, i) => {
      if (!f) return
      const idx = f.indexOf(q)
      if (idx < 0) return
      const weight = (idx === 0 ? 100 : 50) - i * 5
      if (weight > best) best = weight
    })
    if (best < 0) return -1
    score += best
  }
  return score
}

/** fields で絞り込み、一致度順に並べ替える（同点は元の順序を保つ） */
export function filterAndRank<T>(items: T[], query: string, fields: (item: T) => (string | null | undefined)[]): T[] {
  if (!query.trim()) return items
  return items
    .map((item, i) => ({ item, i, s: matchScore(query, fields(item)) }))
    .filter((x) => x.s >= 0)
    .sort((a, b) => b.s - a.s || a.i - b.i)
    .map((x) => x.item)
}

/**
 * 連番の次の番号を接頭辞ごとに返す（PC-0012 があれば PC-0013、PJ-2026-003 があれば PJ-2026-004）。
 * 資産番号・件番などの入力補完に使う。
 */
export function nextSequenceNumbers(codes: (string | null | undefined)[], hint = '次の番号') {
  const max = new Map<string, { n: number; width: number }>()
  codes.forEach((code) => {
    const m = code?.match(/^(.*?)(\d+)$/)
    if (!m) return
    const cur = max.get(m[1])
    const n = Number(m[2])
    if (!cur || n > cur.n) max.set(m[1], { n, width: m[2].length })
  })
  return [...max.entries()].map(([prefix, { n, width }]) => ({
    value: `${prefix}${String(n + 1).padStart(width, '0')}`,
    hint,
  }))
}
