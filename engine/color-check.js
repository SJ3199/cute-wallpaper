import { oklab } from 'culori'
import { R, stats, mean } from './metrics.js'
const C = R.color
const lab = (c) => {
  const { l, a, b } = oklab(c)
  return [l, a, b]
}
export const delta = (a, b) => Math.hypot(...a.map((v, i) => v - b[i]))
const chroma = (c) => Math.hypot(c[1], c[2])
export function pixels(data, w, step = 4) {
  const cache = new Map(),
    L = [],
    C = [],
    sum = [0, 0, 0],
    regions = Array.from({ length: 16 }, () => [0, 0, 0, 0])
  let visible = 0,
    average
  for (let y = 0; y < data.length / (w * 4); y += step)
    for (let x = 0; x < w; x += step) {
      const i = (y * w + x) * 4
      if (data[i + 3] < R.alpha) continue
      visible++
      const key = data[i] * 65536 + data[i + 1] * 256 + data[i + 2]
      if (!cache.has(key))
        cache.set(
          key,
          lab({
            mode: 'rgb',
            r: data[i] / 255,
            g: data[i + 1] / 255,
            b: data[i + 2] / 255,
          }),
        )
      const c = cache.get(key),
        box =
          regions[
            Math.floor((x * 4) / w) + 4 * Math.floor((y * w * 16) / data.length)
          ]
      box[3]++
      for (let j = 0; j < 3; j++) {
        sum[j] += c[j]
        box[j] += c[j]
      }
      L.push(c[0])
      C.push(chroma(c))
    }
  if (!visible) throw Error('empty image')
  const avg = sum.map((v) => v / visible)
  const field = regions.map((b) =>
    b.slice(0, 3).map((v, i) => (b[3] ? v / b[3] - avg[i] : 0)),
  )
  return {
    L: stats(L),
    C: stats(C),
    avg,
    field,
    texture: Math.sqrt(
      mean(L.map((l) => (l - avg[0]) ** 2)) +
        mean(C.map((c) => (c - meanC()) ** 2)),
    ),
  }
  function meanC() {
    return (average ??= mean(C))
  }
}
export function palette(paths, background = false) {
  const issues = [],
    colors = []
  for (const { fill, stroke } of paths) {
    for (const color of [fill, stroke].filter(Boolean)) {
      const c = lab(color)
      colors.push({ color, L: c[0], C: chroma(c) })
      if (
        chroma(c) > C.maxC ||
        c[0] < C.minL ||
        (!background && color === fill && c[0] < C.minFillL)
      )
        issues.push('palette ' + color)
    }
    if (fill && stroke) {
      const diff = lab(fill)[0] - lab(stroke)[0]
      if (diff < C.strokeDelta[0] || diff > C.strokeDelta[1])
        issues.push('stroke ' + stroke + ' / ' + fill)
    }
  }
  return { colors, issues }
}
export function inspectElement(e, rgba, w) {
  const report = palette(e.paths),
    pixel = pixels(rgba, w, 1)
  // Require substantial visible patches of two head fills, excluding accessories.
  const fills = [
    ...new Set(
      e.paths
        .filter((p) => p.face)
        .map((p) => p.fill)
        .filter(Boolean),
    ),
  ]
  if (e.animal) {
    const counts = new Map()
    let n = 0
    for (let i = 0; i < rgba.length; i += 4)
      if (rgba[i + 3] === 255) {
        const key = rgba.readUIntBE(i, 3)
        counts.set(key, (counts.get(key) || 0) + 1)
        n++
      }
    const shown = fills.filter(
      (f) => counts.get(parseInt(f.slice(1), 16)) >= n * C.animalShare,
    )
    if (
      !shown.some((a) =>
        shown.some((b) => delta(lab(a), lab(b)) >= C.animalDelta),
      )
    )
      report.issues.push('two visible face fills')
  }
  if (pixel.C.p90 > C.maxC || pixel.L.median < C.minFillL)
    report.issues.push('rendered foreground')
  return { ...report, pixel, dominant: pixel.avg }
}
export function checkBackgrounds(bg, full) {
  const issues = [],
    differences = []
  bg.forEach((p, i) => {
    if (
      p.L.mean < C.bgMinL ||
      p.C.mean < C.bgMinC ||
      p.C.p90 > C.bgMaxC ||
      p.texture < C.texture[0] ||
      p.texture > C.texture[1]
    )
      issues.push('background ' + (i + 1))
    if (full[i].C.p90 > C.maxC || full[i].L.mean < C.minFillL)
      issues.push('composite ' + (i + 1))
    for (let j = 0; j < i; j++) {
      const d = delta(p.avg, bg[j].avg)
      differences.push({ i, j, d })
      if (d < C.bgDelta)
        issues.push('similar backgrounds ' + (j + 1) + '/' + (i + 1))
    }
  })
  const [a, b] = bg
  if (a.L.mean < C.creamL || a.L.mean - b.L.mean < C.darker)
    issues.push('cream / depth')
  const offset = delta(a.field.flat(), b.field.flat())
  if (offset < C.offset) issues.push('halo offset')
  return { bg, full, differences, offset, issues }
}
