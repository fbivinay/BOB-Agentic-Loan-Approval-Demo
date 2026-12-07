-- Analytics is for the Branch Manager only (owner request, 2026-12-07): the Assistant Manager loses analytics.view,
-- so the Analytics menu item, page and /analytics/overview are no longer theirs.
DELETE FROM role_permissions WHERE role = 'ASSISTANT_MANAGER' AND permission = 'analytics.view';
