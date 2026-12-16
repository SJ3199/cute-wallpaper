import { R, W, H, density, stats } from './metrics.js'
import { place, raster, svg } from './render.js'
import { delta } from './color-check.js'
import fs from 'node:fs'
export const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y)
export const similar = (a, b) => delta(a.color, b.color) < R.similarColor
// Rasterize on the native delivery pixel grid, including stroke and accessories.
// Store every nonzero interval (holes stay holes).
const k = R.export[0] / W
export function outline(item) {
  const { art, scale, angle } = item,
    t = (angle * Math.PI) / 180
  const dx =
    Math.ceil(
      (k *
        scale *
        (Math.abs(art.w * Math.cos(t)) + Math.abs(art.h * Math.sin(t)))) /
        2,
    ) + 2
  const dy =
    Math.ceil(
      (k *
        scale *
        (Math.abs(art.h * Math.cos(t)) + Math.abs(art.w * Math.sin(t)))) /
        2,
    ) + 2
  const { rgba, w, h } = raster(
    svg(place({ ...item, x: dx / k, y: dy / k }), (2 * dx) / k, (2 * dy) / k),
    2 * dx,
  )
  const rows = []
  let left = w,
    right = 0
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (!rgba[4 * (y * w + x) + 3]) continue
      const a = x
      while (x + 1 < w && rgba[4 * (y * w + x + 1) + 3]) x++
      left = Math.min(left, a)
      right = Math.max(right, x)
      rows.push([y - dy, a - dx, x - dx])
    }
  }
  if (!rows.length) throw Error('empty ' + item.id)
  return {
    rows,
    left: left - dx,
    right: right - dx,
    top: rows[0][0],
    bottom: rows.at(-1)[0],
    size: Math.max(right - left + 1, rows.at(-1)[0] - rows[0][0] + 1) / k,
  }
}
function bounds(p) {
  const { left, right, top, bottom } = p.shape,
    x = Math.round(p.x * k),
    y = Math.round(p.y * k)
  return { l: x + left, r: x + right, t: y + top, b: y + bottom, x, y }
}
function lower(a, b) {
  return (
    Math.hypot(
      Math.max(0, a.l - b.r - 1, b.l - a.r - 1),
      Math.max(0, a.t - b.b - 1, b.t - a.b - 1),
    ) / k
  )
}
export function gap(p, q, limit = Infinity) {
  const a = bounds(p),
    b = bounds(q)
  if (lower(a, b) >= limit) return limit
  let best = limit * k,
    start = 0
  const rows = q.shape.rows
  const [v, l, r] = p.shape.rows[p.shape.rows.length >> 1],
    [z, s, t] = rows[rows.length >> 1]
  best = Math.min(
    best,
    Math.hypot(
      Math.max(l + a.x - t - b.x, s + b.x - r - a.x, 0),
      Math.abs(v + a.y - z - b.y),
    ),
  )
  for (const [y, l, r] of p.shape.rows) {
    const v = y + a.y - b.y
    while (start < rows.length && rows[start][0] < v - best - 1) start++
    for (let j = start; j < rows.length; j++) {
      const [z, s, t] = rows[j]
      if (z > v + best + 1) break
      const dx = Math.max(l + a.x - t - b.x, s + b.x - r - a.x)
      if (dx <= 0 && z === v) return -1
      best = Math.min(
        best,
        Math.hypot(Math.max(0, dx - 1), Math.max(0, Math.abs(z - v) - 1)),
      )
    }
  }
  return best / k
}
export function line(a, b, c) {
  const span = Math.max(dist(a, b), dist(b, c), dist(c, a))
  return (
    span <= R.lineSpan &&
    Math.abs((a.x - c.x) * (b.y - c.y) - (a.y - c.y) * (b.x - c.x)) / span <
      R.lineTolerance
  )
}
export function audit(items, profile, rgba) {
  const issues = [],
    main = items.filter((p) => p.kind === 'main'),
    small = items.filter((p) => p.kind === 'small')
  const ref = JSON.parse(
    fs.readFileSync(
      new URL('./benchmarks/' + profile + '.json', import.meta.url),
    ),
  )
  const config = R.profiles[profile],
    tol = R.densityTolerance
  const mask = new Uint8Array((W * H) / R.stride ** 2)
  for (let i = 0; i < mask.length; i++)
    mask[i] = +(
      rgba[
        4 *
          ((i % (W / R.stride)) * R.stride +
            Math.floor(i / (W / R.stride)) * R.stride * W) +
          3
      ] >= R.alpha
    )
  const field = density(mask)
  if (Math.abs(field.coverage - ref.coverage) > tol.coverage)
    issues.push('coverage')
  if (field.hole.radius > ref.hole.radius * tol.hole)
    issues.push('hole ' + JSON.stringify(field.hole))
  field.local.forEach((n, i) => {
    if (n < ref.range.min * tol.cellMin || n > ref.range.max * tol.cellMax)
      issues.push('cell ' + i)
  })
  field.bands.forEach((b, i) => {
    if (b.min < ref.bands[i].min * tol.bandMin)
      issues.push('band ' + b.angle + ' offset ' + b.offset)
  })
  const summary = {},
    pairs = {},
    nearest = [],
    variantDistances = []
  for (const [key, list] of Object.entries({ main, small })) {
    const size = stats(list.map((p) => p.shape.size)),
      scale = stats(list.map((p) => p.scale)),
      angle = stats(list.map((p) => p.angle))
    summary[key] = { count: list.length, size, scale, angle }
    if (!size || Math.abs(size.median / ref[key].size.median - 1) > tol.size)
      issues.push(key + ' size')
    if (
      size &&
      (size.max > tol.maxSizeFactor * ref[key].size.p90 ||
        size.min < tol.minSizeFactor * ref[key].size.p10)
    )
      issues.push(key + ' size outlier')
    if (
      key === 'main' &&
      (!scale ||
        scale.min < R.scale[0] ||
        scale.max > R.scale[1] ||
        scale.max - scale.min < R.scaleSpan ||
        angle.min < -R.angle ||
        angle.max > R.angle ||
        angle.max - angle.min < R.angleSpan)
    )
      issues.push('scale/angle')
  }
  if (
    main.length < R.main[0] ||
    main.length > R.main[1] ||
    Math.abs(main.length - config.main) > tol.count ||
    small.length < config.small[0] ||
    small.length > config.small[1]
  )
    issues.push('count')
  for (const [i, a] of items.entries()) {
    const box = bounds(a)
    if (box.l < 0 || box.t < 0 || box.r >= W * k || box.b >= H * k)
      issues.push('clipped ' + a.id)
    let near = Infinity
    for (const [j, b] of items.entries()) {
      if (i === j) continue
      const key = [a.kind, b.kind].sort().join('/')
      const g = gap(a, b, Math.max(near, pairs[key] ?? Infinity, R.gap))
      pairs[key] = Math.min(g, pairs[key] ?? Infinity)
      near = Math.min(near, g)
      if (i < j && g < R.gap)
        issues.push([g < 0 ? 'overlap' : 'gap', a.id, b.id, g].join(' '))
    }
    nearest.push({ id: a.id, gap: near })
  }
  for (const [i, a] of main.entries()) {
    for (const b of main.slice(i + 1)) {
      const length = dist(a, b)
      if (length > R.runLength) continue
      const run = main.filter((c) => {
        const u = (c.x - a.x) * (b.x - a.x) + (c.y - a.y) * (b.y - a.y)
        return u >= 0 && u <= length * length + 1e-6 && line(a, b, c)
      })
      if (run.length >= R.alignedRun)
        issues.push('aligned ' + run.map((c) => c.id))
    }
    const peers = main.filter((b) => a !== b && a.variant === b.variant)
    if (peers.length) {
      const n = Math.min(...peers.map((b) => dist(a, b)))
      variantDistances.push(n)
      if (n < R.sameVariant) issues.push('variant cluster ' + a.id)
    }
    if (
      main.filter((b) => similar(a, b) && dist(a, b) < R.clusterRadius).length >
      R.clusterLimit
    )
      issues.push('color cluster ' + a.id)
    for (let j = i + 1; j < main.length; j++)
      for (let m = j + 1; m < main.length; m++) {
        const b = main[j],
          c = main[m]
        if (
          ((a.variant === b.variant && b.variant === c.variant) ||
            (similar(a, b) && similar(b, c) && similar(a, c))) &&
          line(a, b, c)
        )
          issues.push('line ' + [a.id, b.id, c.id])
      }
  }
  return {
    issues,
    field,
    summary,
    pairs,
    nearest,
    variantDistances: stats(variantDistances),
  }
}
