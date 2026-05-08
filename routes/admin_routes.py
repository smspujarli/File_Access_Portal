from datetime import datetime, timezone

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from config import Config
from models.models import Admin, File, ShareLink, Teacher, db
from utils.auth_utils import admin_required, hash_password, verify_password
from utils.file_utils import gb_to_mb, human_size, mb_to_gb, teacher_storage_used_bytes
from utils.log_utils import log_activity

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        admin = Admin.query.filter_by(username=username).first()
        if admin and verify_password(admin.password_hash, password):
            session.clear()
            session["admin_id"] = admin.id
            admin.last_login = datetime.now(timezone.utc)
            log_activity("admin", admin.id, "admin_login", f"Admin {username} logged in")
            db.session.commit()
            return redirect(url_for("admin.admin_dashboard"))
        flash("Invalid admin username or password.", "danger")
    return render_template("admin/login.html")


@admin_bp.route("/logout")
def admin_logout():
    session.pop("admin_id", None)
    flash("Admin logged out.", "info")
    return redirect(url_for("landing"))


@admin_bp.route("/dashboard")
@admin_required
def admin_dashboard():
    total_storage = db.session.query(db.func.coalesce(db.func.sum(File.file_size), 0)).filter_by(is_deleted=False).scalar()
    stats = {
        "total_teachers": Teacher.query.count(),
        "total_files": File.query.filter_by(is_deleted=False).count(),
        "total_storage": human_size(total_storage),
        "share_links": ShareLink.query.count(),
        "recent_uploads": File.query.filter_by(is_deleted=False).order_by(File.uploaded_at.desc()).limit(8).all(),
    }
    return render_template("admin/dashboard.html", stats=stats)


@admin_bp.route("/teachers")
@admin_required
def manage_teachers():
    teachers = Teacher.query.order_by(Teacher.name.asc()).all()
    usage = {teacher.id: human_size(teacher_storage_used_bytes(teacher.id)) for teacher in teachers}
    return render_template("admin/teachers.html", teachers=teachers, usage=usage)


@admin_bp.route("/teachers/add", methods=["GET", "POST"])
@admin_required
def add_teacher():
    if request.method == "POST":
        quota_gb = request.form.get("storage_quota_gb") or mb_to_gb(Config.DEFAULT_TEACHER_QUOTA_MB)
        teacher = Teacher(
            name=request.form.get("name", "").strip(),
            teacher_login_id=request.form.get("teacher_login_id", "").strip(),
            email=request.form.get("email", "").strip() or None,
            phone=request.form.get("phone", "").strip() or None,
            storage_quota_mb=gb_to_mb(quota_gb),
            is_active=request.form.get("is_active") == "on",
            password_hash=hash_password(request.form.get("password", "")),
        )
        db.session.add(teacher)
        log_activity("admin", session["admin_id"], "teacher_created", f"Created teacher {teacher.teacher_login_id}")
        db.session.commit()
        flash("Teacher created.", "success")
        return redirect(url_for("admin.manage_teachers"))
    return render_template("admin/teacher_form.html", teacher=None, mb_to_gb=mb_to_gb)


@admin_bp.route("/teachers/edit/<int:teacher_id>", methods=["GET", "POST"])
@admin_required
def edit_teacher(teacher_id):
    teacher = Teacher.query.get_or_404(teacher_id)
    if request.method == "POST":
        teacher.name = request.form.get("name", "").strip()
        teacher.teacher_login_id = request.form.get("teacher_login_id", "").strip()
        teacher.email = request.form.get("email", "").strip() or None
        teacher.phone = request.form.get("phone", "").strip() or None
        teacher.storage_quota_mb = gb_to_mb(request.form.get("storage_quota_gb") or mb_to_gb(teacher.storage_quota_mb))
        teacher.is_active = request.form.get("is_active") == "on"
        if request.form.get("password"):
            teacher.password_hash = hash_password(request.form["password"])
        log_activity("admin", session["admin_id"], "teacher_updated", f"Updated teacher {teacher.teacher_login_id}")
        db.session.commit()
        flash("Teacher updated.", "success")
        return redirect(url_for("admin.manage_teachers"))
    return render_template("admin/teacher_form.html", teacher=teacher, mb_to_gb=mb_to_gb)


@admin_bp.route("/teachers/reset-password/<int:teacher_id>", methods=["GET", "POST"])
@admin_required
def reset_teacher_password(teacher_id):
    teacher = Teacher.query.get_or_404(teacher_id)
    if request.method == "POST":
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")
        if new_password != confirm_password:
            flash("Passwords do not match.", "danger")
        else:
            teacher.password_hash = hash_password(new_password)
            teacher.force_password_change = request.form.get("force_password_change") == "on"
            log_activity("admin", session["admin_id"], "teacher_password_reset", f"Reset password for {teacher.teacher_login_id}")
            db.session.commit()
            flash("Teacher password reset.", "success")
            return redirect(url_for("admin.manage_teachers"))
    return render_template("admin/reset_password.html", teacher=teacher)


@admin_bp.route("/files")
@admin_required
def admin_files():
    files = File.query.filter_by(is_deleted=False).order_by(File.uploaded_at.desc()).all()
    return render_template("admin/files.html", files=files)


@admin_bp.route("/storage")
@admin_required
def storage_report():
    teachers = Teacher.query.order_by(Teacher.name).all()
    return render_template("admin/storage.html", teachers=teachers, usage=teacher_storage_used_bytes, human_size=human_size, mb_to_gb=mb_to_gb)


@admin_bp.route("/logs")
@admin_required
def logs():
    from models.models import ActivityLog

    logs_list = ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(200).all()
    return render_template("admin/logs.html", logs=logs_list)


@admin_bp.route("/backup")
@admin_required
def backup():
    return render_template("admin/backup.html")


@admin_bp.route("/settings")
@admin_required
def settings():
    return render_template("admin/settings.html")
