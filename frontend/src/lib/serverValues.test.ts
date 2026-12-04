import { test } from 'node:test'
import assert from 'node:assert/strict'
import { takeServerValues } from './serverValues.ts'

test('server values fill the untouched fields, never replace typing, and report only the newly filled', () => {
  const was = { email: '', city: '', state: 'Karnataka', pincode: '' }
  const form = { email: '', city: 'Mysuru', state: 'Karnataka', pincode: '' } // the officer has typed the city
  const now = { email: 'asha@example.invalid', city: 'Udupi', state: 'Kerala', pincode: '' }
  assert.deepEqual(takeServerValues(form, was, now), {
    form: { email: 'asha@example.invalid', city: 'Mysuru', state: 'Kerala', pincode: '' },
    filled: ['email'],
  })
})
