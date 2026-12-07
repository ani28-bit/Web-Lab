"""Development helper: read the emails the memory mail backend collected, so Postman and scripts can
fetch verification and reset codes. Registered ONLY when MAIL_BACKEND=memory, which the configuration
refuses in production."""
from dataclasses import asdict

from flask import Blueprint, current_app, jsonify, request

bp = Blueprint("dev", __name__, url_prefix="/dev")


@bp.get("/outbox")
def outbox():
    to = (request.args.get("to") or "").strip().lower()
    items = [asdict(m) for m in current_app.extensions["mailer"].outbox if not to or m.to == to]
    return jsonify({"items": items, "count": len(items)})
