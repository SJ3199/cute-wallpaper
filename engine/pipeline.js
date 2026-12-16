import fs from 'node:fs'
import path from 'node:path'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import sharp from 'sharp'
import { R, W, H } from './metrics.js'
import { draw, preview, svg, raster, background } from './render.js'
import {
  pixels,
  palette,
  inspectElement,
  checkBackgrounds,
} from './color-check.js'
import { scales, optimize } from './layout.js'
import { hash, review, checks, verifyFiles } from './vision-review.js'
import { pack } from './release-gate.js'
const read = (f) => JSON.parse(fs.readFileSync(f))
const write = (f, data) =>
  fs.writeFileSync(f, JSON.stringify(data, null, 2) + '\n')
const key = (name) => process.env[name] && fs.readFileSync(process.env[name])
export function fingerprint(job) {
  const root = path.dirname(fileURLToPath(import.meta.url))
  const files = fs
    .readdirSync(root)
    .filter((n) => /\.(js|json)$/.test(n))
    .sort()
  assert(Object.hasOwn(R.profiles, job.profile), 'unknown profile')
  files.push('benchmarks/' + job.profile + '.json')
  return hash([
    job,
    files.map((f) => hash(fs.readFileSync(path.join(root, f)))),
  ])
}
export async function run(input, output, release = false) {
  const job = read(input),
    version = fingerprint(job)
  const { batch, seed, profile, elements, backgrounds, corrections } = job
  assert(
    /^\d{2,}$/.test(batch) &&
      Number.isSafeInteger(seed) &&
      Array.isArray(corrections),
  )
  const dir = path.join(output, String(batch), version)
  fs.mkdirSync(dir, { recursive: true })
  const report = {
    rules: R.version,
    batch,
    seed,
    profile,
    version,
    corrections,
    attempts: [],
    files: [],
    reviews: [],
    issues: [],
    pass: false,
    stage: 'design',
    elements: [],
    colors: {},
  }
  const {
    backgrounds: ignoredBackgrounds,
    corrections: ignoredCorrections,
    layoutSeed: ignoredLayout,
    ...design
  } = job
  const designVersion = fingerprint(design)
  const foregroundVersion = hash([designVersion, job.layoutSeed ?? seed])
  const revisions = fs
    .readdirSync(path.dirname(dir))
    .filter((name) => /^[a-f0-9]{64}$/.test(name))
    .map((name) => path.join(path.dirname(dir), name))
  const save = () => write(dir + '/report.json', report)
  const previous = dir + '/report.json'
  function emit(file, data, id) {
    fs.writeFileSync(dir + '/' + file, data)
    const entry = { file, sha256: hash(data) }
    report.files.push({ ...entry, id })
    return entry
  }
  function requestFor(stage, images, metadata) {
    return {
      version:
        stage === 'G1'
          ? designVersion
          : stage === 'G3'
            ? foregroundVersion
            : version,
      stage,
      images,
      checks: checks[stage],
      prior: hash(report.reviews),
      metadata: metadata && hash(metadata),
    }
  }
  function reuse(stage) {
    for (const source of revisions) {
      try {
        const request = read(path.join(source, stage + '.request.json'))
        const receipt = read(path.join(source, stage + '.receipt.json'))
        const metadata = read(path.join(source, stage + '.metadata.json'))
        const { files, elements, geometry, attempts } = metadata
        assert.deepEqual(request, requestFor(stage, request.images, metadata))
        const result = review(request, receipt, key('VISION_PUBLIC_KEY'))
        assert(result.views.every((view) => view.issues.length === 0))
        verifyFiles(source, files)
        for (const entry of files) {
          if (source !== dir)
            fs.copyFileSync(
              path.join(source, entry.file),
              path.join(dir, entry.file),
            )
        }
        verifyFiles(dir, files)
        report.files.push(...files)
        report.reviews.push(result)
        report.reused ??= []
        report.reused.push(stage)
        if (stage === 'G1') report.elements = elements
        else Object.assign(report, { geometry, attempts })
        write(path.join(dir, stage + '.request.json'), request)
        write(path.join(dir, stage + '.receipt.json'), receipt)
        write(path.join(dir, stage + '.metadata.json'), metadata)
        return true
      } catch {
        // A missing, stale, failed or damaged review cannot be reused.
      }
    }
    return false
  }
  function gate(stage, images, metadata) {
    report.stage = stage
    const request = requestFor(stage, images, metadata)
    if (metadata) write(path.join(dir, stage + '.metadata.json'), metadata)
    write(dir + '/' + stage + '.request.json', request)
    verifyFiles(dir, report.files)
    const file = dir + '/' + stage + '.receipt.json'
    assert(
      fs.existsSync(file),
      'STOP: actual image review required ' +
        dir +
        '/' +
        stage +
        '.request.json',
    )
    const result = review(request, read(file), key('VISION_PUBLIC_KEY'))
    report.reviews.push(result)
    for (const view of result.views)
      for (const issue of view.issues)
        report.issues.push({
          file: view.file,
          id: report.files.find((f) => f.file === view.file).id,
          ...issue,
        })
    assert(!report.issues.length, 'redraw or reflow required at ' + stage)
  }
  try {
    if (fs.existsSync(previous)) {
      const old = read(previous)
      report.files = old.files
      verifyFiles(dir, old.files)
      report.files = []
    }
    assert(
      corrections.length < R.attempts &&
        corrections.every((x) => x.id && x.problem && x.change),
      'revision limit or missing correction',
    )
    assert(Number.isSafeInteger(job.layoutSeed ?? seed), 'layoutSeed')
    assert(
      elements.length && elements.every((e) => e.paths?.length),
      'missing elements',
    )
    assert(
      job.theme?.trim() && job.references?.length && job.concept?.trim(),
      'research and concept required',
    )
    assert(backgrounds.length === 3)
    const used = new Set()
    for (const name of fs.readdirSync(output)) {
      if (!/^\d+$/.test(name) || Number(name) === Number(batch)) continue
      for (const revision of fs.readdirSync(path.join(output, name))) {
        const file = path.join(output, name, revision, 'report.json')
        if (fs.existsSync(file)) {
          const prior = read(file)
          if (prior.pass)
            for (const item of prior.elements) used.add(item.signature)
        }
      }
    }
    const cachedDesign = reuse('G1')
    const cachedElements = new Map(
      report.elements.map((item) => [item.id, item]),
    )
    let body
    if (cachedDesign && reuse('G3')) {
      for (const item of report.elements)
        assert(!used.has(item.signature), 'previous batch drawing ' + item.id)
      body = fs
        .readFileSync(path.join(dir, 'foreground.svg'), 'utf8')
        .replace(/^<svg[^>]*>/, '')
        .replace(/<\/svg>$/, '')
    } else {
      const ids = new Set(),
        designs = new Map(),
        views = [],
        sizes = scales(elements, seed)
      function record(e, scale, part = false) {
        assert(
          typeof e.id === 'string' && e.id.trim() && !ids.has(e.id),
          'unique ID required',
        )
        ids.add(e.id)
        const art = draw(e.paths)
        assert(art.w <= W && art.h <= H, 'oversize ' + e.id)
        const signature = hash(art.geometry)
        assert(!used.has(signature), 'previous batch drawing ' + e.id)
        const uses = designs.get(signature) || []
        uses.push(e.id)
        designs.set(signature, uses)
        assert(
          uses.length <= R.maxInstances,
          'overused drawing ' + uses.join(','),
        )
        if (cachedDesign) {
          const info = cachedElements.get(e.id)
          assert(info.signature === signature && info.scale === scale)
          return { ...e, scale, art, color: info.color.dominant, signature }
        }
        const n = ids.size,
          actual = preview(art, scale)
        const color = inspectElement(e, actual.rgba, actual.w)
        const info = { id: e.id, signature, scale, part, color, images: [] }
        report.elements.push(info)
        for (const [suffix, im] of [
          ['display', actual],
          [
            'detail',
            preview(art, Math.max(scale, R.detail / Math.max(art.w, art.h))),
          ],
        ]) {
          const img = emit('item-' + n + '-' + suffix + '.png', im.png(), e.id)
          views.push(img)
          info.images.push(img.file)
        }
        report.issues.push(
          ...color.issues.map((issue) => ({ id: e.id, issue })),
        )
        return { ...e, scale, art, color: color.dominant, signature }
      }
      const variants = new Map()
      const items = elements.map((e, i) => {
        assert(
          ['main', 'small'].includes(e.kind) && typeof e.animal === 'boolean',
        )
        const item = record(e, sizes[i])
        if (e.kind === 'main') {
          const prior = variants.get(item.signature)
          assert(!prior || prior === e.variant, 'recolor is not a variant')
          variants.set(item.signature, e.variant)
        }
        const parts = new Set(e.paths.map((p) => p.part).filter(Boolean))
        assert(!e.accessory || parts.size, 'missing accessory paths ' + e.id)
        for (const part of parts)
          record(
            {
              id: e.id + '/' + part,
              paths: e.paths.filter((p) => p.part === part),
            },
            sizes[i],
            true,
          )
        return item
      })
      report.stage = 'G1'
      assert(!report.issues.length, 'element colors')
      if (!cachedDesign)
        gate('G1', views, {
          files: report.files.slice(),
          elements: report.elements,
        })
      const foregroundStart = report.files.length
      report.stage = 'G2'
      const {
        body: laidOut,
        fg,
        geometry,
      } = optimize(items, job.layoutSeed ?? seed, profile, report.attempts)
      body = laidOut
      report.geometry = geometry
      emit('foreground.svg', Buffer.from(svg(body)))
      const transparent = fg.png()
      const foreground = [emit('foreground.png', transparent)]
      const neutral = await sharp(transparent)
        .flatten({ background: '#eeeeee' })
        .png()
        .toBuffer()
      foreground.push(emit('neutral.png', neutral))
      for (const left of [0, W / 2])
        for (const top of [0, H / 2]) {
          const crop = await sharp(neutral)
            .extract({ left, top, width: W / 2, height: H / 2 })
            .resize(W)
            .png()
            .toBuffer()
          foreground.push(emit('region-' + left + '-' + top + '.png', crop))
        }
      gate('G3', foreground, {
        files: report.files.slice(foregroundStart),
        geometry,
        attempts: report.attempts,
      })
    }
    report.stage = 'G4'
    const bg = [],
      full = [],
      images = []
    const layers = backgrounds.map((spec, i) => {
      const layer = background(spec, i)
      const source = palette([{ fill: spec.base }, ...spec.paths], true)
      report.colors[i] = source
      report.issues.push(
        ...source.issues.map((issue) => ({ background: i + 1, issue })),
      )
      const b = raster(svg(layer)),
        f = raster(svg(layer + body))
      bg.push(pixels(b.rgba, W))
      full.push(pixels(f.rgba, W))
      emit('background-' + (i + 1) + '.png', b.png())
      images.push(emit('complete-' + (i + 1) + '.png', f.png()))
      return layer
    })
    report.colors.rendered = checkBackgrounds(bg, full)
    report.issues.push(...report.colors.rendered.issues)
    assert(!report.issues.length, 'background or composite colors')
    gate('G4', images)
    report.stage = 'G5'
    verifyFiles(dir, report.files)
    report.confirmation = {
      version,
      batch,
      images,
      reviewHash: hash(report.reviews),
    }
    write(dir + '/confirmation.request.json', report.confirmation)
    assert(fingerprint(read(input)) === version, 'source changed')
    report.pass = true
    if (release) {
      assert(
        key('USER_PUBLIC_KEY') &&
          !key('VISION_PUBLIC_KEY').equals(key('USER_PUBLIC_KEY')),
        'separate approval key required',
      )
      assert(fingerprint(read(input)) === version, 'source changed')
      report.delivery = await pack(
        dir,
        report,
        body,
        layers,
        read(dir + '/confirmation.receipt.json'),
        key('USER_PUBLIC_KEY'),
      )
    }
    return dir
  } catch (e) {
    report.issues.push(e.message)
    throw e
  } finally {
    report.retries = {
      layout: Math.max(0, report.attempts.length - 1),
      corrections: corrections.length,
    }
    save()
  }
}
if (process.argv[1] === fileURLToPath(import.meta.url)) {
  run(
    process.argv[2],
    process.argv[3] || '../output',
    process.argv[4] === 'pack',
  )
    .then(console.log)
    .catch((e) => {
      console.error(e.message)
      process.exitCode = 1
    })
}
