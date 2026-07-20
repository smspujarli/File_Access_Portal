from datetime import datetime, timezone
from pathlib import Path
import secrets
import shutil

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_file, session, url_for

from config import Config
from models.models import (
    Admin,
    File,
    Quiz,
    QuizAnswer,
    QuizGrade,
    QuizOption,
    QuizQuestion,
    QuizResponseAnnotation,
    QuizSubmission,
    ShareLink,
    Teacher,
    db,
)
from utils.auth_utils import admin_required, hash_password, verify_password
from utils.file_utils import gb_to_mb, human_size, mb_to_gb, teacher_storage_used_bytes
from utils.log_utils import log_activity

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


def admin_action_token():
    if "admin_action_token" not in session:
        session["admin_action_token"] = secrets.token_urlsafe(32)
    return session["admin_action_token"]


def require_admin_action_token():
    submitted = request.form.get("action_token", "")
    expected = session.get("admin_action_token", "")
    if not submitted or not expected or not secrets.compare_digest(submitted, expected):
        abort(403)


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
        "total_quizzes": Quiz.query.count(),
        "active_quizzes": Quiz.query.filter_by(is_active=True).count(),
        "recent_uploads": File.query.filter_by(is_deleted=False).order_by(File.uploaded_at.desc()).limit(8).all(),
    }
    return render_template("admin/dashboard.html", stats=stats)


@admin_bp.route("/quizzes")
@admin_required
def admin_quizzes():
    question_count = (
        db.session.query(db.func.count(QuizQuestion.id))
        .filter(QuizQuestion.quiz_id == Quiz.id, QuizQuestion.is_deleted.is_(False))
        .correlate(Quiz)
        .scalar_subquery()
    )
    submission_count = (
        db.session.query(db.func.count(QuizSubmission.id))
        .filter(QuizSubmission.quiz_id == Quiz.id)
        .correlate(Quiz)
        .scalar_subquery()
    )
    query = db.session.query(
        Quiz,
        question_count.label("question_count"),
        submission_count.label("submission_count"),
    ).join(Teacher)

    search = request.args.get("q", "").strip()
    teacher_id = request.args.get("teacher_id", type=int)
    class_name = request.args.get("class_name", "").strip()
    subject = request.args.get("subject", "").strip()
    status = request.args.get("status", "").strip()

    if search:
        pattern = f"%{search}%"
        query = query.filter(
            db.or_(
                Quiz.title.ilike(pattern),
                Teacher.name.ilike(pattern),
                Teacher.teacher_login_id.ilike(pattern),
            )
        )
    if teacher_id:
        query = query.filter(Quiz.teacher_id == teacher_id)
    if class_name:
        query = query.filter(Quiz.class_name == class_name)
    if subject:
        query = query.filter(Quiz.subject == subject)
    if status == "active":
        query = query.filter(Quiz.is_active.is_(True))
    elif status == "inactive":
        query = query.filter(Quiz.is_active.is_(False))

    pagination = query.order_by(Quiz.created_at.desc()).paginate(
        page=request.args.get("page", 1, type=int),
        per_page=50,
        error_out=False,
    )
    teachers = Teacher.query.order_by(Teacher.name.asc()).all()
    classes = [row[0] for row in db.session.query(Quiz.class_name).filter(Quiz.class_name.isnot(None)).distinct().order_by(Quiz.class_name)]
    subjects = [row[0] for row in db.session.query(Quiz.subject).filter(Quiz.subject.isnot(None)).distinct().order_by(Quiz.subject)]
    return render_template(
        "admin/quizzes.html",
        pagination=pagination,
        teachers=teachers,
        classes=classes,
        subjects=subjects,
        action_token=admin_action_token(),
    )


@admin_bp.route("/quizzes/<int:quiz_id>")
@admin_required
def admin_quiz_detail(quiz_id):
    quiz = Quiz.query.get_or_404(quiz_id)
    questions = QuizQuestion.query.filter_by(quiz_id=quiz.id, is_deleted=False).order_by(QuizQuestion.position).all()
    submission_count = QuizSubmission.query.filter_by(quiz_id=quiz.id).count()
    return render_template(
        "admin/quiz_detail.html",
        quiz=quiz,
        questions=questions,
        submission_count=submission_count,
        action_token=admin_action_token(),
    )


