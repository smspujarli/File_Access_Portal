import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def sqlalchemy_database_url():
    url = os.getenv(
        "DATABASE_URL",
        "postgresql://postgres:postgres@localhost:5432/school_file_portal",
    )
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-change-this-secret")
    SQLALCHEMY_DATABASE_URI = sqlalchemy_database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_ROOT = Path(os.getenv("UPLOAD_ROOT", BASE_DIR / "storage")).resolve()
    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "500"))
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024
    DEFAULT_TEACHER_QUOTA_MB = int(os.getenv("DEFAULT_TEACHER_QUOTA_MB", "20480"))
    SCHOOL_NAME = os.getenv("SCHOOL_NAME", "Local School")
    PORTAL_NAME = os.getenv("PORTAL_NAME", "School File Portal")
    PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    # Accept broad school resources by default. Block executable/script formats
    # because uploaded files are served back to many student devices.
    BLOCKED_EXTENSIONS = {
        "app",
        "bat",
        "bin",
        "cmd",
        "com",
        "cpl",
        "dll",
        "dmg",
        "exe",
        "gadget",
        "hta",
        "jar",
        "js",
        "jse",
        "msi",
        "msp",
        "pif",
        "ps1",
        "scr",
        "sh",
        "vbe",
        "vbs",
        "wsf",
    }
