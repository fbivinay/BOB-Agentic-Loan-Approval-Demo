"""The BigQuery gold views only read the lakehouse's own application layers (never ground truth). The dashboard's figures come from the
app's database and are tested in supabase/tests/test_lifecycle_analytics_flow.py."""

from pathlib import Path


def test_the_kpi_views_never_read_ground_truth():
    sql = (Path(__file__).resolve().parents[2] / "bigquery" / "gold" / "03_analytics.sql").read_text(encoding="utf-8")
    assert "lh_truth" not in sql and "historical_applications" in sql and "lh_raw.events" in sql
