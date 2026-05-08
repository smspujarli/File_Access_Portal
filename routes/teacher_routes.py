from datetime import datetime, timezone
import secrets

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, session, url_for

from models.models import File, Folder, ShareLink, Teacher, db
from utils.auth_utils import abort_if_not_owner, hash_password, teacher_required, verify_password
from utils.file_utils import (
    allowed_file,
    file_extension,
    folder_storage_path,
    has_quota_for_upload,
    human_size,
    make_stored_filename,
    mimetype_for,
    mb_to_gb,
    resolved_file_path,
    is_audio_file,
    is_image_file,
    is_pdf_file,
    is_video_file,
    safe_remove_file,
    teacher_storage_used_bytes,
)
from utils.log_utils import log_activity

teacher_bp = Blueprint("teacher", __name__)


def get_current_teacher():
    return Teacher.query.get_or_404(session["teacher_id"])


def teacher_folders(teacher_id):
    return Folder.query.filter_by(teacher_id=teacher_id).order_by(Folder.folder_name.asc()).all()


def create_share_link(teacher_id, share_type, file_id=None, folder_id=None, allow_download=False):
    existing = ShareLink.query.filter_by(file_id=file_id, folder_id=folder_id, share_type=share_type).order_by(ShareLink.created_at.asc()).first()
    if existing:
        existing.is_active = True
        existing.expires_at = None
        existing.allow_download = allow_download
        return existing
    share = ShareLink(
        teacher_id=teacher_id,
        file_id=file_id,
        folder_id=folder_id,
        share_type=share_type,
        share_token=secrets.token_urlsafe(32),
        allow_download=allow_download,
    )
    db.session.add(share)
    return share


@teacher_bp.route("/teachers")
def teacher_selection():
    teachers = Teacher.query.filter_by(is_active=True).order_by(Teacher.name.asc()).all()
    return render_template("teacher/selection.html", teachers=teachers)


@teacher_bp.route("/teacher/login/<int:teacher_db_id>", methods=["GET", "POST"])
def teacher_login(teacher_db_id):
    teacher = Teacher.query.get_or_404(teacher_db_id)
    if not teacher.is_active:
        abort(403)
    if request.method == "POST":
        login_id = request.form.get("teacher_id", "").strip()
        password = request.form.get("password", "")
        if login_id == teacher.teacher_login_id and verify_password(teacher.password_hash, password):
            session.clear()
            session["teacher_id"] = teacher.id
            teacher.last_login = datetime.now(timezone.utc)
            log_activity("teacher", teacher.id, "teacher_login", f"{teacher.teacher_login_id} logged in")
            db.session.commit()
            if teacher.force_password_change:
                return redirect(url_for("teacher.change_password"))
            return redirect(url_for("teacher.dashboard"))
        flash("Invalid teacher ID or password.", "danger")
    return render_template("teacher/login.html", teacher=teacher)


@teacher_bp.route("/teacher/logout")
def teacher_logout():
    session.pop("teacher_id", None)
    flash("Logged out.", "info")
    return redirect(url_for("landing"))


@teacher_bp.route("/teacher/dashboard")
@teacher_required
def dashboard():
    teacher = get_current_teacher()
    root_folders = Folder.query.filter_by(teacher_id=teacher.id, parent_folder_id=None).order_by(Folder.folder_name).all()
    recent_uploads = File.query.filter_by(teacher_id=teacher.id, is_deleted=False).order_by(File.uploaded_at.desc()).limit(8).all()
    return render_template(
        "teacher/dashboard.html",
        teacher=teacher,
        folders=root_folders,
        recent_uploads=recent_uploads,
        storage_used=human_size(teacher_storage_used_bytes(teacher.id)),
        quota_gb=mb_to_gb(teacher.storage_quota_mb),
    )


