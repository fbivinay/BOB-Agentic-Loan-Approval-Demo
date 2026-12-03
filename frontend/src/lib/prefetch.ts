import { api } from './api'
import { cached, cacheGeneration, remember } from './cache'

// The first screen of every page a person can open: exactly the paths those pages read with no search or filter set.
// `any`: read only when the person holds one of these permissions (the same the backend asks for), so nothing is refused.
const FIRST_SCREENS: { any: string[]; paths: string[] }[] = [
  // first, so the server has its list of customers ready before the first customer ID is typed on a new enquiry
  { any: ['enquiry.manage'], paths: ['/customers/suggest?q=00'] },
  { any: ['enquiry.manage', 'enquiry.view'], paths: ['/enquiries?status=DRAFT', '/enquiries?status=CONVERTED', '/enquiries?status=CLOSED'] },
  { any: ['application.view'], paths: ['/applications', '/applications?status=SANCTIONED', '/applications?status=DISBURSED', '/kyc?limit=1000'] },
  { any: ['decision.make'], paths: ['/review/queue?scope=all&limit=200', '/review/queue?scope=mine&limit=200', '/review/queue?scope=unassigned&limit=200'] },
  { any: ['system.view'], paths: ['/system/health'] },
  { any: ['analytics.view'], paths: ['/analytics/overview'] },
]

/** Reads those screens in the background, one at a time, so opening a page shows its data at once (useApi still re-reads it).
 *  One request at a time keeps the small free backend free for whatever the person is doing on screen. */
export async function prefetchFirstScreens(permissions: string[], signal: AbortSignal) {
  const gen = cacheGeneration()
  const paths = FIRST_SCREENS.filter((s) => s.any.some((p) => permissions.includes(p))).flatMap((s) => s.paths)
  for (const path of paths) {
    if (signal.aborted) return
    if (cached(path) !== undefined) continue
    try {
      remember(path, await api(path, { quiet: true, signal }), gen)
    } catch {
      // nothing lost: the page reads it itself when opened
    }
  }
}
