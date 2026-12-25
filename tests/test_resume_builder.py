import json
import re
from werkzeug.datastructures import MultiDict


def _session(client, user_id=4101, role='job_seeker'):
    with client.session_transaction() as sess:
        sess.update(user_id=user_id, role=role, name=f'Candidate {user_id}')


def _install_store(monkeypatch, profile=None):
    import app as app_module

    saved = {}
    users = {
        4101: {'id': 4101, 'name': 'Candidate One', 'email': 'one@example.test'},
        4102: {'id': 4102, 'name': 'Candidate Two', 'email': 'two@example.test'},
    }

    def query(sql, args=(), one=False):
        if 'is_active FROM users' in sql:
            return {'is_active': 1}
        if 'SELECT * FROM users' in sql:
            return users.get(args[0])
        if 'SELECT * FROM jobseeker_profiles' in sql:
            return profile or {'phone': '555-0100', 'education': 'Profile degree', 'skills': 'Python, SQL', 'experience': 'Profile summary'}
        if 'SELECT resume_data, template FROM resumes' in sql:
            return saved.get(args[0])
        raise AssertionError(f'Unexpected query: {sql}')

    def execute(sql, args=()):
        assert 'INSERT INTO resumes' in sql
        saved[args[0]] = {'resume_data': args[1], 'template': args[2]}
        return 1

    monkeypatch.setattr(app_module, 'query_db', query)
    monkeypatch.setattr(app_module, 'execute_db', execute)
    return saved


def _csrf(client):
    response = client.get('/jobseeker/resume-builder')
    assert response.status_code == 200
    return re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()


def test_resume_builder_page_requires_job_seeker_and_prefills_profile(app, monkeypatch):
    _install_store(monkeypatch)
    client = app.test_client()
    assert client.get('/jobseeker/resume-builder').status_code == 302
    _session(client, role='employer')
    assert client.get('/jobseeker/resume-builder').status_code == 403
    with client.session_transaction() as sess:
        sess['role'] = 'job_seeker'
    response = client.get('/jobseeker/resume-builder')
    assert response.status_code == 200
    assert b'Profile degree' in response.data
    assert b'Python, SQL' in response.data


def test_resume_builder_saves_reloads_and_supports_multiple_entries(app, monkeypatch):
    saved = _install_store(monkeypatch)
    client = app.test_client()
    _session(client)
    token = _csrf(client)
    payload = MultiDict([
        ('csrf_token', token), ('name', 'Candidate One'), ('email', 'one@example.test'),
        ('phone', '555-0100'), ('location', 'Remote'), ('website', ''),
        ('summary', 'A truthful professional summary.'), ('skills', 'Python, SQL'), ('template', 'modern'),
        ('education_school', 'North College'), ('education_credential', 'BSc'), ('education_dates', '2020-2024'),
        ('education_school', 'South Institute'), ('education_credential', 'Certificate'), ('education_dates', '2025'),
        ('experience_title', 'Developer'), ('experience_company', 'Example Co'), ('experience_details', 'Built internal tools.'),
        ('experience_title', 'Intern'), ('experience_company', 'Another Co'), ('experience_details', 'Supported QA.'),
        ('projects_name', 'Portal'), ('projects_technologies', 'Flask, MySQL'), ('projects_details', 'Created a demo portal.'),
        ('projects_name', 'Dashboard'), ('projects_technologies', 'JavaScript'), ('projects_details', 'Built a dashboard.'),
    ])
    response = client.post('/jobseeker/resume-builder', data=payload)
    assert response.status_code == 302
    stored = json.loads(saved[4101]['resume_data'])
    assert len(stored['education']) == 2
    assert len(stored['experience']) == 2
    assert len(stored['projects']) == 2
    assert stored['skills'] == ['Python', 'SQL']
    assert saved[4101]['template'] == 'modern'
    response = client.get('/jobseeker/resume-builder')
    assert response.status_code == 200
    assert b'North College' in response.data and b'South Institute' in response.data
    assert b'Example Co' in response.data and b'Dashboard' in response.data


def test_resume_builder_is_owner_scoped_even_if_post_contains_other_user_id(app, monkeypatch):
    saved = _install_store(monkeypatch)
    saved[4102] = {'resume_data': json.dumps({'contact': {'name': 'Private Candidate Two'}, 'skills': [], 'education': [], 'experience': [], 'projects': [], 'summary': ''}), 'template': 'classic'}
    client = app.test_client()
    _session(client, user_id=4101)
    response = client.get('/jobseeker/resume-builder')
    assert response.status_code == 200
    assert b'Private Candidate Two' not in response.data
    token = re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()
    response = client.post('/jobseeker/resume-builder', data={
        'csrf_token': token, 'user_id': '4102', 'name': 'Candidate One',
        'email': 'one@example.test', 'template': 'classic',
    })
    assert response.status_code == 302
    assert saved[4102]['resume_data'].find('Private Candidate Two') >= 0
    assert json.loads(saved[4101]['resume_data'])['contact']['name'] == 'Candidate One'


def test_resume_builder_pdf_export_response(app, monkeypatch):
    saved = _install_store(monkeypatch)
    saved[4101] = {'resume_data': json.dumps({'contact': {'name': 'Candidate One'}, 'summary': 'Resume text', 'skills': [], 'education': [], 'experience': [], 'projects': []}), 'template': 'classic'}
    import resume_pdf
    monkeypatch.setattr(resume_pdf, 'generate_resume_pdf', lambda *_args: b'%PDF-1.4 test document')
    client = app.test_client()
    _session(client)
    response = client.get('/jobseeker/resume-builder/pdf')
    assert response.status_code == 200
    assert response.mimetype == 'application/pdf'
    assert response.data.startswith(b'%PDF-')
    assert 'attachment' in response.headers['Content-Disposition']


def test_resume_builder_rejects_invalid_input(app, monkeypatch):
    _install_store(monkeypatch)
    client = app.test_client()
    _session(client)
    token = _csrf(client)
    response = client.post('/jobseeker/resume-builder', data={
        'csrf_token': token, 'name': 'Candidate One', 'email': 'not-an-email', 'template': 'classic',
    })
    assert response.status_code == 400
    assert b'Enter a valid email address.' in response.data
    response = client.post('/jobseeker/resume-builder', data={
        'csrf_token': token, 'name': 'x' * 101, 'email': 'one@example.test', 'template': 'classic',
    })
    assert response.status_code == 400
    assert b'Name must be 100 characters or fewer.' in response.data