@teacher_bp.route("/teacher/folder/create", methods=["POST"])
@teacher_required
def create_folder():
    teacher = get_current_teacher()
    parent_id = request.form.get("parent_folder_id") or None
    if parent_id:
        parent = Folder.query.get_or_404(int(parent_id))
        abort_if_not_owner(parent, teacher.id)
    folder = Folder(
        teacher_id=teacher.id,
        parent_folder_id=parent_id,
        folder_name=request.form.get("folder_name", "").strip() or "New Folder",
    )
    db.session.add(folder)
    db.session.flush()
    folder_storage_path(teacher.id, folder.id).mkdir(parents=True, exist_ok=True)
    log_activity("teacher", teacher.id, "folder_created", folder.folder_name)
    db.session.commit()
    flash("Folder created.", "success")
    if parent_id:
        return redirect(url_for("teacher.folder_page", folder_id=parent_id))
    return redirect(url_for("teacher.dashboard"))


@teacher_bp.route("/teacher/folder/<int:folder_id>")
@teacher_required
def folder_page(folder_id):
    teacher = get_current_teacher()
    folder = Folder.query.get_or_404(folder_id)
    abort_if_not_owner(folder, teacher.id)
    subfolders = Folder.query.filter_by(teacher_id=teacher.id, parent_folder_id=folder.id).order_by(Folder.folder_name).all()
    files = File.query.filter_by(teacher_id=teacher.id, folder_id=folder.id, is_deleted=False).order_by(File.file_title).all()
    return render_template("teacher/folder.html", teacher=teacher, folder=folder, subfolders=subfolders, files=files)


@teacher_bp.route("/teacher/upload", methods=["GET", "POST"])
@teacher_required
def upload():
    teacher = get_current_teacher()
    if request.method == "POST":
        folder = Folder.query.get_or_404(int(request.form.get("folder_id")))
        abort_if_not_owner(folder, teacher.id)
        uploaded = request.files.get("file")
        if not uploaded or not uploaded.filename:
            flash("Choose a file to upload.", "danger")
            return redirect(url_for("teacher.upload"))
        if not allowed_file(uploaded.filename):
            flash("This file type is not allowed for safety.", "danger")
            return redirect(url_for("teacher.upload"))

        uploaded.stream.seek(0, 2)
        file_size = uploaded.stream.tell()
        uploaded.stream.seek(0)
        if not has_quota_for_upload(teacher, file_size):
            return render_template("errors/storage_limit.html"), 413

        stored_filename = make_stored_filename(uploaded.filename)
        target_dir = folder_storage_path(teacher.id, folder.id)
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / stored_filename
        uploaded.save(target_path)

        file_record = File(
            teacher_id=teacher.id,
            folder_id=folder.id,
            original_filename=uploaded.filename,
            stored_filename=stored_filename,
            file_title=request.form.get("file_title", "").strip() or uploaded.filename,
            description=request.form.get("description", "").strip() or None,
            file_type=file_extension(uploaded.filename),
            file_size=file_size,
            class_name=request.form.get("class_name", "").strip() or None,
            subject=request.form.get("subject", "").strip() or None,
            chapter=request.form.get("chapter", "").strip() or None,
            storage_path=str(target_path),
        )
        db.session.add(file_record)
        log_activity("teacher", teacher.id, "file_uploaded", uploaded.filename)
        db.session.commit()
        flash("File uploaded.", "success")
        return redirect(url_for("teacher.file_details", file_id=file_record.id))
    return render_template("teacher/upload.html", teacher=teacher, folders=teacher_folders(teacher.id))


@teacher_bp.route("/teacher/file/<int:file_id>")
@teacher_required
def file_details(file_id):
    teacher = get_current_teacher()
    file_record = File.query.get_or_404(file_id)
    abort_if_not_owner(file_record, teacher.id)
    share = ShareLink.query.filter_by(file_id=file_record.id).order_by(ShareLink.created_at.asc()).first()
    return render_template(
        "teacher/file_details.html",
        file=file_record,
        share=share,
        human_size=human_size,
        is_video_file=is_video_file,
        is_audio_file=is_audio_file,
        is_image_file=is_image_file,
        is_pdf_file=is_pdf_file,
    )


