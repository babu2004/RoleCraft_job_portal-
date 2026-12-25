"""Explicitly initialize or verify a SQLite database without deleting data."""

import argparse
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from config import Config
from database import init_db


EXPECTED_TABLES = {
    'users', 'jobseeker_profiles', 'resumes', 'interview_preparations', 'companies', 'jobs',
    'applications', 'jobseeker_application_tracker', 'application_status_history', 'external_jobs',
    'saved_job_searches', 'job_alert_notifications', 'external_job_sync', 'employer_applicant_reviews',
    'interview_schedules', 'interview_schedule_history', 'interview_notifications',
    'admin_job_moderation', 'admin_audit_logs', 'user_notification_preferences',
    'application_notifications',
}
EXPECTED_INDEXES = {
    'idx_user_email', 'idx_user_role', 'idx_interview_prep_updated', 'idx_job_title',
    'idx_job_location', 'idx_job_active', 'idx_app_status', 'idx_tracker_owner_status',
    'idx_tracker_owner_date', 'idx_status_history_owner_time', 'idx_status_history_application',
    'idx_status_history_tracker', 'idx_external_active_posted', 'idx_external_location',
    'idx_saved_search_due', 'idx_saved_search_owner', 'idx_alert_user_unread',
    'idx_employer_review_owner_bucket', 'idx_interview_employer_upcoming',
    'idx_interview_application_date', 'idx_interview_history_time',
    'idx_interview_notification_user_unread', 'idx_admin_moderation_state',
    'idx_admin_audit_time', 'idx_admin_audit_target', 'idx_admin_audit_action',
    'idx_application_notification_user_unread',
}
EXPECTED_FOREIGN_KEYS = {
    'jobseeker_profiles': 1, 'resumes': 1, 'interview_preparations': 1, 'companies': 1,
    'jobs': 1, 'applications': 2, 'jobseeker_application_tracker': 2,
    'application_status_history': 3, 'saved_job_searches': 1, 'job_alert_notifications': 4,
    'employer_applicant_reviews': 2, 'interview_schedules': 2, 'interview_schedule_history': 2,
    'interview_notifications': 3, 'admin_job_moderation': 2, 'admin_audit_logs': 1,
    'user_notification_preferences': 1, 'application_notifications': 2,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group()
    target.add_argument('--database', help='Explicit SQLite file path to initialize')
    target.add_argument('--test', action='store_true', help='Use only TEST_DATABASE_PATH from TestConfig')
    args = parser.parse_args()
    if args.test:
        from config import TestConfig
        path = TestConfig.validate()
    else:
        path = args.database or Config.DATABASE_PATH
    init_db(path)

    connection = sqlite3.connect(path)
    try:
        connection.execute('PRAGMA foreign_keys = ON')
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
            )
        }
        missing = sorted(EXPECTED_TABLES - tables)
        if missing:
            raise RuntimeError('SQLite schema is incomplete; missing tables: ' + ', '.join(missing))
        indexes = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index';"
            )
        }
        missing_indexes = sorted(EXPECTED_INDEXES - indexes)
        if missing_indexes:
            raise RuntimeError('SQLite schema is missing indexes: ' + ', '.join(missing_indexes))
        missing_foreign_keys = []
        for table, expected_count in EXPECTED_FOREIGN_KEYS.items():
            actual_count = len(connection.execute(f'PRAGMA foreign_key_list({table});').fetchall())
            if actual_count < expected_count:
                missing_foreign_keys.append(f'{table} ({actual_count}/{expected_count})')
        if missing_foreign_keys:
            raise RuntimeError('SQLite schema is missing foreign keys: ' + ', '.join(missing_foreign_keys))
        integrity = connection.execute('PRAGMA integrity_check;').fetchone()[0]
        if integrity != 'ok':
            raise RuntimeError('SQLite integrity check failed: ' + str(integrity))
    finally:
        connection.close()
    print(f'Initialized and verified {len(EXPECTED_TABLES)} SQLite tables at {path}')


if __name__ == '__main__':
    main()
