import io
import os


def test_csrf_rejects_form_and_ajax_mutations(client):
    form_response = client.post('/register', data={
        'name': 'No Token', 'email': 'no-token@example.test', 'role': 'job_seeker',
        'password': 'password123', 'confirm_password': 'password123',
    })
    ajax_response = client.post(
        '/login', data={'email': 'none@example.test', 'password': 'wrong'},
        headers={'X-Requested-With': 'XMLHttpRequest'},
    )
    assert form_response.status_code == 400
    assert ajax_response.status_code == 400


def test_login_rate_limit_is_temporary_and_returns_429(client, token_for):
    token = token_for(client, '/login')
    responses = [client.post('/login', data={
        'email': 'missing@example.test', 'password': 'wrong', 'csrf_token': token,
    }) for _ in range(6)]
    assert all(response.status_code == 200 for response in responses[:5])
    assert responses[5].status_code == 429


def test_inactive_session_is_cleared(client, test_db, make_user):
    user_id = make_user(test_db, 'Inactive Seeker', 'phase1-test-inactive@example.test', 'job_seeker', active=0)
    with client.session_transaction() as session:
        session.update(user_id=user_id, role='job_seeker', name='Inactive Seeker')

    response = client.get('/jobseeker/dashboard')
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/login')
    with client.session_transaction() as session:
        assert 'user_id' not in session


def test_registration_rolls_back_when_profile_insert_fails(client, token_for, monkeypatch):
    import app as app_module

    class FailingCursor:
        lastrowid = 42

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, sql, _params):
            if 'jobseeker_profiles' in sql:
                raise RuntimeError('simulated profile insert failure')

    class FakeConnection:
        def __init__(self):
            self.committed = False
            self.rolled_back = False

        def cursor(self):
            return FailingCursor()

        def commit(self):
            self.committed = True

        def rollback(self):
            self.rolled_back = True

    fake_connection = FakeConnection()
    monkeypatch.setattr(app_module, 'query_db', lambda *_args, **_kwargs: None)
    monkeypatch.setattr(app_module, 'get_db', lambda: fake_connection)
    token = token_for(client, '/register')
    response = client.post('/register', data={
        'name': 'Rollback Candidate', 'email': 'rollback@example.test', 'role': 'job_seeker',
        'password': 'password123', 'confirm_password': 'password123', 'csrf_token': token,
    })
    assert response.status_code == 500
    assert fake_connection.rolled_back
    assert not fake_connection.committed


def test_resume_upload_rejects_renamed_non_pdf_and_accepts_pdf(client, test_db, make_user, token_for):
    user_id = make_user(test_db, 'Resume Seeker', 'phase1-test-resume@example.test', 'job_seeker')
    with client.session_transaction() as session:
        session.update(user_id=user_id, role='job_seeker', name='Resume Seeker')

    profile_token = token_for(client, '/jobseeker/profile')
    bad = client.post('/jobseeker/profile', data={
        'name': 'Resume Seeker', 'resume': (io.BytesIO(b'not a PDF'), 'resume.pdf'),
        'csrf_token': profile_token,
    }, content_type='multipart/form-data')
    assert bad.status_code == 302
    assert not os.listdir(client.application.config['UPLOAD_FOLDER'])

    profile_token = token_for(client, '/jobseeker/profile')
    good = client.post('/jobseeker/profile', data={
        'name': 'Resume Seeker', 'resume': (io.BytesIO(b'%PDF-1.4\nresume body\n%%EOF'), 'resume.pdf'),
        'csrf_token': profile_token,
    }, content_type='multipart/form-data')
    assert good.status_code == 302
    assert len(os.listdir(client.application.config['UPLOAD_FOLDER'])) == 1
