from io import BytesIO
from datetime import datetime, timezone, timedelta
import json
import random

import qrcode
from flask import Blueprint, abort, flash, jsonify, make_response, redirect, render_template, request, send_file, url_for

from models.models import File, Folder, Quiz, QuizAnswer, QuizQuestion, QuizSubmission, ShareLink, db
from utils.file_utils import human_size, is_audio_file, is_image_file, is_pdf_file, is_video_file, mimetype_for, resolved_file_path
from utils.share_utils import public_url_for

student_bp = Blueprint("student", __name__, url_prefix="/s")


def valid_share_or_none(token):
    share = ShareLink.query.filter_by(share_token=token).first()
    if not share:
        return None
    return share


def valid_quiz_or_none(token):
    return Quiz.query.filter_by(share_token=token, is_active=True).first()


def active_quiz_questions(quiz):
    return [question for question in quiz.questions if not question.is_deleted]


def quiz_questions_for_order(quiz, order_values):
    question_by_id = {question.id: question for question in quiz.questions}
    ordered = [question_by_id.get(question_id) for question_id in order_values if question_by_id.get(question_id)]
    if ordered:
        return ordered
    return active_quiz_questions(quiz)


def answer_value_for_question(question):
    if question.question_type == "descriptive":
        return request.form.get(f"question_{question.id}", "").strip()
    if question.question_type == "mcq_single":
        return request.form.get(f"question_{question.id}", "").strip()
    return request.form.getlist(f"question_{question.id}")


def parse_question_order(raw_order, quiz):
    try:
        order_values = [int(value) for value in json.loads(raw_order or "[]")]
    except (TypeError, ValueError, json.JSONDecodeError):
        order_values = []
    valid_ids = {question.id for question in active_quiz_questions(quiz)}
    return [question_id for question_id in order_values if question_id in valid_ids]


def parse_started_at(raw_started_at):
    if not raw_started_at:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(raw_started_at)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return datetime.now(timezone.utc)


def folder_is_inside_share(share, folder):
    if share.share_type != "folder" or not folder or folder.teacher_id != share.teacher_id:
        return False

    current = folder
    while current:
        if current.id == share.folder_id:
            return True
        current = current.parent
    return False


def file_is_allowed_for_share(share, file_record):
    if share.share_type == "file":
        return share.file_id == file_record.id

    if share.share_type == "folder":
        return folder_is_inside_share(share, file_record.folder)

    return False


def render_shared_folder(share, folder):
    if not folder_is_inside_share(share, folder):
        abort(403)

    subfolders = Folder.query.filter_by(teacher_id=share.teacher_id, parent_folder_id=folder.id).order_by(Folder.folder_name).all()
    files = File.query.filter_by(teacher_id=share.teacher_id, folder_id=folder.id, is_deleted=False).order_by(File.file_title).all()
    parent_folder = folder.parent if folder.id != share.folder_id and folder_is_inside_share(share, folder.parent) else None
    return render_template(
        "student/folder.html",
        share=share,
        folder=folder,
        parent_folder=parent_folder,
        subfolders=subfolders,
        files=files,
        human_size=human_size,
        is_video_file=is_video_file,
        is_audio_file=is_audio_file,
    )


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
    return render_shared_folder(share, folder)


@student_bp.route("/<share_token>/folder/<int:folder_id>")
def shared_folder(share_token, folder_id):
    share = valid_share_or_none(share_token)
    if not share:
        return render_template("errors/share_expired.html"), 404
    if share.share_type != "folder":
        abort(403)

    folder = Folder.query.get_or_404(folder_id)
    return render_shared_folder(share, folder)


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
    if not file_is_allowed_for_share(share, file_record):
        abort(403)
    back_url = public_url_for("student.shared_link", share_token=share.share_token)
    if share.share_type == "folder":
        back_url = public_url_for("student.shared_folder", share_token=share.share_token, folder_id=file_record.folder_id)
    return render_template("student/video.html", share=share, file=file_record, mimetype_for=mimetype_for, back_url=back_url)


@student_bp.route("/<share_token>/file/<int:file_id>/raw")
def shared_file_raw(share_token, file_id):
    share = valid_share_or_none(share_token)
    if not share:
        return render_template("errors/share_expired.html"), 404
    file_record = File.query.get_or_404(file_id)
    if file_record.is_deleted:
        return render_template("errors/file_unavailable.html"), 404
    if not file_is_allowed_for_share(share, file_record):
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


