from datetime import datetime, timezone

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.dialects.postgresql import JSONB

db = SQLAlchemy()


def now_utc():
    return datetime.now(timezone.utc)


class Admin(db.Model):
    __tablename__ = "admins"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)
    last_login = db.Column(db.DateTime(timezone=True))


class Teacher(db.Model):
    __tablename__ = "teachers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    teacher_login_id = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    email = db.Column(db.String(150))
    phone = db.Column(db.String(40))
    storage_quota_mb = db.Column(db.Integer, nullable=False, default=20480)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    force_password_change = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)
    last_login = db.Column(db.DateTime(timezone=True))

    folders = db.relationship("Folder", back_populates="teacher", cascade="all, delete-orphan")
    files = db.relationship("File", back_populates="teacher")
    quizzes = db.relationship("Quiz", back_populates="teacher", cascade="all, delete-orphan")


class Folder(db.Model):
    __tablename__ = "folders"

    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.id"), nullable=False, index=True)
    parent_folder_id = db.Column(db.Integer, db.ForeignKey("folders.id"), nullable=True, index=True)
    folder_name = db.Column(db.String(180), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=now_utc, onupdate=now_utc, nullable=False)

    teacher = db.relationship("Teacher", back_populates="folders")
    parent = db.relationship("Folder", remote_side=[id], backref="children")
    files = db.relationship("File", back_populates="folder")


class File(db.Model):
    __tablename__ = "files"

    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.id"), nullable=False, index=True)
    folder_id = db.Column(db.Integer, db.ForeignKey("folders.id"), nullable=False, index=True)
    original_filename = db.Column(db.String(255), nullable=False)
    stored_filename = db.Column(db.String(255), nullable=False)
    file_title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text)
    file_type = db.Column(db.String(20), nullable=False, index=True)
    file_size = db.Column(db.BigInteger, nullable=False)
    class_name = db.Column(db.String(80))
    subject = db.Column(db.String(120))
    chapter = db.Column(db.String(120))
    storage_path = db.Column(db.String(500), nullable=False)
    uploaded_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=now_utc, onupdate=now_utc, nullable=False)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False, index=True)

    teacher = db.relationship("Teacher", back_populates="files")
    folder = db.relationship("Folder", back_populates="files")


class ShareLink(db.Model):
    __tablename__ = "share_links"

    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.id"), nullable=False, index=True)
    file_id = db.Column(db.Integer, db.ForeignKey("files.id"), nullable=True, index=True)
    folder_id = db.Column(db.Integer, db.ForeignKey("folders.id"), nullable=True, index=True)
    share_token = db.Column(db.String(80), unique=True, nullable=False, index=True)
    share_type = db.Column(db.String(20), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    allow_download = db.Column(db.Boolean, nullable=False, default=False)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)

    teacher = db.relationship("Teacher")
    file = db.relationship("File")
    folder = db.relationship("Folder")


class ActivityLog(db.Model):
    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_type = db.Column(db.String(20), nullable=False)
    user_id = db.Column(db.Integer)
    action = db.Column(db.String(80), nullable=False, index=True)
    details = db.Column(db.Text)
    ip_address = db.Column(db.String(80))
    created_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False, index=True)


class Setting(db.Model):
    __tablename__ = "settings"

    id = db.Column(db.Integer, primary_key=True)
    setting_key = db.Column(db.String(120), unique=True, nullable=False)
    setting_value = db.Column(db.Text)


class Quiz(db.Model):
    __tablename__ = "quizzes"

    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.id"), nullable=False, index=True)
    title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text)
    class_name = db.Column(db.String(80))
    subject = db.Column(db.String(120))
    share_token = db.Column(db.String(80), unique=True, nullable=False, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    time_limit_minutes = db.Column(db.Integer)
    randomize_questions = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=now_utc, onupdate=now_utc, nullable=False)

    teacher = db.relationship("Teacher", back_populates="quizzes")
    questions = db.relationship("QuizQuestion", back_populates="quiz", cascade="all, delete-orphan", order_by="QuizQuestion.position")
    submissions = db.relationship("QuizSubmission", back_populates="quiz", cascade="all, delete-orphan")


