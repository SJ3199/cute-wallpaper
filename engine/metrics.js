import R from './quality-rules.json' with { type: 'json' }
export { R }
export const [W, H] = R.canvas
export const mean = (a) => a.reduce((x, y) => x + y, 0) / a.length
export function stats(values) {
  const a = values.slice().sort((a, b) => a - b)
  if (!a.length) return null
  return {
    min: a[0],
    p10: a[Math.floor(a.length * 0.1)],
    median: a[Math.floor(a.length * 0.5)],
    mean: mean(a),
    p90: a[Math.floor(a.length * 0.9)],
    max: a.at(-1),
  }
}
// Squared Euclidean distance transform via lower envelope of parabolas.
function transform(a, n) {
  const v = [0],
    z = [-Infinity, Infinity],
    out = []
  let k = 0
  for (let q = 1; q < n; q++) {
    let s
    do {
      const p = v[k]
      s = (a[q] + q * q - a[p] - p * p) / (2 * (q - p))
      if (s > z[k]) break
      k--
    } while (true)
    v[++k] = q
    z[k] = s
    z[k + 1] = Infinity
  }
  for (let i = 0, j = 0; i < n; i++) {
    while (z[j + 1] < i) j++
    out.push((i - v[j]) ** 2 + a[v[j]])
  }
  return out
}
export function density(mask) {
  const s = R.stride,
    w = W / s,
    h = H / s,
    [nx, ny] = R.grid
  if (mask.length !== w * h) throw Error('mask dimensions')
  const cells = Array(nx * ny).fill(0),
    d = new Float64Array(mask.length)
  let hole = { radius: 0 },
    ink = 0
  for (let y = 0; y < h; y++) {
    const row = []
    for (let x = 0; x < w; x++) {
      const on = mask[y * w + x] ? 1 : 0
      cells[Math.floor((y * ny) / h) * nx + Math.floor((x * nx) / w)] += on
      ink += on
      row.push(on ? 0 : 1e10)
    }
    d.set(transform(row, w), y * w)
  }
  for (let x = 0; x < w; x++) {
    const col = transform(
      Array.from({ length: h }, (_, i) => d[i * w + x]),
      h,
    )
    for (let y = 0; y < h; y++)
      if (col[y] > hole.radius) hole = { radius: col[y], x: x * s, y: y * s }
  }
  hole.radius = Math.sqrt(hole.radius) * s
  const bands = R.directions.map((angle) => {
    const t = (angle * Math.PI) / 180,
      dx = -Math.sin(t),
      dy = Math.cos(t),
      width = R.band[angle === 0 ? 0 : 1] / s
    const area = new Int32Array(2 * (w + h) + 1),
      hits = new Int32Array(area.length)
    for (let y = 0; y < h; y++)
      for (let x = 0; x < w; x++) {
        const i = Math.round(dx * x + dy * y) + w + h
        area[i]++
        if (mask[y * w + x]) hits[i]++
      }
    let a = 0,
      b = 0,
      min = 1,
      offset = null
    for (let i = 0; i < area.length; i++) {
      a += area[i] - (area[i - width] || 0)
      b += hits[i] - (hits[i - width] || 0)
      if (a >= (width * R.minBandLength) / s && b / a < min) {
        min = b / a
        offset = (i - width + 1 - w - h) * s
      }
    }
    return { angle, min, offset }
  })
  const local = cells.map((n) => (n * nx * ny) / mask.length)
  return {
    coverage: ink / mask.length,
    hole,
    bands,
    local,
    range: stats(local),
  }
}
