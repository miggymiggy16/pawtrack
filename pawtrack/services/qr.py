import base64
import io

from flask import current_app, request, url_for

from ..config import QR_DIR
from ..helpers import lan_ip
from ..storage import get_settings


# base_url
def base_url():
    configured = get_settings().get("public_base_url", "").strip().rstrip("/")
    return configured or request.host_url.rstrip("/")


# qr_target
def qr_target(animal):
    return f"{base_url()}/animal/{animal['qr_token']}"


# qr_path
def qr_path(animal_id):
    return QR_DIR / f"{animal_id}.png"


# animal_qr_url
def animal_qr_url(animal):
    if not qr_path(animal["animal_id"]).exists() and not make_qr(animal):
        return None
    return url_for("static", filename=f"qr/{animal['animal_id']}.png")


# make_qr
def make_qr(animal):
    try:
        import qrcode
    except ImportError:
        return False
    QR_DIR.mkdir(parents=True, exist_ok=True)
    qrcode.make(qr_target(animal), box_size=10, border=4).save(str(qr_path(animal["animal_id"])))
    return True


# tag_qr_src
def tag_qr_src(animal):
    try:
        import qrcode
        import qrcode.constants
        qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=1)
        qr.add_data(qr_target(animal))
        qr.make(fit=True)
        buf = io.BytesIO()
        qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        current_app.logger.exception("Could not build the collar tag QR for %s", animal.get("animal_id"))
        return animal_qr_url(animal)


# qr_context
def qr_context(animal):
    base = base_url()
    host = request.host.split(":")[0]
    return {"url": qr_target(animal),
            "local_only": host in ("127.0.0.1", "localhost") and not get_settings().get("public_base_url"),
            "lan_url": f"http://{lan_ip()}:{request.host.split(':')[-1] if ':' in request.host else '5000'}",
            "base": base}


# register_qr_globals
def register_qr_globals(app):
    app.jinja_env.globals.update(animal_qr_url=animal_qr_url)
