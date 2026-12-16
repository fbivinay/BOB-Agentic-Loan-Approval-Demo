"""Live steps of one long request (a document read by the AI, a conversion), polled by the page that started it, so the ticks on screen
follow the real work and say what each step found. The page names the run with a random token; only the staff member who started it
can read it.

ponytail: kept in this process's memory; the API runs as one uvicorn process (render.yaml). Move to the database if it ever runs several."""
import time
from threading import Lock

TTL_SECONDS = 600
_runs: dict[str, dict] = {}
_lock = Lock()


class Steps:
    """`labels`: (key, what is being done) in order. With no token nothing is recorded, so callers never need to check."""

    def __init__(self, token: str | None, owner: object, labels: list[tuple[str, str]]):
        self.token = token
        if not token:
            return
        now = time.time()
        with _lock:
            for t in [t for t, r in _runs.items() if now - r["at"] > TTL_SECONDS]:
                del _runs[t]
            _runs[token] = {"owner": str(owner), "at": now,
                            "steps": [{"key": k, "label": label, "state": "waiting", "detail": None} for k, label in labels]}

    def _set(self, key: str, state: str, detail: str | None = None) -> None:
        if not self.token:
            return
        with _lock:
            run = _runs.get(self.token)
            for s in run["steps"] if run else []:
                if s["key"] == key:
                    s["state"], s["detail"] = state, detail if detail is not None else s["detail"]

    def start(self, key: str) -> None:
        self._set(key, "active")

    def done(self, key: str, detail: str | None = None) -> None:
        self._set(key, "done", detail)

    def fail(self, key: str, detail: str) -> None:
        self._set(key, "failed", detail)


def read(token: str, owner: object) -> list[dict] | None:
    """The steps so far, or None when there is no such run for this person (not started yet, or someone else's)."""
    with _lock:
        run = _runs.get(token)
        return [dict(s) for s in run["steps"]] if run and run["owner"] == str(owner) else None
