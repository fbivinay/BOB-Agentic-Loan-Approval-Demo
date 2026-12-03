"""Settings come from environment variables (a local .env at the repo root in development,
deployment secrets in production). Nothing here is ever logged or returned by an endpoint."""

from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # Supabase (SUPABASE_URL and the anon key are public by design; the service role key is backend only)
    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_db_url: str = ""  # Postgres connection string from the Supabase project settings; backend only

    # Google Cloud / BigQuery sandbox (no billing). Credentials: service account JSON in this variable.
    gcp_project: str = ""
    bq_location: str = "US"
    bq_service_account_json: str = ""
    bq_impersonate_sa: str = ""  # local runs: impersonate this identity (default sa-app-runtime) with application-default credentials

    # Gemini Developer API (free tier)
    gemini_api_key: str = ""

    @field_validator("gemini_api_key", mode="before")
    @classmethod
    def _bare_key(cls, v):
        """A key pasted into a host's settings with spaces, a line break or one pair of quotes around it is rejected by the AI service
        (HTTP 400): keep the key itself."""
        v = str(v or "").strip()
        return v[1:-1].strip() if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"" else v
    gemini_model: str = ""
    # where the free Gemini API is not offered (FAILED_PRECONDITION), its calls go through the relay on Vercel (frontend/api/gemini-relay.js)
    gemini_relay_url: str = ""
    gemini_relay_secret: str = ""
    gemini_daily_cap: int = 200  # stop calling Gemini for the day at this many calls (free-tier guard)

    # Resend (free plan)
    resend_api_key: str = ""
    email_from: str = "onboarding@resend.dev"
    email_redirect_to: str = ""  # every demo email goes here (your own inbox); empty = Resend's test address delivered@resend.dev
    resend_webhook_secret: str = ""  # whsec_... from the Resend webhook settings; unset = the webhook endpoint is off (poll instead)
    resend_daily_cap: int = 80  # stop sending for the day at this many emails (free plan: 100 per day)

    # CORS for the Next.js app
    frontend_origin: str = "http://localhost:3000"
    environment: str = "development"  # "production" on Render: API docs off, HSTS on
    upload_daily_cap: int = 300  # stored uploads per day across all staff (the free storage is 1 GB; the demo logins are public)
    upload_daily_cap_per_staff: int = 150  # and per staff account
    internal_api_token: str = ""  # shared secret for /internal endpoints (GitHub Actions cron); unset = those endpoints are off


settings = Settings()
