import csv
import io
import secrets
from datetime import date, datetime, timedelta

from flask import (Response, abort, flash, jsonify, redirect, render_template,
                   request, url_for)

from ..config import PAYMENT_METHODS
from ..extensions import app
from ..helpers import _safe_cell, money, now_str, parse_date
from ..security import (can, current_user, login_required,
                        permission_required)
from ..services.pos import (create_return, create_sale, filter_sales, pos_catalog,
                            sale_summary, void_sale)
from ..storage import edit, get_settings, load, next_id


# _page_links
def _page_links(page, pages):
    if pages <= 1:
        return [1]
    wanted = {1, pages, page - 1, page, page + 1}
    wanted = {n for n in wanted if 1 <= n <= pages}
    links, prev = [], 0
    for n in sorted(wanted):
        if n - prev > 1:
            links.append(None)
        links.append(n)
        prev = n
    return links


# _sale_args
def _sale_args():
    today = date.today()
    args = {k: request.args.get(k, "").strip() for k in ("date_from", "date_to", "cashier", "payment", "status", "q")}
    if "date_from" not in request.args:
        args["date_from"] = (today - timedelta(days=29)).isoformat()
    if "date_to" not in request.args:
        args["date_to"] = today.isoformat()
    for k in ("date_from", "date_to"):
        if args[k] and not parse_date(args[k]):
            args[k] = ""
    return args


@app.route("/pos")
@permission_required("pos.use")
# pos_screen
def pos_screen():
    me = current_user()
    mine = filter_sales({"date_from": date.today().isoformat(), "date_to": date.today().isoformat()},
                        only_cashier=me["username"])
    animals = sorted(load("animals"), key=lambda a: a["animal_id"])
    return render_template("pos.html", catalog=pos_catalog(), payments=PAYMENT_METHODS,
                           token=secrets.token_hex(8), recent=mine[:6], today_summary=sale_summary(mine),
                           animals=[{"id": a["animal_id"], "name": a["animal_name"]} for a in animals])


@app.route("/pos/checkout", methods=["POST"])
@permission_required("pos.use")
# pos_checkout
def pos_checkout():
    sale, err, dup = create_sale(request.form, current_user())
    if err:
        return jsonify(ok=False, error=err), 400
    return jsonify(ok=True, duplicate=dup, sale_id=sale["sale_id"],
                   receipt_url=url_for("sale_receipt", sale_id=sale["sale_id"], new=1))


@app.route("/pos/sales")
@permission_required("pos.use")
# pos_my_sales
def pos_my_sales():
    me = current_user()
    args = {k: request.args.get(k, "").strip() for k in ("date_from", "date_to", "q")}
    if "date_from" not in request.args and "date_to" not in request.args:
        args["date_from"] = args["date_to"] = date.today().isoformat()
    for k in ("date_from", "date_to"):
        if args[k] and not parse_date(args[k]):
            args[k] = ""
    rows = filter_sales(args, only_cashier=me["username"])
    return render_template("pos_sales.html", rows=rows[:300], total=len(rows), args=args,
                           summary=sale_summary(rows), payments=list(PAYMENT_METHODS))


@app.route("/pos/receipt/<sale_id>")
@login_required
# sale_receipt
def sale_receipt(sale_id):
    sale = next((s for s in load("pos_sales") if s["sale_id"] == sale_id), None)
    if not sale:
        abort(404)
    if can("pos.use"):
        if sale["cashier"] != current_user()["username"]:
            abort(403)
    elif not can("pos.data"):
        abort(403)
    return render_template("receipt.html", s=sale, is_new=bool(request.args.get("new")) and can("pos.use"),
                           return_eligible=can("pos.use") and sale.get("status") == "Completed"
                           and sale.get("type") != "return"
                           and (lambda d: d and (date.today() - d).days <= 7)(parse_date(sale.get("date"))))


