import { test } from 'node:test'
import assert from 'node:assert/strict'
import { ACCEPTS, checkUpload } from './upload.ts'

test('checkUpload mirrors the API', () => {
  const ok = { name: 'slip.pdf', type: 'application/pdf', size: 200_000 }
  assert.equal(checkUpload(ok), null)
  assert.equal(checkUpload({ ...ok, size: 10 * 1024 * 1024 + 1 }), 'Files are limited to 10 MB')
  assert.equal(checkUpload({ ...ok, name: 'slip.docx', type: 'application/msword' }), 'Only PDF, PNG and JPEG files are accepted')
  assert.equal(checkUpload({ ...ok, size: 0 }), 'The file is empty')
})

test('checkUpload goes by the extension when the browser gives no type', () => {
  assert.equal(checkUpload({ name: 'scan.JPEG', type: '', size: 1000 }), null)
  assert.equal(checkUpload({ name: 'scan', type: '', size: 1000 }), 'Only PDF, PNG and JPEG files are accepted')
})

test('ACCEPTS matches the API', () => {
  assert.deepEqual(ACCEPTS.ADDRESS_PROOF, ['AADHAAR_MASKED', 'DRIVING_LICENCE', 'PASSPORT'])
  assert.deepEqual(ACCEPTS.BANK_STATEMENT_6M, ['BANK_STATEMENT'])
})
