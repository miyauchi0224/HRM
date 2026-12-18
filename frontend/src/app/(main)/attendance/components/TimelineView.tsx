'use client'
import { useRef, useState, useEffect } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import api from '@/lib/api'
import { X } from 'lucide-react'

// ── グリッド定数 ────────────────────────────────────────────────
const SLOT_MIN    = 30               // 1スロット = 30分
const SLOT_W      = 40               // 1スロットの幅 (px)
const ROW_H       = 40               // 1行の高さ (px)
const LABEL_W     = 88               // 日付ラベル列の幅 (px)
const TOTAL_SLOTS = (24 * 60) / SLOT_MIN  // 48スロット (0〜24時)

const DAY_JP = ['日', '月', '火', '水', '木', '金', '土']

// ── ユーティリティ ───────────────────────────────────────────────

/** スロットインデックス → "HH:MM" 文字列 */
function slotToTime(slot: number): string {
  const h = Math.floor((slot * SLOT_MIN) / 60)
  const m = (slot * SLOT_MIN) % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`
}

/** "HH:MM" → 最近傍の30分スロットインデックス */
function timeToSlot(t: string): number {
  const [h, m] = t.split(':').map(Number)
  return Math.round((h * 60 + m) / SLOT_MIN)
}

/** "YYYY-MM" から月内の全日付文字列 ["YYYY-MM-DD", ...] を生成 */
function daysInMonth(ym: string): string[] {
  const [y, m] = ym.split('-').map(Number)
  const last = new Date(y, m, 0).getDate()
  return Array.from({ length: last }, (_, i) =>
    `${ym}-${String(i + 1).padStart(2, '0')}`)
}

// ── 型定義 ──────────────────────────────────────────────────────

interface Props {
  records:    any[]
  projects:   any[]
  yearMonth:  string
  holidayMap: Record<string, string>
}

/** ドラッグ中の状態 */
interface DragState {
  date:      string
  startSlot: number
  endSlot:   number
}

/** モーダルに渡すデータ */
interface ModalData {
  date:             string
  clockIn:          string
  clockOut:         string
  projectId:        string
  existingRecordId: string | null
}

// ── メインコンポーネント ─────────────────────────────────────────

export default function TimelineView({ records, projects, yearMonth, holidayMap }: Props) {
  const qc        = useQueryClient()
  const scrollRef = useRef<HTMLDivElement>(null)

  // dragRef: イベントハンドラ内でのクロージャ問題を避けるため useRef で保持
  const dragRef   = useRef<DragState | null>(null)
  const [drag, setDrag]   = useState<DragState | null>(null)
  const [modal, setModal] = useState<ModalData | null>(null)

  const days      = daysInMonth(yearMonth)
  // date → レコード のマップ（APIレスポンスから変換）
  const recordMap = Object.fromEntries(records.map((r: any) => [r.date, r]))

  // ── 初期スクロール: 9〜18時が画面中央に来るよう設定 ──
  useEffect(() => {
    const el = scrollRef.current
    if (!el) return
    const midSlot = (timeToSlot('09:00') + timeToSlot('18:00')) / 2
    const visible = el.clientWidth - LABEL_W
    el.scrollLeft = Math.max(0, midSlot * SLOT_W - visible / 2)
  }, [yearMonth])

  // ── グローバル mouseup: ウィンドウ外でボタンを離したときにドラッグをキャンセル ──
  useEffect(() => {
    const onUp = () => {
      if (dragRef.current) { dragRef.current = null; setDrag(null) }
    }
    window.addEventListener('mouseup', onUp)
    return () => window.removeEventListener('mouseup', onUp)
  }, [])

  // ── ドラッグイベントハンドラ ──

  const onSlotDown = (date: string, slot: number, e: React.MouseEvent) => {
    e.preventDefault() // テキスト選択を防止
    const s: DragState = { date, startSlot: slot, endSlot: slot }
    dragRef.current = s
    setDrag(s)
  }

  const onSlotEnter = (date: string, slot: number) => {
    if (!dragRef.current || dragRef.current.date !== date) return
    const updated = { ...dragRef.current, endSlot: slot }
    dragRef.current = updated
    setDrag(updated)
  }

  const onSlotUp = (date: string, slot: number) => {
    const d = dragRef.current
    if (!d || d.date !== date) return
    dragRef.current = null
    setDrag(null)

    // ドラッグの向きに関わらず start <= end に正規化
    const s = Math.min(d.startSlot, slot)
    const e = Math.max(d.startSlot, slot) + 1  // +1: 選択スロットの終端

    const rec = recordMap[date]
    setModal({
      date,
      clockIn:          slotToTime(s),
      clockOut:         slotToTime(e),
      // 既存プロジェクト記録があれば1件目をデフォルトで選択
      projectId:        rec?.project_records?.[0]?.project ?? '',
      existingRecordId: rec?.id ?? null,
    })
  }

  // ── 保存 Mutation ──
  const saveMut = useMutation({
    mutationFn: (m: ModalData) => {
      const [ih, im] = m.clockIn.split(':').map(Number)
      const [oh, om] = m.clockOut.split(':').map(Number)
      const minutes = Math.max(0, (oh * 60 + om) - (ih * 60 + im))
      const projectRecords = m.projectId
        ? [{ project: m.projectId, minutes }]
        : []
      const body = {
        clock_in:        m.clockIn,
        clock_out:       m.clockOut,
        project_records: projectRecords,
      }
      return m.existingRecordId
        // 既存レコードは PATCH で更新
        ? api.patch(`/api/v1/attendance/${m.existingRecordId}/`, body)
        // 存在しない日は専用エンドポイントで新規作成
        : api.post('/api/v1/attendance/create-record/', { date: m.date, ...body })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['attendance'] })
      setModal(null)
    },
  })

  const closeModal = () => { setModal(null); saveMut.reset() }

  // ドラッグハイライト描画用の最小・最大スロット
  const dMin = drag ? Math.min(drag.startSlot, drag.endSlot) : -1
  const dMax = drag ? Math.max(drag.startSlot, drag.endSlot) : -1

  // ── レンダリング ──

  return (
    <div className="relative">
      <p className="text-xs text-gray-400 mb-3">
        行をドラッグして出退勤時刻を入力します。横スクロールで 0〜24 時全体を表示できます。
      </p>

      {/* ─── グリッド本体（縦横スクロール） ─── */}
      <div
        ref={scrollRef}
        className="overflow-x-auto overflow-y-auto border border-gray-200 rounded-lg select-none"
        style={{ maxHeight: 'calc(100vh - 280px)' }}
      >
        {/* コンテンツ全体の最小幅を確保（ラベル幅 + 全スロット幅） */}
        <div style={{ minWidth: LABEL_W + TOTAL_SLOTS * SLOT_W }}>

          {/* ── 時間軸ヘッダー（スクロールしても上部に固定） ── */}
          <div className="flex sticky top-0 z-20 bg-gray-50 border-b-2 border-gray-200">
            {/* ラベル列の空欄（左上隅） */}
            <div
              className="sticky left-0 z-30 bg-gray-50 flex-shrink-0 border-r border-gray-200"
              style={{ width: LABEL_W, height: ROW_H }}
            />
            {/* 時間ラベル: 1時間（2スロット）ごとに "HH" を表示 */}
            {Array.from({ length: TOTAL_SLOTS }, (_, i) => (
              <div
                key={i}
                className="flex-shrink-0 border-r border-gray-100 flex items-end pb-1 text-xs text-gray-400"
                style={{ width: SLOT_W, height: ROW_H }}
              >
                {i % 2 === 0 && <span className="pl-1">{String(i / 2).padStart(2, '0')}</span>}
              </div>
            ))}
          </div>

          {/* ── 日付行（1日 = 1行） ── */}
          {days.map((date) => {
            const [, mo, da] = date.split('-').map(Number)
            const dow   = new Date(Number(date.split('-')[0]), mo - 1, da).getDay()
            const isSun = dow === 0
            const isSat = dow === 6
            const isHol = !!holidayMap[date]

            // 行の背景色と日付テキスト色（祝日・日曜=赤系、土曜=青系）
            const rowBg  = isHol || isSun ? 'bg-red-50'    : isSat ? 'bg-blue-50'    : 'bg-white'
            const lblClr = isHol || isSun ? 'text-red-600' : isSat ? 'text-blue-600' : 'text-gray-700'

            const rec  = recordMap[date]
            // 既存レコードのバー表示用スロット位置
            const barS = rec?.clock_in  ? timeToSlot(rec.clock_in)  : null
            const barE = rec?.clock_out ? timeToSlot(rec.clock_out) : null

            return (
              <div
                key={date}
                className={`flex border-b border-gray-100 ${rowBg}`}
                style={{ height: ROW_H }}
              >
                {/* 日付ラベル（横スクロール中も左端に固定） */}
                <div
                  className={`sticky left-0 z-10 flex-shrink-0 border-r border-gray-200 flex items-center px-2 text-xs font-medium ${rowBg} ${lblClr}`}
                  style={{ width: LABEL_W }}
                  data-help="右側の時間帯を横方向にドラッグすると、この日の出勤・退勤時刻を入力できます。"
                >
                  {mo}/{da}({DAY_JP[dow]})
                  {isHol && <span className="ml-1 text-[10px] opacity-70">祝</span>}
                </div>

                {/* タイムスロット群（相対配置でバーとスロットを重ねる） */}
                <div className="relative flex-1" style={{ minWidth: TOTAL_SLOTS * SLOT_W }}>

                  {/* 既存レコードの打刻バー（pointer-events-none で操作を透過） */}
                  {barS !== null && barE !== null && barE > barS && (
                    <div
                      className="absolute top-2 bottom-2 bg-blue-400 rounded opacity-70 pointer-events-none z-10"
                      style={{ left: barS * SLOT_W, width: (barE - barS) * SLOT_W }}
                    />
                  )}

                  {/* ドラッグ中のハイライト（pointer-events-none で透過） */}
                  {drag?.date === date && dMin >= 0 && (
                    <div
                      className="absolute top-0 bottom-0 bg-blue-300 opacity-40 pointer-events-none z-10"
                      style={{ left: dMin * SLOT_W, width: (dMax - dMin + 1) * SLOT_W }}
                    />
                  )}

                  {/* インタラクティブ スロット（ドラッグ操作を受け付ける） */}
                  <div className="absolute inset-0 flex">
                    {Array.from({ length: TOTAL_SLOTS }, (_, i) => (
                      <div
                        key={i}
                        className="flex-shrink-0 h-full cursor-crosshair border-r border-gray-50 hover:bg-blue-50/30"
                        style={{ width: SLOT_W }}
                        onMouseDown={(e) => onSlotDown(date, i, e)}
                        onMouseEnter={() => onSlotEnter(date, i)}
                        onMouseUp={() => onSlotUp(date, i)}
                      />
                    ))}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      </div>

      {/* ─── 打刻入力モーダル ─── */}
      {modal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/30"
          onClick={closeModal}
        >
          <div
            className="bg-white rounded-xl shadow-xl p-5 w-80"
            onClick={(e) => e.stopPropagation()}
          >
            {/* モーダルヘッダー */}
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-semibold text-gray-800">
                {modal.date.split('-')[1]}/{modal.date.split('-')[2]} の打刻
                {modal.existingRecordId && (
                  <span className="ml-2 text-xs text-amber-500 font-normal">（既存を上書き）</span>
                )}
              </h3>
              <button onClick={closeModal}>
                <X size={18} className="text-gray-400 hover:text-gray-600" />
              </button>
            </div>

            {/* 入力フォーム */}
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <label className="text-sm text-gray-500 w-12 flex-shrink-0">出勤</label>
                <input
                  type="time"
                  value={modal.clockIn}
                  onChange={(e) => setModal((m) => m ? { ...m, clockIn: e.target.value } : null)}
                  className="border border-gray-300 rounded px-2 py-1.5 text-sm flex-1"
                />
              </div>
              <div className="flex items-center gap-2">
                <label className="text-sm text-gray-500 w-12 flex-shrink-0">退勤</label>
                <input
                  type="time"
                  value={modal.clockOut}
                  onChange={(e) => setModal((m) => m ? { ...m, clockOut: e.target.value } : null)}
                  className="border border-gray-300 rounded px-2 py-1.5 text-sm flex-1"
                />
              </div>
              <div className="flex items-center gap-2">
                <label className="text-sm text-gray-500 w-12 flex-shrink-0">PJ件番</label>
                <select
                  value={modal.projectId}
                  onChange={(e) => setModal((m) => m ? { ...m, projectId: e.target.value } : null)}
                  className="border border-gray-300 rounded px-2 py-1.5 text-sm flex-1"
                >
                  <option value="">-- 未選択 --</option>
                  {projects.map((p: any) => (
                    <option key={p.id} value={p.id}>{p.code}　{p.name}</option>
                  ))}
                </select>
              </div>
            </div>

            {saveMut.isError && (
              <p className="text-red-500 text-xs mt-2">保存に失敗しました。時刻を確認してください。</p>
            )}

            {/* アクションボタン */}
            <div className="flex gap-2 mt-5 justify-end">
              <button
                onClick={closeModal}
                className="px-4 py-1.5 text-sm text-gray-600 border border-gray-300 rounded-lg hover:bg-gray-50"
              >
                キャンセル
              </button>
              <button
                onClick={() => saveMut.mutate(modal)}
                data-help={modal.existingRecordId
                  ? '入力した時刻とプロジェクトで、この日の既存の勤怠を上書き保存します。'
                  : '入力した時刻とプロジェクトで、この日の勤怠を新しく登録します。'}
                disabled={saveMut.isPending}
                className="px-4 py-1.5 text-sm text-white bg-blue-600 rounded-lg hover:bg-blue-700 disabled:bg-blue-300"
              >
                {saveMut.isPending ? '保存中…' : '保存'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
