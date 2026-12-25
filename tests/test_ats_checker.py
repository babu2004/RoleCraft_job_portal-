import io

import pytest


def _login(client, user_id=9001, role='job_seeker'):
    with client.session_transaction() as sess:
        sess.update(user_id=user_id, role=role, name='ATS Test')


def _pdf_upload(body=b'%PDF-1.4\nfixture\n%%EOF'):
    return (io.BytesIO(body), 'resume.pdf')


def test_ats_scoring_reports_matches_missing_and_skills():
    from ats_checker import calculate_ats_score

    result = calculate_ats_score(
        'Experience: Python developer using Flask, SQL, Git and Docker to build REST API services.',
        'Python Flask SQL Docker Kubernetes AWS data analysis communication project management',
    )
    assert 0 <= result['score'] <= 100
    assert {'python', 'flask', 'sql'} <= set(result['matched_keywords'])
    assert 'kubernetes' in result['missing_keywords']
    assert {'python', 'flask', 'sql', 'docker'} <= set(result['skills_detected'])
    assert result['skills_match'] is not None


def test_ats_route_success_shows_score_and_does_not_save_upload(app, monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, 'query_db', lambda *_a, **_k: {'is_active': 1})
    monkeypatch.setattr(app_module, 'extract_resume_text', lambda _stream: 'Experience Python Flask SQL Docker Kubernetes.')
    client = app.test_client()
    _login(client)
    token_response = client.get('/jobseeker/ats-checker')
    assert token_response.status_code == 200
    import re
    token = re.search(rb'name="csrf_token" value="([^"]+)"', token_response.data).group(1).decode()
    response = client.post('/jobseeker/ats-checker', data={
        'csrf_token': token,
        'resume': _pdf_upload(),
        'job_description': 'Python Flask SQL Docker Kubernetes AWS cloud engineer experience',
    }, content_type='multipart/form-data')
    assert response.status_code == 200
    assert b'Compatibility estimate' in response.data
    assert b'Matched keywords' in response.data
    assert b'Missing keywords' in response.data
    assert b'kubernetes' in response.data
    assert list((app.config['UPLOAD_FOLDER'] and __import__('pathlib').Path(app.config['UPLOAD_FOLDER'])).iterdir()) == []


def test_ats_route_rejects_empty_description(app, monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, 'query_db', lambda *_a, **_k: {'is_active': 1})
    client = app.test_client()
    _login(client)
    import re
    token = re.search(rb'name="csrf_token" value="([^"]+)"', client.get('/jobseeker/ats-checker').data).group(1).decode()
    response = client.post('/jobseeker/ats-checker', data={'csrf_token': token, 'resume': _pdf_upload(), 'job_description': ''})
    assert response.status_code == 400
    assert b'Please enter a job description.' in response.data


@pytest.mark.parametrize('upload,expected', [
    ((io.BytesIO(b'not a pdf'), 'resume.pdf'), b'Only a valid PDF'),
    (_pdf_upload(), b'No selectable text'),
])
def test_ats_route_handles_invalid_or_unreadable_pdf(app, monkeypatch, upload, expected):
    import app as app_module
    from ats_checker import ResumeTextError

    monkeypatch.setattr(app_module, 'query_db', lambda *_a, **_k: {'is_active': 1})
    monkeypatch.setattr(app_module, 'extract_resume_text', lambda _stream: (_ for _ in ()).throw(ResumeTextError('No selectable text was found in the PDF.')))
    client = app.test_client()
    _login(client)
    import re
    token = re.search(rb'name="csrf_token" value="([^"]+)"', client.get('/jobseeker/ats-checker').data).group(1).decode()
    response = client.post('/jobseeker/ats-checker', data={'csrf_token': token, 'resume': upload, 'job_description': 'Python developer skills'}, content_type='multipart/form-data')
    assert response.status_code == 400
    assert expected in response.data


def test_ats_route_requires_authenticated_job_seeker(app):
    client = app.test_client()
    assert client.get('/jobseeker/ats-checker').status_code == 302


def test_ats_route_denies_other_authenticated_roles(app, monkeypatch):
    import app as app_module

    monkeypatch.setattr(app_module, 'query_db', lambda *_a, **_k: {'is_active': 1})
    client = app.test_client()
    _login(client, role='employer')
    assert client.get('/jobseeker/ats-checker').status_code == 403
