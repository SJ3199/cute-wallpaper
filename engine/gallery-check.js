import { parse } from 'acorn'
import fs from 'node:fs'
import assert from 'node:assert/strict'
import sharp from 'sharp'
import { R } from './metrics.js'
import { fileURLToPath } from 'node:url'

// Inspect a staged static site without executing its scripts.
export async function galleryCheck(root, id) {
  const html = fs.readFileSync(root + '/index.html', 'utf8')
  const declarations = new Map()
  for (const [, code] of html.matchAll(
    /<script\b[^>]*>([\s\S]*?)<\/script>/gi,
  )) {
    const ast = parse(code, { ecmaVersion: 'latest' })
    for (const node of ast.body)
      for (const d of node.declarations || [])
        declarations.set(d.id.name, d.init)
  }
  const ids = declarations
    .get('BATCHES')
    .elements.map((row) => row.elements[0].value)
  assert(
    ids.at(-1) === id && ids.every((s, i) => Number(s) === i + 1),
    'append in ascending order',
  )
  const rows = declarations
    .get('COPY')
    .properties.filter((p) => p.key.value === id)
  assert.equal(rows.length, 1)
  const copy = Object.fromEntries(
    rows[0].value.properties.map((p) => [
      p.key.name || p.key.value,
      p.value.value,
    ]),
  )
  assert(
    copy.title?.trim() &&
      copy.body?.trim() &&
      /^#[^#\s]+(?:\s+#[^#\s]+){9}$/.test(copy.tags.trim()),
    'title, body and ten tags',
  )
  const names = [
    'fg-' + id + '.png',
    ...['gallery', 'dl', 'bg'].flatMap((key) =>
      [1, 2, 3].map((i) => key + '-' + id + '-' + i + '.jpg'),
    ),
  ]
  for (const name of names) {
    const m = await sharp(root + '/assets/' + name).metadata()
    if (name.startsWith('dl')) assert.deepEqual([m.width, m.height], R.export)
    if (name.startsWith('fg')) assert(m.hasAlpha)
  }
  return names
}
if (process.argv[1] === fileURLToPath(import.meta.url))
  console.log(await galleryCheck(process.argv[2], process.argv[3]))
