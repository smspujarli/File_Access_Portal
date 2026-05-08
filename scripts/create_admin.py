from getpass import getpass
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app import create_app
from models.models import Admin, db
from utils.auth_utils import hash_password


app = create_app()
with app.app_context():
    username = input("Admin username: ").strip()
    if Admin.query.filter_by(username=username).first():
        raise SystemExit("That admin username already exists.")
    password = getpass("Admin password: ")
    confirm = getpass("Confirm password: ")
    if password != confirm:
        raise SystemExit("Passwords do not match.")
    db.session.add(Admin(username=username, password_hash=hash_password(password)))
    db.session.commit()
    print(f"Admin '{username}' created.")
