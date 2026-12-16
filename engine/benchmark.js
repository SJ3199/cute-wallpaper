import { pixels } from './color-check.js'
import sharp from 'sharp'
import { R, W, H, stats, density } from './metrics.js'
import fs from 'node:fs'
import { createHash } from 'node:crypto'
const w = W / R.stride,
  h = H / R.stride
function components(mask) {
  const m = mask.slice(),
    items = []
  for (let i = 0; i < m.length; i++) {
    if (!m[i]) continue
    const q = [i],
      edges = []
    m[i] = 0
    let l = w,
      r = 0,
      t = h,
      b = 0
    for (const p of q) {
      const x = p % w,
        y = Math.floor(p / w)
      l = Math.min(x, l)
      r = Math.max(x, r)
      t = Math.min(t, y)
      b = Math.max(b, y)
      if (
        !x ||
        x === w - 1 ||
        !mask[p - 1] ||
        !mask[p + 1] ||
        !mask[p - w] ||
        !mask[p + w]
      )
        edges.push([x, y])
      for (let j = -1; j <= 1; j++)
        for (let k = -1; k <= 1; k++) {
          const a = p + j * w + k
          if (x + k >= 0 && x + k < w && m[a]) {
            m[a] = 0
            q.push(a)
          }
        }
    }
    if (q.length >= 4)
      items.push({
        l,
        r,
        t,
        b,
        edges,
        size: R.stride * Math.max(r - l + 1, b - t + 1),
        edge: !l || !t || r === w - 1 || b === h - 1,
      })
  }
  return items
}
for (const id of Object.keys(R.profiles)) {
  const hashes = {}
  function read(name) {
    const data = fs.readFileSync('../assets/' + name)
    hashes[name] = createHash('sha256').update(data).digest('hex')
    return sharp(data)
  }
  const raw = await read('fg-' + id + '.png')
    .ensureAlpha()
    .raw()
    .toBuffer()
  const mask = Uint8Array.from(
    { length: w * h },
    (_, i) => +(raw[4 * i + 3] >= R.alpha),
  )
  const parts = components(mask)
  const report = {
    hashes,
    ...density(mask),
    foreground: pixels(raw, w),
    background: [],
    full: [],
    strokeWidth: null,
    faceRatios: null,
    ...JSON.parse(fs.readFileSync('benchmarks/observations.json'))[id],
    visualSmall: null,
  }
  for (const group of ['main', 'small']) {
    const list = parts.filter(
      (p) => p.size >= R.mainCutoff === (group === 'main'),
    )
    report[group] = {
      components: list.length,
      clipped: list.filter((p) => p.edge).length,
      size: stats(list.filter((p) => !p.edge).map((p) => p.size)),
      nearest: stats(
        list.map((p) => {
          let best = Infinity
          for (const a of parts) {
            if (
              a === p ||
              (Math.max(a.l - p.r, p.l - a.r, a.t - p.b, p.t - a.b) ** 2 >
                best &&
                Math.max(a.l - p.r, p.l - a.r, a.t - p.b, p.t - a.b) > 0)
            )
              continue
            for (const [x, y] of p.edges)
              for (const [u, v] of a.edges)
                best = Math.min(best, (x - u) ** 2 + (y - v) ** 2)
          }
          return (Math.sqrt(best) - 1) * R.stride
        }),
      ),
    }
  }
  report.sizeRatio = report.small.size.median / report.main.size.median
  for (let i = 1; i <= 3; i++)
    for (const [key, prefix] of [
      ['background', 'bg'],
      ['full', 'dl'],
    ]) {
      const { data, info } = await read(prefix + '-' + id + '-' + i + '.jpg')
        .ensureAlpha()
        .raw()
        .toBuffer({ resolveWithObject: true })
      report[key].push(pixels(data, info.width, (info.width / w) * 4))
    }
  console.log(id, report.main, report.small)
  fs.writeFileSync(
    'benchmarks/' + id + '.json',
    JSON.stringify(
      report,
      (_, v) => (typeof v === 'number' ? +v.toFixed(6) : v),
      2,
    ) + '\n',
  )
}