@student_bp.route("/quiz/<share_token>", methods=["GET", "POST"])
def shared_quiz(share_token):
    quiz = valid_quiz_or_none(share_token)
    if not quiz:
        return render_template("errors/share_expired.html"), 404
    questions = active_quiz_questions(quiz)

    if request.method == "POST":
        student_name = request.form.get("student_name", "").strip()
        class_name = request.form.get("class_name", "").strip()
        subject = request.form.get("subject", "").strip()
        started_at = parse_started_at(request.form.get("started_at"))
        question_order = parse_question_order(request.form.get("question_order"), quiz)
        ordered_questions = quiz_questions_for_order(quiz, question_order)
        submitted_answers = {}
        missing_required_ids = []
        if not student_name or not class_name or not subject:
            flash("Name, Class, and Subject are required before submitting the quiz.", "danger")
            return render_template("student/quiz.html", quiz=quiz, questions=ordered_questions, started_at=started_at.isoformat(), question_order=json.dumps(question_order), submitted_answers={}, missing_required_ids=[])

        if quiz.time_limit_minutes:
            allowed_until = started_at + timedelta(minutes=quiz.time_limit_minutes, seconds=30)
            if datetime.now(timezone.utc) > allowed_until:
                flash("The quiz time has ended. Please speak to your teacher.", "danger")
                return render_template("student/quiz.html", quiz=quiz, questions=ordered_questions, started_at=started_at.isoformat(), question_order=json.dumps(question_order), submitted_answers={}, missing_required_ids=[], time_expired=True)

        for question in ordered_questions:
            value = answer_value_for_question(question)
            submitted_answers[question.id] = value
            if question.is_required and (not value or value == []):
                missing_required_ids.append(question.id)

        if missing_required_ids:
            flash("Please answer all required questions before submitting.", "danger")
            return render_template(
                "student/quiz.html",
                quiz=quiz,
                questions=ordered_questions,
                started_at=started_at.isoformat(),
                question_order=json.dumps([question.id for question in ordered_questions]),
                submitted_answers=submitted_answers,
                missing_required_ids=missing_required_ids,
            )

        submission = QuizSubmission(
            quiz_id=quiz.id,
            student_name=student_name,
            class_name=class_name,
            subject=subject,
            started_at=started_at,
            question_order=json.dumps([question.id for question in ordered_questions]),
            time_limit_minutes_snapshot=quiz.time_limit_minutes,
        )
        db.session.add(submission)
        db.session.flush()

        for question in ordered_questions:
            if question.question_type == "descriptive":
                answer_text = submitted_answers.get(question.id, "")
                db.session.add(QuizAnswer(submission_id=submission.id, question_id=question.id, answer_text=answer_text))
            elif question.question_type == "mcq_single":
                selected = submitted_answers.get(question.id, "")
                db.session.add(QuizAnswer(submission_id=submission.id, question_id=question.id, selected_option_ids=selected))
            else:
                selected = submitted_answers.get(question.id, [])
                db.session.add(QuizAnswer(submission_id=submission.id, question_id=question.id, selected_option_ids=",".join(selected)))

        db.session.commit()
        return render_template("student/quiz_submitted.html", quiz=quiz, submission=submission)

    question_ids = [question.id for question in questions]
    if quiz.randomize_questions:
        random.shuffle(question_ids)
    ordered_questions = quiz_questions_for_order(quiz, question_ids)
    return render_template(
        "student/quiz.html",
        quiz=quiz,
        questions=ordered_questions,
        started_at=datetime.now(timezone.utc).isoformat(),
        question_order=json.dumps([question.id for question in ordered_questions]),
        submitted_answers={},
        missing_required_ids=[],
    )


@student_bp.route("/quiz/<share_token>/timer")
def quiz_timer(share_token):
    quiz = valid_quiz_or_none(share_token)
    if not quiz:
        abort(404)
    return jsonify({"time_limit_minutes": quiz.time_limit_minutes})


@student_bp.route("/quiz/<share_token>/question/<int:question_id>/media")
def quiz_question_media(share_token, question_id):
    quiz = valid_quiz_or_none(share_token)
    if not quiz:
        abort(404)
    question = QuizQuestion.query.get_or_404(question_id)
    if question.quiz_id != quiz.id or not question.media_path:
        abort(404)
    return send_file(question.media_path, as_attachment=False)


@student_bp.route("/quiz/<share_token>/qr.png")
def quiz_qr(share_token):
    quiz = valid_quiz_or_none(share_token)
    if not quiz:
        abort(404)
    quiz_url = public_url_for("student.shared_quiz", share_token=quiz.share_token)
    image = qrcode.make(quiz_url)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    response = make_response(buffer.getvalue())
    response.headers["Content-Type"] = "image/png"
    if request.args.get("download") == "1":
        response.headers["Content-Disposition"] = f'attachment; filename="{quiz.title.replace(" ", "_")}_qr.png"'
    return response
