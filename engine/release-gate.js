import fs from 'node:fs'
import path from 'node:path'
import assert from 'node:assert/strict'
import sharp from 'sharp'
import { R } from './metrics.js'
import { raster, svg } from './render.js'
import { confirmed, verifyFiles, hash } from './vision-review.js'

// Internal only. The CLI rebuilds and verifies every gate in the current process.
export async function pack(dir, report, body, bgs, approval, userKey) {
  assert(
    report.pass && report.stage === 'G5' && report.reviews.length === 3,
    'incomplete gates',
  )
  confirmed(report.confirmation, approval, userKey)
  assert(
    report.confirmation.version === report.version &&
      report.confirmation.reviewHash === hash(report.reviews),
    'approval mismatch',
  )
  assert(bgs.length === 3 && report.confirmation.images.length === 3)
  assert(
    hash(Buffer.from(svg(body))) ===
      report.files.find((f) => f.file === 'foreground.svg')?.sha256,
    'foreground changed',
  )
  for (const [i, bg] of bgs.entries()) {
    assert(
      hash(raster(svg(bg + body)).png()) ===
        report.confirmation.images[i].sha256,
      'composite changed',
    )
  }
  verifyFiles(dir, report.files)
  const dest = path.join(dir, 'delivery')
  assert(!fs.existsSync(dest), 'delivery exists')
  const tmp = fs.mkdtempSync(path.join(dir, 'pack-'))
  const files = {}
  function put(name, data) {
    fs.writeFileSync(path.join(tmp, name), data)
    files[name] = hash(data)
  }
  const png = (source) => raster(source, R.export[0]).png()
  try {
    put('b1.svg', Buffer.from(svg(body)))
    put('b2.png', png(svg(body)))
    for (const [i, bg] of bgs.entries()) {
      put('c' + (i + 1) + '.png', png(svg(bg)))
      put('a' + (i + 1) + '.png', png(svg(bg + body)))
    }
    assert(fs.readdirSync(tmp).length === 8)
    for (const name of Object.keys(files).filter((n) => n.endsWith('.png'))) {
      const { width, height } = await sharp(path.join(tmp, name)).metadata()
      assert.deepEqual([width, height], R.export)
    }
    fs.renameSync(tmp, dest)
    return files
  } finally {
    if (fs.existsSync(tmp)) fs.rmSync(tmp, { recursive: true })
  }
}
