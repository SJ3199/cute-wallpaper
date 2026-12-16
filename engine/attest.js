// Offline transport for an actual multimodal reviewer or an approval custodian.
// Never derives observations, check results or consent from a request.
import fs from 'node:fs'
import path from 'node:path'
import { createPrivateKey, createPublicKey, sign } from 'node:crypto'
import assert from 'node:assert/strict'
import { hash, review, confirmed, verifyFiles } from './vision-review.js'
const [, , file, evidenceFile] = process.argv
assert(
  file?.endsWith('.request.json') && evidenceFile,
  'attest.js request.json evidence.json',
)
const request = JSON.parse(fs.readFileSync(file))
const evidence = JSON.parse(fs.readFileSync(evidenceFile))
const visual = Boolean(request.stage)
const privateKey = createPrivateKey(
  fs.readFileSync(
    process.env[visual ? 'VISION_PRIVATE_KEY' : 'USER_PRIVATE_KEY'],
  ),
)
const key = createPublicKey(privateKey).export({ type: 'spki', format: 'pem' })
verifyFiles(path.dirname(file), request.images)
assert(evidence.version === request.version, 'evidence version')
const payload = { ...evidence, request: hash(request) }
const receipt = {
  payload,
  signature: sign(
    null,
    Buffer.from(JSON.stringify(payload)),
    privateKey,
  ).toString('base64'),
}
if (visual) review(request, receipt, key)
else {
  assert.deepEqual(
    evidence.images,
    request.images,
    'confirm three specific renders',
  )
  confirmed(request, receipt, key)
}
fs.writeFileSync(
  file.replace(/\.request\.json$/, '.receipt.json'),
  JSON.stringify(receipt, null, 2),
  { flag: 'wx' },
)
