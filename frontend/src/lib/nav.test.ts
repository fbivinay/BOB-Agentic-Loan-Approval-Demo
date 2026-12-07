import { test } from 'node:test'
import assert from 'node:assert/strict'
import { navFor } from './nav.ts'

// Permissions as seeded in supabase/migrations/0004_security_and_seed.sql and 0006_intake_and_documents.sql, 0037 (Assistant Manager has no analytics).
const LO = ['enquiry.manage', 'application.intake', 'document.verify', 'application.forward', 'assessment.view', 'audit.view', 'disbursement.track',
  'disbursement.view', 'policy.view', 'application.view']
const AM = ['enquiry.view', 'assessment.view', 'audit.view', 'decision.make', 'disbursement.release', 'disbursement.view', 'system.view',
  'policy.view', 'application.view']
const BM = [...AM, 'analytics.view', 'application.takeover', 'application.refer', 'terms.adjust', 'policy.activate']

test('navFor per role', () => {
  assert.deepEqual(navFor(LO).map((n) => n.label), ['Overview', 'Enquiries', 'Applications', 'KYC records', 'Disbursements'])
  const mgr = ['Overview', 'Enquiries', 'Applications', 'KYC records', 'Review queue', 'Disbursements', 'Analytics']
  assert.deepEqual(navFor(AM).map((n) => n.label), mgr.filter((l) => l !== 'Review queue' && l !== 'Analytics'))
  assert.deepEqual(navFor(BM).map((n) => n.label), mgr)
})

test('no permissions: only Overview', () => {
  assert.deepEqual(navFor([]).map((n) => n.label), ['Overview'])
})
