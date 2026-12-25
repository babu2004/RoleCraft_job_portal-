"""Run due saved-search alerts once (manual use or Windows Task Scheduler)."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app import app  # noqa: E402
from job_alerts import process_due_job_alerts  # noqa: E402


if __name__ == '__main__':
    with app.app_context():
        print(process_due_job_alerts())
