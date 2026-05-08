from io import BytesIO

import qrcode
from flask import Blueprint, abort, make_response, render_template, request, send_file

from models.models import File, Folder, ShareLink
from utils.file_utils import human_size, is_audio_file, is_image_file, is_pdf_file, is_video_file, mimetype_for, resolved_file_path
from utils.share_utils import public_url_for

student_bp = Blueprint("student", __name__, url_prefix="/s")


def valid_share_or_none(token):
    share = ShareLink.query.filter_by(share_token=token).first()
    if not share:
        return None
    return share


@student_bp.route("/<share_token>")
def shared_link(share_token):
    share = valid_share_or_none(share_token)
    if not share:
        return render_template("errors/share_expired.html"), 404
    if share.share_type == "file":
        if not share.file or share.file.is_deleted or not resolved_file_path(share.file):
            return render_template("errors/file_unavailable.html"), 404
        return render_template(
            "student/file.html",
            share=share,
            file=share.file,
            human_size=human_size,
            is_video_file=is_video_file,
            is_audio_file=is_audio_file,
            is_image_file=is_image_file,
            is_pdf_file=is_pdf_file,
            mimetype_for=mimetype_for,
        )

    folder = share.folder
    if not folder:
        return render_template("errors/file_unavailable.html"), 404
    subfolders = Folder.query.filter_by(teacher_id=share.teacher_id, parent_folder_id=folder.id).order_by(Folder.folder_name).all()
    files = File.query.filter_by(teacher_id=share.teacher_id, folder_id=folder.id, is_deleted=False).order_by(File.file_title).all()
    return render_template(
        "student/folder.html",
        share=share,
        folder=folder,
        subfolders=subfolders,
        files=files,
        human_size=human_size,
        is_video_file=is_video_file,
        is_audio_file=is_audio_file,
    )


@student_bp.route("/<share_token>/file/<int:file_id>")
def shared_file_player(share_token, file_id):
    share = valid_share_or_none(share_token)
    if not share:
        return render_template("errors/share_expired.html"), 404
    file_record = File.query.get_or_404(file_id)
    if file_record.is_deleted:
        return render_template("errors/file_unavailable.html"), 404
    if not resolved_file_path(file_record):
        return render_template("errors/file_unavailable.html"), 404
    if share.share_type == "file" and share.file_id != file_id:
        abort(403)
    if share.share_type == "folder" and file_record.folder_id != share.folder_id:
        abort(403)
    return render_template("student/video.html", share=share, file=file_record, mimetype_for=mimetype_for)


@student_bp.route("/<share_token>/file/<int:file_id>/raw")
def shared_file_raw(share_token, file_id):
    share = valid_share_or_none(share_token)
    if not share:
        return render_template("errors/share_expired.html"), 404
    file_record = File.query.get_or_404(file_id)
    if file_record.is_deleted:
        return render_template("errors/file_unavailable.html"), 404
    if share.share_type == "file" and share.file_id != file_id:
        abort(403)
    if share.share_type == "folder" and file_record.folder_id != share.folder_id:
        abort(403)
    as_download = request.args.get("download") == "1"
    if as_download and not share.allow_download:
        abort(403)
    file_path = resolved_file_path(file_record)
    if not file_path:
        return render_template("errors/file_unavailable.html"), 404
    return send_file(
        file_path,
        mimetype=mimetype_for(file_record),
        as_attachment=as_download,
        download_name=file_record.original_filename,
        conditional=True,
    )


@student_bp.route("/<share_token>/qr.png")
def share_qr(share_token):
    share = valid_share_or_none(share_token)
    if not share:
        abort(404)
    share_url = public_url_for("student.shared_link", share_token=share.share_token)
    image = qrcode.make(share_url)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    response = make_response(buffer.getvalue())
    response.headers["Content-Type"] = "image/png"
    return response
