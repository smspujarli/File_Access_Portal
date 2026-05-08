from functools import wraps

from flask import abort, redirect, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


def hash_password(password):
    return generate_password_hash(password, method="pbkdf2:sha256", salt_length=16)


def verify_password(password_hash, password):
    return check_password_hash(password_hash, password)


def current_teacher_id():
    return session.get("teacher_id")


def current_admin_id():
    return session.get("admin_id")


def teacher_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_teacher_id():
            return redirect(url_for("teacher.teacher_selection"))
        return view_func(*args, **kwargs)

    return wrapped


def admin_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not current_admin_id():
            return redirect(url_for("admin.admin_login"))
        return view_func(*args, **kwargs)

    return wrapped


def abort_if_not_owner(record, teacher_id):
    if not record or record.teacher_id != teacher_id:
        abort(403)
