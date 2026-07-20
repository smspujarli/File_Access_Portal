import mimetypes
import os
import secrets
from pathlib import Path

from flask import current_app
from werkzeug.utils import secure_filename

from models.models import File, db


def allowed_file(filename):
    extension = Path(filename).suffix.lower().lstrip(".")
    if not extension:
        return False
    return extension not in current_app.config["BLOCKED_EXTENSIONS"]


def file_extension(filename):
    return Path(filename).suffix.lower().lstrip(".")


def make_stored_filename(filename):
    safe_name = secure_filename(filename) or "uploaded_file"
    stem = Path(safe_name).stem[:80]
    extension = Path(safe_name).suffix.lower()
    return f"{stem}_{secrets.token_hex(8)}{extension}"


def folder_storage_path(teacher_id, folder_id):
    return current_app.config["UPLOAD_ROOT"] / f"teacher_{teacher_id}" / f"folder_{folder_id}"


def resolved_file_path(file_record):
    teacher_root = current_app.config["UPLOAD_ROOT"] / f"teacher_{file_record.teacher_id}"
    candidates = [
        Path(file_record.storage_path),
        folder_storage_path(file_record.teacher_id, file_record.folder_id) / file_record.stored_filename,
    ]
    for candidate in candidates:
        if candidate.exists() and candidate.is_file():
            return candidate
    if teacher_root.exists():
        for candidate in teacher_root.rglob(file_record.stored_filename):
            if candidate.is_file():
                return candidate
    return None


def teacher_storage_used_bytes(teacher_id):
    used = (
        db.session.query(db.func.coalesce(db.func.sum(File.file_size), 0))
        .filter(File.teacher_id == teacher_id, File.is_deleted.is_(False))
        .scalar()
    )
    return int(used or 0)


def has_quota_for_upload(teacher, new_file_size):
    quota_bytes = teacher.storage_quota_mb * 1024 * 1024
    return teacher_storage_used_bytes(teacher.id) + new_file_size <= quota_bytes


def human_size(num_bytes):
    size = float(num_bytes or 0)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} TB"


def mb_to_gb(megabytes):
    return round((megabytes or 0) / 1024, 2)


def gb_to_mb(gigabytes):
    return int(round(float(gigabytes or 0) * 1024))


def mimetype_for(file_record):
    return mimetypes.guess_type(file_record.original_filename)[0] or "application/octet-stream"


def mimetype_for_name(filename):
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


def is_video_file(file_record):
    return mimetype_for(file_record).startswith("video/")


def is_audio_file(file_record):
    return mimetype_for(file_record).startswith("audio/")


def is_image_file(file_record):
    return mimetype_for(file_record).startswith("image/")


def is_pdf_file(file_record):
    return mimetype_for(file_record) == "application/pdf"


def safe_remove_file(path):
    if not path:
        return
    try:
        os.remove(path)
    except FileNotFoundError:
        return
