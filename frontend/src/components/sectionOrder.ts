// Ordering rules for an arranged page (SectionLayout.tsx), kept free of React so they can be tested with node.

/** The saved order merged with the page's sections: unknown ids dropped, duplicates removed, and a section added to the
 *  page since the order was saved slotted in after the section it follows in the default order (or at the top). */
export function mergeOrder(saved: string[] | undefined, defaults: string[]): string[] {
  const known = new Set(defaults)
  const out = (saved ?? []).filter((id, i, a) => known.has(id) && a.indexOf(id) === i)
  for (const [i, id] of defaults.entries()) {
    if (out.includes(id)) continue
    const before = defaults.slice(0, i).reverse().find(x => out.includes(x))
    out.splice(before ? out.indexOf(before) + 1 : 0, 0, id)
  }
  return out
}

/** Drop `id` where `target` is: after it when dragged down, before it when dragged up. */
export function moveTo(order: string[], id: string, target: string): string[] {
  if (id === target) return order
  const from = order.indexOf(id), to = order.indexOf(target)
  if (from < 0 || to < 0) return order
  const out = order.filter(x => x !== id)
  out.splice(out.indexOf(target) + (from < to ? 1 : 0), 0, id)
  return out
}

/** Swap two sections (▲ / ▼ swaps with the neighbour shown on the page, so hidden ones keep their place). */
export function swap(order: string[], a: string, b: string): string[] {
  const i = order.indexOf(a), j = order.indexOf(b)
  if (i < 0 || j < 0) return order
  const out = [...order]
  ;[out[i], out[j]] = [out[j], out[i]]
  return out
}