@app.route("/sales")
@permission_required("pos.data")
# sales_list
def sales_list():
    args = _sale_args()
    rows = filter_sales(args)
    cashiers = sorted({s["cashier"] for s in load("pos_sales")})
    payments = list(PAYMENT_METHODS)
    for s in load("pos_sales"):
        m = s.get("payment_method")
        if m and m not in payments:
            payments.append(m)
    try:
        page = int(request.args.get("page", "1"))
    except ValueError:
        page = 1
    per_page = 10
    total = len(rows)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(1, page), pages)
    start = (page - 1) * per_page
    end = start + per_page
    return render_template("sales.html", rows=rows[start:end], total=total, args=args, cashiers=cashiers,
                           payments=payments, summary=sale_summary(rows),
                           show_profit=can("pos.manage"),
                            page=page, pages=pages, per_page=per_page,
                            first=start + 1 if total else 0, last=min(end, total),
                            page_links=_page_links(page, pages))


@app.route("/sales/export")
@permission_required("pos.data")
# sales_export
def sales_export():
    args = _sale_args()
    rows = filter_sales(args)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([get_settings()["clinic"]["name"], "POS sales"])
    w.writerow(["Generated", now_str(), "Filters", ", ".join(f"{k}={v}" for k, v in args.items() if v) or "none"])
    w.writerow([])
    w.writerow(["Sale no.", "Date and time", "Cashier", "Customer", "Animal ID", "Items", "Subtotal", "Discount",
                "Total", "Payment", "Reference", "Cash received", "Change", "Status"])
    for s in rows:
        items = "; ".join(f"{ln['qty']} x {ln['name']}" for ln in s["items"])
        w.writerow([_safe_cell(c) for c in (
            s["sale_id"], s["datetime"], s["cashier"], s.get("customer_name", ""), s.get("animal_id", ""), items,
            f"{s['subtotal']:.2f}", f"{s['discount']:.2f}", f"{s['total']:.2f}", s["payment_method"],
            s.get("reference", ""), f"{s['amount_tendered']:.2f}", f"{s['change']:.2f}",
            s.get("status", "Completed"))])
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    filename = f"PawTrack-sales-{stamp}.csv"
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@app.route("/sales/<sale_id>/void", methods=["POST"])
@permission_required("pos.manage")
# sale_void
def sale_void(sale_id):
    reason = request.form.get("reason", "").strip()[:100]
    if not reason:
        flash("Please give a reason for voiding the sale.", "error")
    else:
        err = void_sale(sale_id, reason, current_user())
        flash(err or f"{sale_id} was voided and its products were returned to stock.", "error" if err else "success")
    return redirect(url_for("sale_receipt", sale_id=sale_id))


@app.route("/sales/<sale_id>/return", methods=["GET", "POST"])
@permission_required("pos.use")
# sale_return
def sale_return(sale_id):
    original = next((s for s in load("pos_sales") if s["sale_id"] == sale_id), None)
    if not original:
        abort(404)
    if original.get("status") != "Completed":
        abort(400, "Only completed sales can be returned.")
    orig_date = parse_date(original.get("date"))
    if not orig_date or (date.today() - orig_date).days > 7:
        abort(400, "Returns are only allowed within 7 days of the sale date.")

    if request.method == "POST":
        reason = request.form.get("return_reason", "").strip()[:100]
        if not reason:
            flash("Please give a reason for the return.", "error")
            return redirect(url_for("sale_return", sale_id=sale_id))

        return_lines = []
        for key, val in request.form.items():
            if key.startswith("return_qty_"):
                item_id = key[len("return_qty_"):]
                try:
                    qty = int(val)
                except ValueError:
                    continue
                if qty > 0:
                    return_lines.append({"item_id": item_id, "qty": qty})

        if not return_lines:
            flash("Select at least one item to return.", "error")
            return redirect(url_for("sale_return", sale_id=sale_id))

        err, ret_sale = create_return(sale_id, return_lines, reason, current_user())
        if err:
            flash(err, "error")
            return redirect(url_for("sale_return", sale_id=sale_id))

        flash(f"Return {ret_sale['sale_id']} recorded. Refund: "
              f"{money(abs(ret_sale['total']))} back to customer.", "success")
        return redirect(url_for("sale_receipt", sale_id=ret_sale["sale_id"], new=1))

    return render_template("pos_return.html", original=original)