@admin_bp.route("/quizzes/<int:quiz_id>/status", methods=["POST"])
@admin_required
def admin_quiz_status(quiz_id):
    require_admin_action_token()
    quiz = Quiz.query.get_or_404(quiz_id)
    quiz.is_active = request.form.get("is_active") == "true"
    action = "quiz_activated_by_admin" if quiz.is_active else "quiz_deactivated_by_admin"
    log_activity(
        "admin",
        session["admin_id"],
        action,
        f'Quiz "{quiz.title}" by {quiz.teacher.name} (quiz ID {quiz.id})',
    )
    db.session.commit()
    flash(f'Quiz "{quiz.title}" is now {"active" if quiz.is_active else "inactive"}.', "success")
    next_url = request.form.get("next", "")
    if not next_url.startswith("/admin/quizzes"):
        next_url = url_for("admin.admin_quiz_detail", quiz_id=quiz.id)
    return redirect(next_url)


@admin_bp.route("/quizzes/<int:quiz_id>/delete", methods=["POST"])
@admin_required
def admin_delete_quiz(quiz_id):
    require_admin_action_token()
    quiz = Quiz.query.get_or_404(quiz_id)
    if request.form.get("confirm_title", "").strip() != quiz.title:
        flash("Quiz title did not match. Nothing was deleted.", "danger")
        return redirect(url_for("admin.admin_quiz_detail", quiz_id=quiz.id))

    title = quiz.title
    teacher_name = quiz.teacher.name
    teacher_id = quiz.teacher_id
    submission_ids = [row[0] for row in db.session.query(QuizSubmission.id).filter_by(quiz_id=quiz.id)]
    question_ids = [row[0] for row in db.session.query(QuizQuestion.id).filter_by(quiz_id=quiz.id)]
    submission_count = len(submission_ids)

    try:
        if submission_ids:
            QuizResponseAnnotation.query.filter(QuizResponseAnnotation.submission_id.in_(submission_ids)).delete(synchronize_session=False)
            QuizGrade.query.filter(QuizGrade.submission_id.in_(submission_ids)).delete(synchronize_session=False)
            QuizAnswer.query.filter(QuizAnswer.submission_id.in_(submission_ids)).delete(synchronize_session=False)
            QuizSubmission.query.filter(QuizSubmission.id.in_(submission_ids)).delete(synchronize_session=False)
        if question_ids:
            QuizOption.query.filter(QuizOption.question_id.in_(question_ids)).delete(synchronize_session=False)
            QuizQuestion.query.filter(QuizQuestion.id.in_(question_ids)).delete(synchronize_session=False)
        db.session.delete(quiz)
        log_activity(
            "admin",
            session["admin_id"],
            "quiz_deleted_by_admin",
            f'Deleted quiz "{title}" by {teacher_name} (quiz ID {quiz_id}, {submission_count} responses)',
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Admin could not delete quiz %s", quiz_id)
        flash("The quiz could not be deleted. No records were removed.", "danger")
        return redirect(url_for("admin.admin_quiz_detail", quiz_id=quiz_id))

    media_dir = current_app.config["UPLOAD_ROOT"] / f"teacher_{teacher_id}" / f"quiz_{quiz_id}"
    try:
        if media_dir.exists():
            shutil.rmtree(media_dir)
    except OSError:
        current_app.logger.exception("Quiz %s was deleted, but its media directory could not be removed", quiz_id)
        flash("Quiz records were deleted, but some question media may require manual cleanup.", "warning")
    else:
        flash(f'Quiz "{title}" and its responses were permanently deleted.', "success")
    return redirect(url_for("admin.admin_quizzes"))


@admin_bp.route("/quizzes/<int:quiz_id>/questions/<int:question_id>/media")
@admin_required
def admin_quiz_question_media(quiz_id, question_id):
    question = QuizQuestion.query.get_or_404(question_id)
    if question.quiz_id != quiz_id or not question.media_path:
        abort(404)
    upload_root = current_app.config["UPLOAD_ROOT"].resolve()
    media_path = Path(question.media_path).resolve()
    try:
        media_path.relative_to(upload_root)
    except ValueError:
        abort(404)
    if not media_path.is_file():
        abort(404)
    return send_file(media_path, as_attachment=False)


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
