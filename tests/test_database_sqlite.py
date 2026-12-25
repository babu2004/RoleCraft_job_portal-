from datetime import datetime, time


REQUIRED_TABLES = {
    'users', 'jobseeker_profiles', 'resumes', 'interview_preparations', 'companies', 'jobs',
    'applications', 'jobseeker_application_tracker', 'application_status_history', 'external_jobs',
    'saved_job_searches', 'job_alert_notifications', 'external_job_sync', 'employer_applicant_reviews',
    'interview_schedules', 'interview_schedule_history', 'interview_notifications',
    'admin_job_moderation', 'admin_audit_logs', 'user_notification_preferences',
    'application_notifications',
}


def test_flask_connection_is_isolated_sqlite_with_foreign_keys(app, test_db):
    from database import get_db

    with app.app_context():
        connection = get_db()
        database_path = connection.execute('PRAGMA database_list;').fetchone()['file']
        assert database_path == app.config['DATABASE_PATH']
        assert database_path != ''
        assert connection.execute('PRAGMA foreign_keys;').fetchone()['foreign_keys'] == 1
        assert connection.execute('SELECT 7 AS value;').fetchone().get('value') == 7
        connection.execute('CREATE TEMP TABLE date_type_check (moment DATETIME, clock TIME);')
        moment = datetime(2026, 12, 24, 9, 30, 15)
        clock = time(9, 30, 15)
        connection.execute('INSERT INTO date_type_check VALUES (?, ?);', (moment, clock))
        converted = connection.execute('SELECT moment, clock FROM date_type_check;').fetchone()
        assert converted['moment'] == moment
        assert converted['clock'] == clock

    tables = {
        row['name'] for row in test_db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%';"
        ).fetchall()
    }
    assert REQUIRED_TABLES <= tables
