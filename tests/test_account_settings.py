import pytest

from account_settings import (
    AccountSettingsError,
    employer_profile_completion,
    seeker_profile_completion,
    validate_account_details,
    validate_new_password,
)
from notification_preferences import notification_enabled


def test_account_details_are_normalized_and_validated():
    assert validate_account_details('  Jane Doe ', ' JANE@Example.Test ') == ('Jane Doe', 'jane@example.test')
    with pytest.raises(AccountSettingsError, match='valid email'):
        validate_account_details('Jane Doe', 'not-an-email')


def test_password_validation_matches_existing_minimum_and_confirmation():
    assert validate_new_password('old-password', 'newpass', 'newpass') == ('old-password', 'newpass')
    with pytest.raises(AccountSettingsError, match='at least 6'):
        validate_new_password('old-password', 'short', 'short')
    with pytest.raises(AccountSettingsError, match='do not match'):
        validate_new_password('old-password', 'newpass', 'different')


def test_profile_completion_uses_existing_seeker_and_employer_fields():
    seeker_score, seeker_missing = seeker_profile_completion(
        {'name': 'Candidate', 'email': 'candidate@example.test'},
        {'education': 'BSc', 'skills': 'Python', 'resume_path': 'candidate.pdf', 'experience': ''},
        {'projects': [{'name': 'Portal'}]},
        resume_exists=True,
    )
    assert seeker_score == 100
    assert seeker_missing == []

    employer_score, employer_missing = employer_profile_completion(
        {'email': 'employer@example.test'},
        {'company_name': 'Example Co', 'description': 'A company', 'industry': 'Technology', 'location': 'Remote'},
    )
    assert employer_score == 100
    assert employer_missing == []


def test_notification_preferences_default_enabled_and_can_disable_category():
    class Cursor:
        def __init__(self, row):
            self.row = row
            self.sql = None
            self.params = None

        def execute(self, sql, params):
            self.sql, self.params = sql, params

        def fetchone(self):
            return self.row

    missing = Cursor(None)
    assert notification_enabled(missing, 42, 'job_alerts') is True
    assert 'job_alerts_enabled' in missing.sql
    assert missing.params == (42,)
    disabled = Cursor({'enabled': 0})
    assert notification_enabled(disabled, 42, 'application_updates') is False
    with pytest.raises(ValueError, match='Unsupported'):
        notification_enabled(disabled, 42, 'unknown')


def test_validation_redirects_reject_external_referrers():
    from flask import Flask
    from web_security import safe_referrer_or

    app = Flask(__name__)
    app.add_url_rule('/admin/users', endpoint='admin_users', view_func=lambda: '')
    with app.test_request_context(
        '/admin/users', headers={'Referer': 'https://outside.example/phishing'}
    ):
        assert safe_referrer_or('admin_users') == '/admin/users'
    with app.test_request_context(
        '/admin/users', headers={'Referer': 'http://localhost/admin/users?state=suspended'}
    ):
        assert safe_referrer_or('admin_users') == 'http://localhost/admin/users?state=suspended'
