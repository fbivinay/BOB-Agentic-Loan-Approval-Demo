import { toast } from 'sonner'

// An open tab keeps running the build it loaded until a full reload, so a deploy is not seen until then. The live build is checked
// (at most every 10 s) on moving to another page, and when the tab comes back into view, e.g. after switching windows.
// Moving to another page loads a newer build straight away (nothing is being filled in then); coming back to the tab only offers it,
// with a Reload button, so a half-filled form is never thrown away.
let checkedAt = 0
let newer = false

async function newBuildLive(): Promise<boolean> {
  if (import.meta.env.DEV || newer) return newer
  if (Date.now() - checkedAt < 10_000) return false
  checkedAt = Date.now()
  try {
    const r = await fetch('/version.json', { cache: 'no-store' })
    if (r.ok) {
      const { build } = (await r.json()) as { build?: string }
      newer = !!build && build !== __BUILD__
    }
  } catch {
    // offline or blocked: checked again later
  }
  return newer
}

export async function reloadIfNewBuild() {
  if (await newBuildLive()) window.location.reload()
}

/** Back in the tab and a newer build is live: say so, with a button to load it. */
export function offerNewBuild() {
  const check = async () => {
    if (document.visibilityState !== 'visible' || newer) return
    if (await newBuildLive())
      toast('A newer version of the app is ready', { duration: Infinity, action: { label: 'Reload', onClick: () => window.location.reload() } })
  }
  document.addEventListener('visibilitychange', check)
  window.addEventListener('focus', check)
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
