import { createHash, verify, createPublicKey } from 'node:crypto'
import fs from 'node:fs'
import assert from 'node:assert/strict'
export const hash = (x) =>
  createHash('sha256')
    .update(Buffer.isBuffer(x) ? x : JSON.stringify(x))
    .digest('hex')
export const checks = {
  G1: [
    'blindIdentity',
    'structure',
    'connections',
    'proportions',
    'curves',
    'palette',
    'frontality',
    'originality',
  ],
  G3: ['density', 'corridors', 'repetition', 'shapes', 'stagger', 'overlap'],
  G4: [
    'background',
    'contrast',
    'palette',
    'keywords',
    'pattern',
    'originality',
  ],
}
function signed(receipt, key) {
  const { payload, signature } = receipt
  const publicKey = createPublicKey(key)
  assert(
    publicKey.asymmetricKeyType === 'ed25519' &&
      verify(
        null,
        Buffer.from(JSON.stringify(payload)),
        publicKey,
        Buffer.from(signature, 'base64'),
      ),
    'invalid signature',
  )
  return payload
}
export function review(request, receipt, key) {
  assert(key && receipt, 'visual review unavailable')
  const p = signed(receipt, key)
  assert(
    p.request === hash(request) && p.model?.trim() && p.tool?.trim(),
    'missing or stale visual evidence',
  )
  assert(
    Array.isArray(p.views) && p.views.length === request.images.length,
    'missing image',
  )
  for (const image of request.images) {
    const view = p.views.find(
      (v) => v.file === image.file && v.sha256 === image.sha256,
    )
    assert(
      view?.readRef?.trim() &&
        view.location?.trim() &&
        view.observation?.trim(),
      'missing actual read or location ' + image.file,
    )
    assert(
      request.checks.every((k) => typeof view.checks?.[k] === 'boolean'),
      'incomplete checks',
    )
    assert(
      Array.isArray(view.issues) &&
        view.issues.every((x) => x.location?.trim() && x.problem?.trim()),
      'unlocated issue',
    )
    if (request.checks.some((k) => !view.checks[k]))
      assert(view.issues.length, 'diagnose failed check')
  }
  return p
}
export function confirmed(request, receipt, key) {
  assert(key && receipt, 'explicit confirmation required')
  const p = signed(receipt, key)
  assert(
    p.request === hash(request) &&
      p.confirm === true &&
      p.messageRef?.trim() &&
      p.quote?.trim(),
    'missing or stale user confirmation',
  )
}
export function verifyFiles(dir, images) {
  for (const { file, sha256 } of images)
    assert(
      hash(fs.readFileSync(dir + '/' + file)) === sha256,
      'modified ' + file,
    )
}
