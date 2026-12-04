// An open tab keeps running the build it loaded until a full reload, so a deploy is not seen until then. On moving to another page (never
// while one is being filled in) the live build is checked, at most once a minute, and a newer one is loaded.
let checkedAt = 0

export async function reloadIfNewBuild() {
  if (import.meta.env.DEV || Date.now() - checkedAt < 60_000) return
  checkedAt = Date.now()
  try {
    const r = await fetch('/version.json', { cache: 'no-store' })
    if (!r.ok) return
    const { build } = (await r.json()) as { build?: string }
    if (build && build !== __BUILD__) window.location.reload()
  } catch {
    // offline or blocked: checked again on the next page
  }
}

/** A page's code from an older build is gone after a deploy: load the new build instead of showing a broken page (at most every 10 s). */
export function reloadOnStaleChunks() {
  window.addEventListener('vite:preloadError', (event) => {
    let last = 0
    try { last = Number(sessionStorage.getItem('reloaded-for-new-build') ?? 0) } catch { /* storage blocked */ }
    if (Date.now() - last < 10_000) return
    try { sessionStorage.setItem('reloaded-for-new-build', String(Date.now())) } catch { /* storage blocked */ }
    event.preventDefault()
    window.location.reload()
  })
}
