from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app import create_app
from models.models import Admin, Folder, Teacher, db
from utils.auth_utils import hash_password


app = create_app()

with app.app_context():
    admin = Admin.query.filter_by(username="admin").first()
    if not admin:
        db.session.add(Admin(username="admin", password_hash=hash_password("admin123")))

    teacher = Teacher.query.filter_by(teacher_login_id="T001").first()
    if not teacher:
        teacher = Teacher(
            name="Demo Teacher",
            teacher_login_id="T001",
            password_hash=hash_password("teacher123"),
            storage_quota_mb=20480,
            is_active=True,
        )
        db.session.add(teacher)
        db.session.flush()

    if not Folder.query.filter_by(teacher_id=teacher.id, folder_name="Demo Folder").first():
        db.session.add(Folder(teacher_id=teacher.id, folder_name="Demo Folder"))

    db.session.commit()

print("Demo data ready.")
print("Admin login: admin / admin123")
print("Teacher login: T001 / teacher123")
