import paper from 'paper'
import { Resvg } from '@resvg/resvg-js'
import { R, W, H } from './metrics.js'
import assert from 'node:assert/strict'
paper.setup([W, H])
const hex = (c) => assert(/^#[a-f0-9]{6}$/i.test(c), 'expected hex color')
export function draw(paths) {
  assert(paths.length)
  const group = new paper.Group({ insert: false })
  let width = 0
  for (const { d, stroke, fill, sw } of paths) {
    assert(
      /^M[MCQZ0-9., +\s-]+$/i.test(d) &&
        /[cq]/i.test(d) &&
        d.match(/m/gi).length === 1,
      'single Bezier path',
    )
    const p = new paper.Path({
      insert: false,
      pathData: d,
      strokeCap: 'round',
      strokeJoin: 'round',
    })
    assert(
      p.curves.length && p.curves.every((c) => !c.isStraight()),
      'straight segment',
    )
    if (fill) {
      hex(fill)
      assert(p.closed)
      p.fillColor = fill
    }
    if (stroke) {
      hex(stroke)
      assert(Number.isFinite(sw) && sw > 0)
      p.strokeColor = stroke
      p.strokeWidth = sw
      width = Math.max(width, sw)
    }
    assert(stroke || fill)
    group.addChild(p)
  }
  const b = group.bounds.expand(width + 4)
  const body = group.children
    .map(
      (p) =>
        `<path d="${p.pathData}" fill="${p.fillColor?.toCSS(true) || 'none'}" stroke="${p.strokeColor?.toCSS(true) || 'none'}" stroke-width="${p.strokeWidth}" stroke-linejoin="round" stroke-linecap="round"/>`,
    )
    .join('')
  // Canonical translation/size independent path data; ignore palette.
  const bounds = group.bounds.clone()
  assert(bounds.width > 0 && bounds.height > 0)
  group.translate(bounds.center.negate())
  group.scale(1 / Math.max(bounds.width, bounds.height), new paper.Point(0, 0))
  const geometry = group.children.map((p) => p.pathData).sort()
  return {
    body,
    geometry,
    cx: b.center.x,
    cy: b.center.y,
    w: b.width,
    h: b.height,
  }
}
export function svg(body, w = W, h = H) {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${body}</svg>`
}
export function raster(source, width = W) {
  const r = new Resvg(source, {
    fitTo: { mode: 'width', value: width },
  }).render()
  return { rgba: r.pixels, w: r.width, h: r.height, png: () => r.asPng() }
}
export function place({ art, scale, angle, x, y }) {
  return `<g transform="translate(${x} ${y}) rotate(${angle}) scale(${scale}) translate(${-art.cx} ${-art.cy})">${art.body}</g>`
}
export function preview(art, scale = 1) {
  const w = Math.ceil(art.w * scale),
    h = Math.ceil(art.h * scale)
  return raster(
    svg(place({ art, scale, x: w / 2, y: h / 2, angle: 0 }), w, h),
    w,
  )
}
export function background({ base, paths, blur }, i) {
  hex(base)
  const { body } = draw(paths)
  assert(i === 2 ? !blur : Number.isFinite(blur) && blur > 0, 'halo blur')
  const layer =
    i === 2
      ? body
      : `<defs><filter id="halo" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="${blur}"/></filter></defs><g filter="url(#halo)">${body}</g>`
  return `<rect width="${W}" height="${H}" fill="${base}"/>${layer}`
}
