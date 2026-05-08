from datetime import datetime
from pathlib import Path


def backup_placeholder(kind):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return Path("backups") / f"{kind}_backup_{timestamp}.txt"