class QuizQuestion(db.Model):
    __tablename__ = "quiz_questions"

    id = db.Column(db.Integer, primary_key=True)
    quiz_id = db.Column(db.Integer, db.ForeignKey("quizzes.id"), nullable=False, index=True)
    question_text = db.Column(db.Text, nullable=False)
    question_type = db.Column(db.String(30), nullable=False, index=True)
    position = db.Column(db.Integer, nullable=False, default=1)
    is_required = db.Column(db.Boolean, nullable=False, default=False)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False, index=True)
    media_original_filename = db.Column(db.String(255))
    media_stored_filename = db.Column(db.String(255))
    media_type = db.Column(db.String(40))
    media_path = db.Column(db.String(500))
    video_url = db.Column(db.String(800))
    created_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)

    quiz = db.relationship("Quiz", back_populates="questions")
    options = db.relationship("QuizOption", back_populates="question", cascade="all, delete-orphan", order_by="QuizOption.position")
    answers = db.relationship("QuizAnswer", back_populates="question")


class QuizOption(db.Model):
    __tablename__ = "quiz_options"

    id = db.Column(db.Integer, primary_key=True)
    question_id = db.Column(db.Integer, db.ForeignKey("quiz_questions.id"), nullable=False, index=True)
    option_text = db.Column(db.Text, nullable=False)
    is_correct = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=1)

    question = db.relationship("QuizQuestion", back_populates="options")


class QuizSubmission(db.Model):
    __tablename__ = "quiz_submissions"

    id = db.Column(db.Integer, primary_key=True)
    quiz_id = db.Column(db.Integer, db.ForeignKey("quizzes.id"), nullable=False, index=True)
    student_name = db.Column(db.String(150), nullable=False, index=True)
    class_name = db.Column(db.String(80), nullable=False)
    subject = db.Column(db.String(120), nullable=False)
    started_at = db.Column(db.DateTime(timezone=True))
    submitted_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False, index=True)
    question_order = db.Column(db.Text)
    time_limit_minutes_snapshot = db.Column(db.Integer)
    grade_max_marks = db.Column(db.Float)
    graded_at = db.Column(db.DateTime(timezone=True))

    quiz = db.relationship("Quiz", back_populates="submissions")
    answers = db.relationship("QuizAnswer", back_populates="submission", cascade="all, delete-orphan")
    grades = db.relationship("QuizGrade", back_populates="submission", cascade="all, delete-orphan")
    annotation = db.relationship(
        "QuizResponseAnnotation",
        back_populates="submission",
        cascade="all, delete-orphan",
        uselist=False,
    )


class QuizAnswer(db.Model):
    __tablename__ = "quiz_answers"

    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("quiz_submissions.id"), nullable=False, index=True)
    question_id = db.Column(db.Integer, db.ForeignKey("quiz_questions.id"), nullable=False, index=True)
    answer_text = db.Column(db.Text)
    selected_option_ids = db.Column(db.Text)

    submission = db.relationship("QuizSubmission", back_populates="answers")
    question = db.relationship("QuizQuestion", back_populates="answers")


class QuizGrade(db.Model):
    __tablename__ = "quiz_grades"

    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("quiz_submissions.id"), nullable=False, index=True)
    question_id = db.Column(db.Integer, db.ForeignKey("quiz_questions.id"), nullable=False, index=True)
    marks = db.Column(db.Float, nullable=False, default=0)
    graded_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)

    submission = db.relationship("QuizSubmission", back_populates="grades")
    question = db.relationship("QuizQuestion")


class QuizResponseAnnotation(db.Model):
    __tablename__ = "quiz_response_annotations"

    id = db.Column(db.Integer, primary_key=True)
    submission_id = db.Column(db.Integer, db.ForeignKey("quiz_submissions.id"), nullable=False, unique=True, index=True)
    annotation_data = db.Column(db.JSON().with_variant(JSONB, "postgresql"), nullable=False, default=dict)
    base_pdf_path = db.Column(db.String(500), nullable=False)
    annotated_pdf_path = db.Column(db.String(500))
    revision = db.Column(db.Integer, nullable=False, default=0)
    is_final = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), default=now_utc, nullable=False)
    updated_at = db.Column(db.DateTime(timezone=True), default=now_utc, onupdate=now_utc, nullable=False)

    submission = db.relationship("QuizSubmission", back_populates="annotation")
