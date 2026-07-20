from flask import request

from models.models import ActivityLog, db


def log_activity(user_type, user_id, action, details=""):
    log = ActivityLog(
        user_type=user_type,
        user_id=user_id,
        action=action,
        details=details,
        ip_address=request.headers.get("X-Forwarded-For", request.remote_addr),
    )
    db.session.add(log)
