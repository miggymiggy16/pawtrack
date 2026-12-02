"""
PawTrack - analytics page and the per-card detail reports
"""
from flask import abort, render_template, request

from ..extensions import app
from ..helpers import page_slice, pager_numbers
from ..security import permission_required
from ..services.analytics import analytics_data
from ..services.analytics_reports import (ANALYTICS_OPEN_IN_REPORTS,
                                          ANALYTICS_REPORTS,
                                          build_analytics_report)


@app.route("/analytics")
@permission_required("analytics.view")
def analytics():
    return render_template("analytics.html", d=analytics_data())


@app.route("/analytics/report/<key>")
@permission_required("analytics.view")
def analytics_report(key):
    if key not in ANALYTICS_REPORTS:
        abort(404)
    r = build_analytics_report(key)
    # Each table on the report pages on its own (?t1=2, ?t2=3, ...), so one long table
    # does not push the others off the screen.
    tables = []
    for idx, t in enumerate(r["tables"], start=1):
        param = f"t{idx}"
        rows, page, pages = page_slice(t["rows"], request.args.get(param, "1"))
        # keep the other tables' pages when this one is paged
        keep = {k: v for k, v in request.args.items() if k != param}
        tables.append({**t, "rows": rows, "total": len(t["rows"]), "page": page, "pages": pages,
                       "page_links": pager_numbers(page, pages), "param": param, "args": keep})
    r = {**r, "tables": tables}
    return render_template("analytics_report.html", r=r, key=key,
                           reports_kind=ANALYTICS_OPEN_IN_REPORTS[key])
