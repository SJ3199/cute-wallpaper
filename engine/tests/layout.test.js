import test from 'node:test'
import assert from 'node:assert/strict'
import { draw, preview, svg, raster, background } from '../render.js'
import { R, W, H, density } from '../metrics.js'
import { gap, outline, line } from '../geometry-check.js'
import { optimize, frequencies } from '../layout.js'
import {
  palette,
  inspectElement,
  checkBackgrounds,
  pixels,
} from '../color-check.js'
const path = {
  d: 'M-1 0 C-1 -1.3 1 -1.3 1 0 C1 1.3 -1 1.3 -1 0Z',
  fill: '#fedbca',
  stroke: '#b58272',
  sw: 0.07,
}
function art(r) {
  return draw([
    { ...path, d: path.d.replace(/-?[\d.]+/g, (v) => v * r), sw: r * 0.07 },
  ])
}
test('Paper curve, transparency and native export', () => {
  const p = preview(art(30))
  assert.equal(p.rgba[3], 0)
  assert.equal(
    p.rgba[4 * (Math.floor(p.h / 2) * p.w + Math.floor(p.w / 2)) + 3],
    255,
  )
  const bg = background({ base: '#fffbea', paths: [path], blur: 2 }, 0)
  const im = raster(svg(bg), R.export[0])
  assert.deepEqual([im.w, im.h], R.export)
  assert.throws(() => draw([{ ...path, d: 'M0 0 L1 1Z' }]))
})
test('rotated and scaled extension with stroke vs all pair types', () => {
  const body = art(10),
    extra = art(5)
  const a = {
    art: {
      ...body,
      w: 100,
      body: body.body + '<g transform="translate(40 0)">' + extra.body + '</g>',
    },
    angle: 90,
    scale: 1.2,
    x: 100,
    y: 100,
  }
  const b = { art: extra, angle: 0, scale: 1, x: 100, y: 148 }
  a.shape = outline(a)
  b.shape = outline(b)
  for (const kind of ['main', 'small'])
    for (const other of ['main', 'small']) {
      assert.equal(gap({ ...a, kind }, { ...b, kind: other }), -1)
    }
  assert(gap(a, { ...b, y: 161 }) < R.gap)
  assert(gap(a, { ...b, y: 180 }) > R.gap)
})
test('detect diagonal corridor, line and frequency', () => {
  const m = Uint8Array.from(
    { length: (W * H) / R.stride ** 2 },
    (_, i) => +(Math.abs((i % (W / 2)) - Math.floor(i / (W / 2)) + 300) > 100),
  )
  const d = density(m)
  assert.equal(d.bands.find((b) => b.angle === 45).min, 0)
  assert(line({ x: 0, y: 0 }, { x: 400, y: 400 }, { x: 800, y: 800 }))
  assert(frequencies([{ kind: 'main', prop: 'x' }]).issues.length >= 2)
})
test('reject primaries, monochrome face and identical backgrounds', () => {
  assert(
    palette([{ fill: '#ff0000', stroke: '#000000' }, { fill: '#00ff00' }])
      .issues.length >= 3,
  )
  const { rgba, w } = preview(art(30))
  assert(inspectElement({ paths: [path], animal: true }, rgba, w).issues.length)
  const p = pixels(rgba, w)
  assert(checkBackgrounds([p, p, p], [p, p, p]).issues.includes('halo offset'))
})
test('full seeded layout against measured profile', () => {
  const items = Array.from({ length: 120 }, (_, i) => ({
    id: String(i),
    kind: i < 40 ? 'main' : 'small',
    variant: i < 40 ? 'v' + (i % 10) : null,
    art: art(i < 40 ? 84 : 25),
    color: [0.8, (i % 10) * 0.045, 0],
  }))
  const history = []
  const result = optimize(items, 42, '19', history)
  assert.equal(result.geometry.nearest.length, 120)
  assert(result.geometry.nearest.every((p) => p.gap >= R.gap))
  console.log(history, result.geometry.field.coverage)
})
test('actual two-tone pixels and palette-independent geometry', () => {
  const paths = [
    {
      ...path,
      d: 'M0 0 C0 -80 100 -80 100 0 C100 80 0 80 0 0Z',
      face: true,
      sw: 2,
    },
    {
      d: 'M20 0 C20 -30 80 -30 80 0 C80 30 20 30 20 0Z',
      fill: '#fffbe4',
      face: true,
    },
  ]
  const original = draw(paths),
    im = preview(original)
  assert.deepEqual(
    inspectElement({ animal: true, paths }, im.rgba, im.w).issues,
    [],
  )
  assert.deepEqual(
    draw(paths.map((p) => ({ ...p, fill: '#eceadc' }))).geometry,
    original.geometry,
  )
  const hidden = preview(draw(paths.slice().reverse()))
  assert(
    inspectElement(
      { animal: true, paths },
      hidden.rgba,
      hidden.w,
    ).issues.includes('two visible face fills'),
  )
})
test('three distinct rendered test fields and composites', () => {
  const fields = [],
    full = []
  for (const [i, [base, fill, x]] of [
    ['#fff5dd', '#f7cee0', 200],
    ['#bdcfef', '#a6c0d9', 1150],
    ['#f5cedb', '#efadbb', 710],
  ].entries()) {
    const d =
      'M' +
      (x - 620) +
      ' 1280  c0 -1050 1240 -1050 1240 0 c0 1050 -1240 1050 -1240 0Z'
    const layer = background(
      { base, blur: i === 2 ? 0 : 60, paths: [{ fill, d }] },
      i,
    )
    const a = raster(svg(layer), 360),
      b = raster(
        svg(
          layer + '<g transform="translate(150 300)">' + art(50).body + '</g>',
        ),
        360,
      )
    fields.push(pixels(a.rgba, a.w))
    full.push(pixels(b.rgba, b.w))
  }
  const r = checkBackgrounds(fields, full)
  assert.deepEqual(r.issues, [])
})
