"""Analytics for the Branch Manager (analytics.view): personal-loan KPIs read live from the app's own tables, so every action in the
workflow shows at once. Filters: period (since inclusive, until exclusive), customer type and employment. All data is synthetic."""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends

from app import analytics
from app.auth import Staff, require_permission
from app.db import get_conn
from app.routers.enquiries import EMPLOYMENT

router = APIRouter(tags=["analytics"])


@router.get("/analytics/overview")
def overview(since: datetime | None = None, until: datetime | None = None, relationship: Literal["ETB", "NTB"] | None = None,
             employment: EMPLOYMENT | None = None, staff: Staff = Depends(require_permission("analytics.view")), conn=Depends(get_conn)):
    return analytics.overview(conn, since, until, relationship, employment)