@teacher_bp.route("/teacher/file/<int:file_id>/preview")
@teacher_required
def preview_file(file_id):
    teacher = get_current_teacher()
    file_record = File.query.get_or_404(file_id)
    abort_if_not_owner(file_record, teacher.id)
    if file_record.is_deleted:
        abort(404)
    file_path = resolved_file_path(file_record)
    if not file_path:
        return render_template("errors/file_unavailable.html"), 404
    return send_file(file_path, mimetype=mimetype_for(file_record), as_attachment=False, download_name=file_record.original_filename, conditional=True)


@teacher_bp.route("/teacher/file/<int:file_id>/delete", methods=["POST"])
@teacher_required
def delete_file(file_id):
    teacher = get_current_teacher()
    file_record = File.query.get_or_404(file_id)
    abort_if_not_owner(file_record, teacher.id)
    file_path = resolved_file_path(file_record)
    file_record.is_deleted = True
    safe_remove_file(file_path or file_record.storage_path)
    log_activity("teacher", teacher.id, "file_deleted", file_record.original_filename)
    db.session.commit()
    flash("File deleted.", "info")
    return redirect(url_for("teacher.folder_page", folder_id=file_record.folder_id))


@teacher_bp.route("/teacher/file/<int:file_id>/share", methods=["POST"])
@teacher_required
def share_file(file_id):
    teacher = get_current_teacher()
    file_record = File.query.get_or_404(file_id)
    abort_if_not_owner(file_record, teacher.id)
    share = create_share_link(teacher.id, "file", file_id=file_record.id, allow_download=request.form.get("allow_download") == "on")
    log_activity("teacher", teacher.id, "share_created", f"File share for {file_record.original_filename}")
    db.session.commit()
    flash("Share link created.", "success")
    return redirect(url_for("teacher.file_details", file_id=file_record.id))


@teacher_bp.route("/teacher/folder/<int:folder_id>/share", methods=["POST"])
@teacher_required
def share_folder(folder_id):
    teacher = get_current_teacher()
    folder = Folder.query.get_or_404(folder_id)
    abort_if_not_owner(folder, teacher.id)
    share = create_share_link(teacher.id, "folder", folder_id=folder.id, allow_download=request.form.get("allow_download") == "on")
    log_activity("teacher", teacher.id, "share_created", f"Folder share for {folder.folder_name}")
    db.session.commit()
    flash("Folder share link created.", "success")
    return redirect(url_for("teacher.shares"))


@teacher_bp.route("/teacher/shares")
@teacher_required
def shares():
    teacher = get_current_teacher()
    teacher_shares = ShareLink.query.filter_by(teacher_id=teacher.id).order_by(ShareLink.created_at.desc()).all()
    available_shares = []
    for share in teacher_shares:
        if share.share_type == "file" and share.file and not share.file.is_deleted and resolved_file_path(share.file):
            available_shares.append(share)
        elif share.share_type == "folder" and share.folder:
            available_shares.append(share)
    return render_template("teacher/shares.html", shares=available_shares)


@teacher_bp.route("/teacher/change-password", methods=["GET", "POST"])
@teacher_required
def change_password():
    teacher = get_current_teacher()
    if request.method == "POST":
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")
        if not verify_password(teacher.password_hash, current_password):
            flash("Current password is incorrect.", "danger")
        elif new_password != confirm_password:
            flash("New passwords do not match.", "danger")
        else:
            teacher.password_hash = hash_password(new_password)
            teacher.force_password_change = False
            log_activity("teacher", teacher.id, "password_changed", "Teacher changed password")
            db.session.commit()
            flash("Password changed.", "success")
            return redirect(url_for("teacher.dashboard"))
    return render_template("teacher/change_password.html")
