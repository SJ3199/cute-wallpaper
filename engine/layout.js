import { R, W, H } from './metrics.js'
import { outline, dist, similar, gap, line, audit } from './geometry-check.js'
import { place, raster, svg } from './render.js'
import assert from 'node:assert/strict'
export function frequencies(items) {
  const mains = items.filter((e) => e.kind === 'main')
  const counts = {},
    issues = []
  for (const field of ['variant', 'action', 'prop', 'accessory']) {
    const map = new Map()
    for (const e of mains) {
      const value = e[field]
      if (!value) continue
      assert(typeof value === 'string')
      map.set(value, (map.get(value) || 0) + 1)
    }
    counts[field] = Object.fromEntries(map)
    if (field === 'variant') {
      if (
        map.size !== R.variants ||
        mains.some((e) => !e.variant) ||
        Math.max(...map.values()) - Math.min(...map.values()) > 1
      )
        issues.push('variant balance')
    } else
      for (const [name, n] of map)
        if (n > mains.length * R.maxShare)
          issues.push(field + ' ' + name + ' ' + n)
  }
  return { counts, issues }
}
export function scales(elements, seed) {
  const rnd = random(seed ^ 0x9e3779b9)
  return elements.map((e) =>
    e.kind === 'main' ? R.scale[0] + rnd() * (R.scale[1] - R.scale[0]) : 1,
  )
}
function random(seed) {
  return () =>
    (seed = (Math.imul(1664525, seed) + 1013904223) >>> 0) / 4294967296
}
export function layout(elements, seed) {
  const rnd = random(seed),
    placed = [],
    k = R.export[0] / W
  const queue = elements
    .map((e) => {
      const main = e.kind === 'main'
      const scale =
        e.scale ?? (main ? R.scale[0] + rnd() * (R.scale[1] - R.scale[0]) : 1)
      const p = {
        ...e,
        scale,
        angle: (2 * rnd() - 1) * (main ? R.angle : R.smallAngle),
      }
      p.shape = outline(p)
      return p
    })
    .sort((a, b) =>
      a.kind === b.kind
        ? b.shape.size - a.shape.size
        : a.kind === 'main'
          ? -1
          : 1,
    )
  for (const p of queue) {
    const { left, right, top, bottom } = p.shape
    const candidates = []
    for (let i = 0; i < R.candidates; i++) {
      const x = Math.floor(-left + rnd() * (W * k + left - right)) / k
      const y = Math.floor(-top + rnd() * (H * k + top - bottom)) / k
      let score = W + H,
        colors = 1
      const same = [],
        close = []
      for (const q of placed) {
        const d = Math.hypot(x - q.x, y - q.y)
        score = Math.min(score, d - q.shape.size / 2)
        if (d < p.shape.size + q.shape.size + R.gap) close.push(q)
        if (q.kind === p.kind && q.variant === p.variant && p.variant) {
          same.push(q)
          if (d < R.sameVariant) score = -Infinity
        }
        if (p.kind === 'main' && d < R.clusterRadius && similar(p, q)) colors++
      }
      if (colors <= R.clusterLimit && Number.isFinite(score))
        candidates.push({ x, y, score, same, close })
    }
    let found = false,
      best = -Infinity,
      choice
    for (const c of candidates.sort((a, b) => b.score - a.score)) {
      p.x = c.x
      p.y = c.y
      if (c.same.some((a, i) => c.same.slice(i + 1).some((b) => line(a, b, p))))
        continue
      if (c.close.some((q) => gap(p, q, R.gap) < R.gap)) continue
      if (p.kind === 'main') {
        found = true
        break
      }
      // Rank promising filler positions by actual free space.
      let free = Infinity
      for (const q of placed.slice().sort((a, b) => dist(p, a) - dist(p, b)))
        free = gap(p, q, free)
      if (free > best) {
        best = free
        choice = c
      }
      if (c.score < best) break
    }
    if (choice) {
      p.x = choice.x
      p.y = choice.y
      found = true
    }
    if (!found) throw Error('no feasible position ' + p.id)
    placed.push(p)
  }
  return placed
}
export function optimize(elements, seed, profile, history) {
  const frequency = frequencies(elements)
  assert(!frequency.issues.length, frequency.issues.join(', '))
  for (let i = 0; i < R.attempts; i++) {
    let items
    try {
      items = layout(elements, seed + i)
    } catch (e) {
      history.push({ seed: seed + i, issues: [e.message] })
      continue
    }
    const body = items.map(place).join('')
    const fg = raster(svg(body))
    const geometry = audit(items, profile, fg.rgba)
    history.push({ seed: seed + i, issues: geometry.issues })
    if (!geometry.issues.length)
      return {
        body,
        fg,
        geometry: {
          ...geometry,
          frequency,
          placements: items.map(({ id, x, y, scale, angle }) => ({
            id,
            x,
            y,
            scale,
            angle,
          })),
        },
      }
  }
  throw Error('layout exhausted ' + JSON.stringify(history))
}
