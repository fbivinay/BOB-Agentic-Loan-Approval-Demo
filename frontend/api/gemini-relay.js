// The AI relay. The backend runs where the free Gemini API is not offered (Render, Singapore: Google answers FAILED_PRECONDITION), so its
// Gemini calls come through this function, which runs in the US (vercel.json: regions). Locked: the request must carry the shared secret
// (GEMINI_RELAY_SECRET, set on Vercel and on Render), and only a model's generateContent can be called. The backend's own API key travels in
// the x-goog-api-key header and is passed on unchanged; nothing is stored or logged.
export const config = { maxDuration: 60 }

const ALLOWED = /^v1(beta)?\/models\/[\w.-]+:generateContent$/

export default async function handler(req, res) {
  const secret = process.env.GEMINI_RELAY_SECRET
  if (!secret || req.headers['x-relay-secret'] !== secret) return res.status(403).json({ error: 'forbidden' })
  if (req.method !== 'POST') return res.status(405).json({ error: 'POST only' })
  const path = [].concat(req.query.path ?? []).join('/')
  if (!ALLOWED.test(path)) return res.status(400).json({ error: 'not an allowed call' })
  try {
    const r = await fetch(`https://generativelanguage.googleapis.com/${path}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'x-goog-api-key': String(req.headers['x-goog-api-key'] ?? '') },
      body: typeof req.body === 'string' ? req.body : JSON.stringify(req.body ?? {}),
    })
    res.status(r.status).setHeader('content-type', 'application/json').send(await r.text())
  } catch {
    res.status(502).json({ error: 'the AI service could not be reached' })
  }
}
