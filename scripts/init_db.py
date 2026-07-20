from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app import create_app
from models.models import Setting, db
from sqlalchemy import text


DEFAULT_SETTINGS = {
    "school_name": "Local School",
    "portal_name": "School File Portal",
    "max_upload_size_mb": "500",
    "allowed_file_types": "all common school files; executable/script formats blocked",
    "default_teacher_storage_quota_mb": "20480",
    "allow_downloads": "no",
    "default_share_link_expiry_days": "0",
    "maintenance_mode": "off",
}


app = create_app()


def add_column_if_missing(table_name, ddl):
    db.session.execute(text(f"ALTER TABLE {table_name} ADD COLUMN IF NOT EXISTS {ddl}"))


with app.app_context():
    db.create_all()
    add_column_if_missing("quizzes", "time_limit_minutes INTEGER")
    add_column_if_missing("quizzes", "randomize_questions BOOLEAN NOT NULL DEFAULT FALSE")
    add_column_if_missing("quiz_questions", "is_required BOOLEAN NOT NULL DEFAULT FALSE")
    add_column_if_missing("quiz_questions", "is_deleted BOOLEAN NOT NULL DEFAULT FALSE")
    add_column_if_missing("quiz_questions", "media_original_filename VARCHAR(255)")
    add_column_if_missing("quiz_questions", "media_stored_filename VARCHAR(255)")
    add_column_if_missing("quiz_questions", "media_type VARCHAR(40)")
    add_column_if_missing("quiz_questions", "media_path VARCHAR(500)")
    add_column_if_missing("quiz_questions", "video_url VARCHAR(800)")
    add_column_if_missing("quiz_submissions", "started_at TIMESTAMP WITH TIME ZONE")
    add_column_if_missing("quiz_submissions", "question_order TEXT")
    add_column_if_missing("quiz_submissions", "time_limit_minutes_snapshot INTEGER")
    for key, value in DEFAULT_SETTINGS.items():
        if not Setting.query.filter_by(setting_key=key).first():
            db.session.add(Setting(setting_key=key, setting_value=value))
    db.session.commit()
    print("Database tables created and default settings inserted.")
