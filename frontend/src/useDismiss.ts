import { useEffect, type RefObject } from 'react'

/** Closes a popover, menu or drawer when you press or tap anywhere outside it, or press Escape.
 *  It listens for `pointerdown`, not `mousedown`: iOS Safari sends no mouse events for a tap on a plain
 *  (non-clickable) area, so a mousedown listener never fires on an iPhone or iPad. `keep` lists extra
 *  elements that count as "inside" (for example the button that opens the menu). */
export function useDismiss(ref: RefObject<HTMLElement | null>, open: boolean, onClose: () => void, keep: RefObject<HTMLElement | null>[] = []) {
  useEffect(() => {
    if (!open) return
    const away = (e: PointerEvent) => {
      const t = e.target as Node | null
      if (!t || ref.current?.contains(t) || keep.some(k => k.current?.contains(t))) return
      onClose()
    }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('pointerdown', away, true)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('pointerdown', away, true); document.removeEventListener('keydown', esc) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, onClose])
}
