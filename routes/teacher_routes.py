from datetime import datetime, timezone
import json
from pathlib import Path
import secrets

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, send_file, session, url_for

from models.models import File, Folder, Quiz, QuizAnswer, QuizGrade, QuizOption, QuizQuestion, QuizResponseAnnotation, QuizSubmission, ShareLink, Teacher, db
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
from utils.quiz_annotation_utils import (
    annotation_storage_dir,
    atomic_write_bytes,
    build_annotated_pdf,
    validate_annotation_data,
)
from utils.quiz_pdf_utils import build_grades_pdf, build_response_pdf

teacher_bp = Blueprint("teacher", __name__)


def get_current_teacher():
    return Teacher.query.get_or_404(session["teacher_id"])


def teacher_folders(teacher_id):
    return Folder.query.filter_by(teacher_id=teacher_id).order_by(Folder.folder_name.asc()).all()


def get_teacher_quiz_or_404(quiz_id, teacher_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    abort_if_not_owner(quiz, teacher_id)
    return quiz


def get_teacher_submission_or_404(quiz_id, submission_id, teacher_id):
    quiz = get_teacher_quiz_or_404(quiz_id, teacher_id)
    submission = QuizSubmission.query.get_or_404(submission_id)
    if submission.quiz_id != quiz.id:
        abort(404)
    return quiz, submission


def grade_lab_action_token():
    if "grade_lab_action_token" not in session:
        session["grade_lab_action_token"] = secrets.token_urlsafe(32)
    return session["grade_lab_action_token"]


def require_grade_lab_action_token(payload):
    submitted = payload.get("action_token", "") if isinstance(payload, dict) else ""
    expected = session.get("grade_lab_action_token", "")
    if not submitted or not expected or not secrets.compare_digest(submitted, expected):
        abort(403)


def ensure_grade_lab_record(teacher, quiz, submission):
    annotation = submission.annotation
    if annotation:
        expected_dir = annotation_storage_dir(
            current_app.config["UPLOAD_ROOT"],
            teacher.id,
            quiz.id,
            submission.id,
        ).resolve()
        base_pdf_path = Path(annotation.base_pdf_path).resolve()
        try:
            base_pdf_path.relative_to(expected_dir)
        except ValueError:
            raise FileNotFoundError("The frozen response PDF path is invalid.") from None
        if not base_pdf_path.is_file():
            raise FileNotFoundError("The frozen response PDF is missing from storage.")
        return annotation

    target_dir = annotation_storage_dir(
        current_app.config["UPLOAD_ROOT"],
        teacher.id,
        quiz.id,
        submission.id,
    )
    base_pdf_path = target_dir / "original_response.pdf"
    response_pdf = build_response_pdf(submission, submission_answer_rows(submission))
    atomic_write_bytes(base_pdf_path, response_pdf.getvalue())
    annotation = QuizResponseAnnotation(
        submission_id=submission.id,
        annotation_data={"version": 1, "pages": {}},
        base_pdf_path=str(base_pdf_path),
    )
    db.session.add(annotation)
    log_activity(
        "teacher",
        teacher.id,
        "grade_lab_started",
        f"{quiz.title}: {submission.student_name}",
    )
    db.session.commit()
    return annotation


def active_quiz_questions(quiz):
    return [question for question in quiz.questions if not question.is_deleted]


def quiz_question_media_dir(teacher_id, quiz_id, question_id):
    return current_app.config["UPLOAD_ROOT"] / f"teacher_{teacher_id}" / f"quiz_{quiz_id}" / f"question_{question_id}"


def save_question_image(uploaded, teacher_id, quiz_id, question_id):
    if not uploaded or not uploaded.filename:
        return None
    extension = Path(uploaded.filename).suffix.lower().lstrip(".")
    if extension not in {"jpg", "jpeg", "png", "gif", "webp"}:
        raise ValueError("Question image must be JPG, PNG, GIF, or WEBP.")
    stored_filename = f"question_image_{secrets.token_hex(8)}.{extension}"
    target_dir = quiz_question_media_dir(teacher_id, quiz_id, question_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / stored_filename
    uploaded.save(target_path)
    return {
        "original": uploaded.filename,
        "stored": stored_filename,
        "type": extension,
        "path": str(target_path),
    }


def apply_question_media(question, teacher_id, quiz_id):
    remove_media = request.form.get("remove_media") == "on"
    if remove_media:
        safe_remove_file(question.media_path)
        question.media_original_filename = None
        question.media_stored_filename = None
        question.media_type = None
        question.media_path = None

    uploaded = request.files.get("question_image")
    if uploaded and uploaded.filename:
        safe_remove_file(question.media_path)
        media = save_question_image(uploaded, teacher_id, quiz_id, question.id)
        question.media_original_filename = media["original"]
        question.media_stored_filename = media["stored"]
        question.media_type = media["type"]
        question.media_path = media["path"]

    question.video_url = request.form.get("video_url", "").strip() or None


def question_from_form(quiz_id, position=None):
    question_type = request.form.get("question_type", "")
    question_text = request.form.get("question_text", "").strip()
    if question_type not in {"mcq_single", "mcq_multiple", "descriptive"} or not question_text:
        raise ValueError("Choose a valid question type and enter the question.")
    return QuizQuestion(
        quiz_id=quiz_id,
        question_text=question_text,
        question_type=question_type,
        is_required=request.form.get("is_required") == "on",
        position=position or 1,
    )


def replace_question_options(question):
    question.options.clear()
    if question.question_type == "descriptive":
        return

    option_texts = [request.form.get(f"option_{index}", "").strip() for index in range(1, 5)]
    if any(not option for option in option_texts):
        raise ValueError("MCQ questions must have all four options.")

    correct_values = request.form.getlist("correct_options")
    if not correct_values:
        raise ValueError("Select at least one correct option.")
    if question.question_type == "mcq_single" and len(correct_values) != 1:
        raise ValueError("Single-answer MCQ must have exactly one correct option.")

    correct_positions = {int(value) for value in correct_values}
    for position, option_text in enumerate(option_texts, start=1):
        question.options.append(QuizOption(
            option_text=option_text,
            is_correct=position in correct_positions,
            position=position,
        ))


def selected_option_ids(answer):
    if not answer or not answer.selected_option_ids:
        return []
    return [int(value) for value in answer.selected_option_ids.split(",") if value]


def answer_display(question, answer):
    if question.question_type == "descriptive":
        return answer.answer_text if answer and answer.answer_text else "Not answered"
    selected_ids = set(selected_option_ids(answer))
    selected = [option.option_text for option in question.options if option.id in selected_ids]
    return ", ".join(selected) if selected else "Not answered"


def correct_answer_display(question):
    if question.question_type == "descriptive":
        return "Teacher graded"
    correct = [option.option_text for option in question.options if option.is_correct]
    return ", ".join(correct) if correct else "Not marked"


def submission_answer_rows(submission):
    answers = {answer.question_id: answer for answer in submission.answers}
    rows = []
    questions = submission.quiz.questions
    if submission.question_order:
        try:
            ordered_ids = [int(value) for value in json.loads(submission.question_order)]
            question_by_id = {question.id: question for question in submission.quiz.questions}
            ordered_questions = [question_by_id[question_id] for question_id in ordered_ids if question_id in question_by_id]
            if ordered_questions:
                questions = ordered_questions
        except (TypeError, ValueError, json.JSONDecodeError):
            questions = submission.quiz.questions
    for question in questions:
        answer = answers.get(question.id)
        rows.append({
            "question": question,
            "answer": answer_display(question, answer),
            "correct_answer": correct_answer_display(question),
            "grade": next((grade for grade in submission.grades if grade.question_id == question.id), None),
        })
    return rows


def submission_total_marks(submission):
    return sum(grade.marks for grade in submission.grades)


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


@teacher_bp.route("/teacher/quizzes")
@teacher_required
def quizzes():
    teacher = get_current_teacher()
    teacher_quizzes = Quiz.query.filter_by(teacher_id=teacher.id).order_by(Quiz.created_at.desc()).all()
    return render_template("teacher/quizzes.html", teacher=teacher, quizzes=teacher_quizzes)


@teacher_bp.route("/teacher/quizzes/create", methods=["GET", "POST"])
@teacher_required
def create_quiz():
    teacher = get_current_teacher()
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if not title:
            flash("Quiz title is required.", "danger")
            return redirect(url_for("teacher.create_quiz"))
        quiz = Quiz(
            teacher_id=teacher.id,
            title=title,
            description=request.form.get("description", "").strip() or None,
            class_name=request.form.get("class_name", "").strip() or None,
            subject=request.form.get("subject", "").strip() or None,
            time_limit_minutes=int(request.form.get("time_limit_minutes") or 0) or None,
            randomize_questions=request.form.get("randomize_questions") == "on",
            share_token=secrets.token_urlsafe(32),
            is_active=request.form.get("is_active", "on") == "on",
        )
        db.session.add(quiz)
        db.session.commit()
        log_activity("teacher", teacher.id, "quiz_created", title)
        flash("Quiz created. Add questions now.", "success")
        return redirect(url_for("teacher.quiz_detail", quiz_id=quiz.id))
    return render_template("teacher/quiz_form.html", teacher=teacher)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/edit", methods=["GET", "POST"])
@teacher_required
def edit_quiz(quiz_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        if not title:
            flash("Quiz title is required.", "danger")
            return redirect(url_for("teacher.edit_quiz", quiz_id=quiz.id))
        quiz.title = title
        quiz.description = request.form.get("description", "").strip() or None
        quiz.class_name = request.form.get("class_name", "").strip() or None
        quiz.subject = request.form.get("subject", "").strip() or None
        quiz.time_limit_minutes = int(request.form.get("time_limit_minutes") or 0) or None
        quiz.randomize_questions = request.form.get("randomize_questions") == "on"
        quiz.is_active = request.form.get("is_active") == "on"
        log_activity("teacher", teacher.id, "quiz_updated", quiz.title)
        db.session.commit()
        flash("Quiz details updated.", "success")
        return redirect(url_for("teacher.quiz_detail", quiz_id=quiz.id))
    return render_template("teacher/quiz_form.html", teacher=teacher, quiz=quiz)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>")
@teacher_required
def quiz_detail(quiz_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    submissions_count = QuizSubmission.query.filter_by(quiz_id=quiz.id).count()
    return render_template("teacher/quiz_detail.html", teacher=teacher, quiz=quiz, questions=active_quiz_questions(quiz), submissions_count=submissions_count)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/questions/add", methods=["POST"])
@teacher_required
def add_quiz_question(quiz_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    try:
        question = question_from_form(quiz.id, position=len(active_quiz_questions(quiz)) + 1)
        db.session.add(question)
        db.session.flush()
        replace_question_options(question)
        apply_question_media(question, teacher.id, quiz.id)
    except ValueError as error:
        db.session.rollback()
        flash(str(error), "danger")
        return redirect(url_for("teacher.quiz_detail", quiz_id=quiz.id))

    log_activity("teacher", teacher.id, "quiz_question_added", f"{quiz.title}: {question.question_text[:120]}")
    db.session.commit()
    flash("Question added.", "success")
    return redirect(url_for("teacher.quiz_detail", quiz_id=quiz.id))


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/questions/<int:question_id>/edit", methods=["GET", "POST"])
@teacher_required
def edit_quiz_question(quiz_id, question_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    question = QuizQuestion.query.get_or_404(question_id)
    if question.quiz_id != quiz.id or question.is_deleted:
        abort(404)
    if request.method == "POST":
        try:
            question_type = request.form.get("question_type", "")
            question_text = request.form.get("question_text", "").strip()
            if question_type not in {"mcq_single", "mcq_multiple", "descriptive"} or not question_text:
                raise ValueError("Choose a valid question type and enter the question.")
            question.question_type = question_type
            question.question_text = question_text
            question.is_required = request.form.get("is_required") == "on"
            replace_question_options(question)
            apply_question_media(question, teacher.id, quiz.id)
            log_activity("teacher", teacher.id, "quiz_question_updated", f"{quiz.title}: {question.question_text[:120]}")
            db.session.commit()
            flash("Question updated.", "success")
            return redirect(url_for("teacher.quiz_detail", quiz_id=quiz.id))
        except ValueError as error:
            db.session.rollback()
            flash(str(error), "danger")
    return render_template("teacher/quiz_question_form.html", quiz=quiz, question=question)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/questions/<int:question_id>/delete", methods=["POST"])
@teacher_required
def delete_quiz_question(quiz_id, question_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    question = QuizQuestion.query.get_or_404(question_id)
    if question.quiz_id != quiz.id:
        abort(404)
    submissions_count = QuizSubmission.query.filter_by(quiz_id=quiz.id).count()
    if submissions_count:
        question.is_deleted = True
        flash("Question hidden from future attempts. Existing submissions are preserved.", "info")
    else:
        safe_remove_file(question.media_path)
        db.session.delete(question)
        flash("Question deleted.", "info")
    log_activity("teacher", teacher.id, "quiz_question_deleted", f"{quiz.title}: {question.question_text[:120]}")
    db.session.commit()
    return redirect(url_for("teacher.quiz_detail", quiz_id=quiz.id))


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/questions/<int:question_id>/media")
@teacher_required
def quiz_question_media(quiz_id, question_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    question = QuizQuestion.query.get_or_404(question_id)
    if question.quiz_id != quiz.id or not question.media_path:
        abort(404)
    return send_file(question.media_path, as_attachment=False)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses")
@teacher_required
def quiz_responses(quiz_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    submissions = QuizSubmission.query.filter_by(quiz_id=quiz.id).order_by(QuizSubmission.submitted_at.desc()).all()
    return render_template("teacher/quiz_responses.html", teacher=teacher, quiz=quiz, submissions=submissions, submission_total_marks=submission_total_marks)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses/<int:submission_id>")
@teacher_required
def quiz_response_detail(quiz_id, submission_id):
    teacher = get_current_teacher()
    quiz, submission = get_teacher_submission_or_404(quiz_id, submission_id, teacher.id)
    return render_template("teacher/quiz_response_detail.html", quiz=quiz, submission=submission, rows=submission_answer_rows(submission), submission_total_marks=submission_total_marks)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses/<int:submission_id>/pdf")
@teacher_required
def quiz_response_pdf(quiz_id, submission_id):
    teacher = get_current_teacher()
    quiz, submission = get_teacher_submission_or_404(quiz_id, submission_id, teacher.id)
    pdf = build_response_pdf(submission, submission_answer_rows(submission))
    filename = f"{submission.student_name.replace(' ', '_')}_{quiz.title.replace(' ', '_')}_response.pdf"
    return send_file(pdf, mimetype="application/pdf", as_attachment=False, download_name=filename)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses/<int:submission_id>/grade", methods=["GET", "POST"])
@teacher_required
def grade_quiz_response(quiz_id, submission_id):
    teacher = get_current_teacher()
    quiz, submission = get_teacher_submission_or_404(quiz_id, submission_id, teacher.id)
    if request.method == "POST":
        try:
            submission.grade_max_marks = float(request.form.get("maximum_marks", "0") or 0)
            if submission.grade_max_marks < 0:
                raise ValueError
            existing = {grade.question_id: grade for grade in submission.grades}
            for row in submission_answer_rows(submission):
                question = row["question"]
                marks = float(request.form.get(f"marks_{question.id}", "0") or 0)
                if marks < 0:
                    raise ValueError
                grade = existing.get(question.id)
                if grade:
                    grade.marks = marks
                    grade.graded_at = datetime.now(timezone.utc)
                else:
                    db.session.add(QuizGrade(submission_id=submission.id, question_id=question.id, marks=marks))
            submission.graded_at = datetime.now(timezone.utc)
            log_activity("teacher", teacher.id, "quiz_response_graded", f"{quiz.title}: {submission.student_name}")
            db.session.commit()
        except ValueError:
            db.session.rollback()
            flash("Marks must be valid positive numbers.", "danger")
            return redirect(url_for("teacher.grade_quiz_response", quiz_id=quiz.id, submission_id=submission.id))
        flash("Grades saved.", "success")
        return redirect(url_for("teacher.quiz_response_detail", quiz_id=quiz.id, submission_id=submission.id))
    return render_template("teacher/quiz_grade.html", quiz=quiz, submission=submission, rows=submission_answer_rows(submission), submission_total_marks=submission_total_marks)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses/<int:submission_id>/grade-lab")
@teacher_required
def grade_lab(quiz_id, submission_id):
    teacher = get_current_teacher()
    quiz, submission = get_teacher_submission_or_404(quiz_id, submission_id, teacher.id)
    try:
        annotation = ensure_grade_lab_record(teacher, quiz, submission)
    except (OSError, ValueError):
        current_app.logger.exception("Could not prepare Grade Lab for submission %s", submission.id)
        flash("Grade Lab could not prepare this response PDF.", "danger")
        return redirect(url_for("teacher.grade_quiz_response", quiz_id=quiz.id, submission_id=submission.id))
    return render_template(
        "teacher/grade_lab.html",
        quiz=quiz,
        submission=submission,
        annotation=annotation,
        action_token=grade_lab_action_token(),
    )


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses/<int:submission_id>/grade-lab/source.pdf")
@teacher_required
def grade_lab_source_pdf(quiz_id, submission_id):
    teacher = get_current_teacher()
    quiz, submission = get_teacher_submission_or_404(quiz_id, submission_id, teacher.id)
    annotation = submission.annotation
    if not annotation:
        abort(404)
    base_pdf_path = Path(annotation.base_pdf_path).resolve()
    try:
        base_pdf_path.relative_to(current_app.config["UPLOAD_ROOT"].resolve())
    except ValueError:
        abort(404)
    if not base_pdf_path.is_file():
        abort(404)
    filename = f"{submission.student_name.replace(' ', '_')}_{quiz.title.replace(' ', '_')}_original.pdf"
    return send_file(base_pdf_path, mimetype="application/pdf", as_attachment=False, download_name=filename)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses/<int:submission_id>/grade-lab/save", methods=["POST"])
@teacher_required
def save_grade_lab(quiz_id, submission_id):
    teacher = get_current_teacher()
    quiz, submission = get_teacher_submission_or_404(quiz_id, submission_id, teacher.id)
    annotation = submission.annotation
    if not annotation:
        abort(404)
    payload = request.get_json(silent=True) or {}
    require_grade_lab_action_token(payload)
    try:
        revision = int(payload.get("revision", -1))
        annotation_data = validate_annotation_data(payload.get("annotations"))
    except (TypeError, ValueError) as error:
        return jsonify({"ok": False, "message": str(error)}), 400
    if revision != annotation.revision:
        return jsonify({"ok": False, "message": "A newer Grade Lab draft exists. Reload before continuing.", "revision": annotation.revision}), 409
    if annotation.annotation_data != annotation_data:
        annotation.annotation_data = annotation_data
        annotation.revision += 1
        annotation.is_final = False
        db.session.commit()
    return jsonify({"ok": True, "revision": annotation.revision, "is_final": annotation.is_final})


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses/<int:submission_id>/grade-lab/finalize", methods=["POST"])
@teacher_required
def finalize_grade_lab(quiz_id, submission_id):
    teacher = get_current_teacher()
    quiz, submission = get_teacher_submission_or_404(quiz_id, submission_id, teacher.id)
    annotation = submission.annotation
    if not annotation:
        abort(404)
    payload = request.get_json(silent=True) or {}
    require_grade_lab_action_token(payload)
    try:
        revision = int(payload.get("revision", -1))
        annotation_data = validate_annotation_data(payload.get("annotations"))
        if revision != annotation.revision:
            return jsonify({"ok": False, "message": "A newer Grade Lab draft exists. Reload before finalizing.", "revision": annotation.revision}), 409
        output_path = Path(annotation.base_pdf_path).with_name("annotated_response.pdf")
        build_annotated_pdf(annotation.base_pdf_path, payload.get("page_images", {}), output_path)
    except (OSError, TypeError, ValueError) as error:
        current_app.logger.exception("Could not finalize Grade Lab for submission %s", submission.id)
        return jsonify({"ok": False, "message": str(error) or "Could not finalize the annotated PDF."}), 400

    annotation.annotation_data = annotation_data
    annotation.annotated_pdf_path = str(output_path)
    annotation.revision += 1
    annotation.is_final = True
    log_activity(
        "teacher",
        teacher.id,
        "grade_lab_finalized",
        f"{quiz.title}: {submission.student_name}",
    )
    db.session.commit()
    return jsonify({
        "ok": True,
        "revision": annotation.revision,
        "is_final": True,
        "pdf_url": url_for("teacher.annotated_quiz_response_pdf", quiz_id=quiz.id, submission_id=submission.id),
    })


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/responses/<int:submission_id>/annotated.pdf")
@teacher_required
def annotated_quiz_response_pdf(quiz_id, submission_id):
    teacher = get_current_teacher()
    quiz, submission = get_teacher_submission_or_404(quiz_id, submission_id, teacher.id)
    annotation = submission.annotation
    if not annotation or not annotation.is_final or not annotation.annotated_pdf_path:
        abort(404)
    annotated_pdf_path = Path(annotation.annotated_pdf_path).resolve()
    try:
        annotated_pdf_path.relative_to(current_app.config["UPLOAD_ROOT"].resolve())
    except ValueError:
        abort(404)
    if not annotated_pdf_path.is_file():
        abort(404)
    filename = f"{submission.student_name.replace(' ', '_')}_{quiz.title.replace(' ', '_')}_checked.pdf"
    return send_file(
        annotated_pdf_path,
        mimetype="application/pdf",
        as_attachment=request.args.get("download") == "1",
        download_name=filename,
    )


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/grades")
@teacher_required
def quiz_grades(quiz_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    submissions = QuizSubmission.query.filter_by(quiz_id=quiz.id).order_by(QuizSubmission.student_name.asc()).all()
    return render_template("teacher/quiz_grades.html", quiz=quiz, submissions=submissions, submission_total_marks=submission_total_marks)


@teacher_bp.route("/teacher/quizzes/<int:quiz_id>/grades.pdf")
@teacher_required
def quiz_grades_pdf(quiz_id):
    teacher = get_current_teacher()
    quiz = get_teacher_quiz_or_404(quiz_id, teacher.id)
    submissions = QuizSubmission.query.filter_by(quiz_id=quiz.id).order_by(QuizSubmission.student_name.asc()).all()
    grade_rows = {
        submission.id: {
            "marks": f"{submission_total_marks(submission):g} / {submission.grade_max_marks:g}" if submission.grade_max_marks is not None else "Pending"
        }
        for submission in submissions
    }
    pdf = build_grades_pdf(quiz, submissions, grade_rows)
    filename = f"{quiz.title.replace(' ', '_')}_grades.pdf"
    return send_file(pdf, mimetype="application/pdf", as_attachment=True, download_name=filename)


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


@teacher_bp.route("/teacher/folder/<int:folder_id>/rename", methods=["POST"])
@teacher_required
def rename_folder(folder_id):
    teacher = get_current_teacher()
    folder = Folder.query.get_or_404(folder_id)
    abort_if_not_owner(folder, teacher.id)
    new_name = request.form.get("folder_name", "").strip()
    if not new_name:
        flash("Folder name cannot be empty.", "danger")
        return redirect(request.referrer or url_for("teacher.folder_page", folder_id=folder.id))

    folder.folder_name = new_name
    log_activity("teacher", teacher.id, "folder_renamed", new_name)
    db.session.commit()
    flash("Folder renamed.", "success")
    return redirect(request.referrer or url_for("teacher.folder_page", folder_id=folder.id))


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


@teacher_bp.route("/teacher/file/<int:file_id>/rename", methods=["POST"])
@teacher_required
def rename_file(file_id):
    teacher = get_current_teacher()
    file_record = File.query.get_or_404(file_id)
    abort_if_not_owner(file_record, teacher.id)
    if file_record.is_deleted:
        abort(404)

    new_title = request.form.get("file_title", "").strip()
    if not new_title:
        flash("File title cannot be empty.", "danger")
        return redirect(request.referrer or url_for("teacher.file_details", file_id=file_record.id))

    file_record.file_title = new_title
    log_activity("teacher", teacher.id, "file_renamed", new_title)
    db.session.commit()
    flash("File renamed.", "success")
    return redirect(request.referrer or url_for("teacher.file_details", file_id=file_record.id))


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
