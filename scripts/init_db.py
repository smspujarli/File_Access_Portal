from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app import create_app
from models.models import Setting, db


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
with app.app_context():
    db.create_all()
    for key, value in DEFAULT_SETTINGS.items():
        if not Setting.query.filter_by(setting_key=key).first():
            db.session.add(Setting(setting_key=key, setting_value=value))
    db.session.commit()
    print("Database tables created and default settings inserted.")
