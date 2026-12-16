import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { generateKeyPairSync, sign } from 'node:crypto'
import { run, fingerprint } from '../pipeline.js'
import {
  hash,
  review,
  confirmed,
  verifyFiles,
  checks,
} from '../vision-review.js'
import { pack } from '../release-gate.js'
const { publicKey, privateKey } = generateKeyPairSync('ed25519')
const key = publicKey.export({ format: 'pem', type: 'spki' })
function signed(payload) {
  return {
    payload,
    signature: sign(
      null,
      Buffer.from(JSON.stringify(payload)),
      privateKey,
    ).toString('base64'),
  }
}
test('reject missing, stale, incomplete and tampered evidence', () => {
  const request = {
    stage: 'G4',
    images: [1, 2, 3].map((file) => ({ file, sha256: hash(file) })),
    checks: checks.G4,
  }
  const receipt = signed({
    request: hash(request),
    model: 'unit-test',
    tool: 'none',
    views: [],
  })
  assert.throws(() => review(request, null, key), /unavailable/)
  assert.throws(() => review(request, receipt, key), /missing image/)
  assert.throws(
    () => review({ ...request, version: 'new' }, receipt, key),
    /stale/,
  )
  receipt.payload.views.push({})
  assert.throws(() => review(request, receipt, key), /signature/)
})
test('reject stale or absent approval and block packing', async () => {
  const request = { version: 'old' }
  const proof = signed({
    request: hash(request),
    confirm: true,
    messageRef: 'test',
    quote: 'test',
  })
  assert.throws(() => confirmed({ version: 'new' }, proof, key), /stale/)
  assert.throws(() => confirmed(request, null, key))
  await assert.rejects(pack('', { pass: false }), /incomplete/)
  await assert.rejects(
    pack(
      '',
      { pass: true, stage: 'G5', reviews: [1, 2, 3], confirmation: request },
      '',
      [],
      null,
      key,
    ),
    /confirmation/,
  )
})
test('actual G1 stops without review, binds original files and source', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'gate-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const job = {
    theme: 'geometry',
    references: ['test'],
    concept: 'test',
    corrections: [],
    profile: '19',
    batch: '00',
    seed: 1,
    backgrounds: [{}, {}, {}],
    elements: [
      {
        kind: 'small',
        animal: false,
        id: 'test',
        paths: [
          { d: 'M0 0 C0 -40 40 -40 40 0 C40 40 0 40 0 0Z', fill: '#ffcacc' },
        ],
      },
    ],
  }
  const file = dir + '/test.json',
    out = dir + '/00/' + fingerprint(job)
  fs.writeFileSync(file, JSON.stringify(job))
  await assert.rejects(run(file, dir, true), /actual image review/)
  const report = JSON.parse(fs.readFileSync(out + '/report.json'))
  assert(
    !report.pass &&
      !fs.existsSync(out + '/delivery') &&
      !fs.existsSync(out + '/foreground.png'),
  )
  assert.equal(report.files.length, 2)
  verifyFiles(out, report.files)
  fs.appendFileSync(out + '/' + report.files[0].file, 'modified')
  await assert.rejects(run(file, dir), /modified/)
  assert.notEqual(report.version, fingerprint({ ...job, seed: 2 }))
})

test('background edit preserves G1 request, drawing edit invalidates it', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'stage-key-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const file = path.join(dir, 'job.json')
  const job = {
    batch: '00',
    seed: 1,
    profile: '19',
    corrections: [],
    theme: 'geometry',
    references: ['test'],
    concept: 'test',
    backgrounds: [{}, {}, {}],
    elements: [
      {
        id: 'sample',
        kind: 'small',
        animal: false,
        paths: [
          { d: 'M0 0 C0 -40 40 -40 40 0 C40 40 0 40 0 0Z', fill: '#ffcacc' },
        ],
      },
    ],
  }
  async function request() {
    fs.writeFileSync(file, JSON.stringify(job))
    await assert.rejects(run(file, dir), /actual image review/)
    return JSON.parse(
      fs.readFileSync(
        path.join(dir, '00', fingerprint(job), 'G1.request.json'),
      ),
    )
  }
  const first = await request()
  job.backgrounds[2].base = '#ddeef0'
  assert.deepEqual(await request(), first)
  job.elements[0].paths[0].fill = '#ffe1ba'
  assert.notEqual((await request()).version, first.version)
  // Exercise signed transport with synthetic unit-test evidence only.
  job.elements[0].paths[0].fill = '#ffcacc'
  job.backgrounds = [{}, {}, {}]
  const originalDir = path.join(dir, '00', fingerprint(job))
  const keyPath = path.join(dir, 'test-public.pem')
  fs.writeFileSync(keyPath, key)
  const originalKey = process.env.VISION_PUBLIC_KEY
  process.env.VISION_PUBLIC_KEY = keyPath
  t.after(() => {
    if (originalKey === undefined) delete process.env.VISION_PUBLIC_KEY
    else process.env.VISION_PUBLIC_KEY = originalKey
  })
  fs.writeFileSync(
    path.join(originalDir, 'G1.receipt.json'),
    JSON.stringify(
      signed({
        request: hash(first),
        model: 'unit-test',
        tool: 'test-only',
        views: first.images.map((image) => ({
          ...image,
          readRef: 'fixture',
          location: 'fixture',
          observation: 'fixture',
          checks: Object.fromEntries(
            first.checks.map((check) => [check, true]),
          ),
          issues: [],
        })),
      }),
    ),
  )
  job.backgrounds[2].base = '#ccdded'
  fs.writeFileSync(file, JSON.stringify(job))
  await assert.rejects(run(file, dir), /variant balance/)
  const revised = JSON.parse(
    fs.readFileSync(path.join(dir, '00', fingerprint(job), 'report.json')),
  )
  assert.deepEqual(revised.reused, ['G1'])
  assert.deepEqual(
    revised.files.map(({ file, sha256 }) => ({ file, sha256 })),
    first.images,
  )
})
