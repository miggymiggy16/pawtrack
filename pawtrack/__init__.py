import importlib
from .extensions import app
from .helpers import register_template_helpers
from .security import init_access_gate, init_security
from .services.notifications import register_notification_globals
from .services.qr import register_qr_globals
from .storage import init_mysql, init_storage
init_access_gate(app)
init_security(app)
register_template_helpers(app)
register_qr_globals(app)
register_notification_globals(app)
importlib.import_module(".routes", __name__)
init_mysql()
init_storage()
__all__ = ["app"]