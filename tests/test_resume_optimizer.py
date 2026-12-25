import json
import re


def _resume(name, summary, skills, project, experience):
    return {
        'contact': {'name': name, 'email': f'{name.lower().replace(" ", ".")}@example.test'},
        'summary': summary,
        'skills': skills,
        'projects': [{'name': 'Portal', 'technologies': 'Python, Flask', 'details': project}],
        'experience': [{'title': 'Developer', 'company': 'Example Co', 'details': experience}],
        'education': [],
    }


def _setup(app, monkeypatch, records=None):
    import app as app_module

    records = records if records is not None else {
        5101: {'resume_data': json.dumps(_resume('Candidate One', 'Python developer building Flask services.', ['Python', 'Flask', 'SQL'], 'Built a Flask project using Python and SQL.', 'Developed Python services with Flask.')), 'template': 'classic'},
        5102: {'resume_data': json.dumps(_resume('Candidate Two', 'Java analyst.', ['Java'], 'Built a Java project.', 'Worked with Java.')), 'template': 'modern'},
    }
    updates = []

    def query(sql, args=(), one=False):
        if 'is_active FROM users' in sql:
            return {'is_active': 1}
        if 'SELECT resume_data, template FROM resumes' in sql:
            return records.get(args[0])
        raise AssertionError(f'Unexpected query: {sql}')

    def execute(sql, args=()):
        assert 'UPDATE resumes SET resume_data' in sql
        updates.append((sql, args))
        records[args[1]] = {'resume_data': args[0], 'template': records[args[1]]['template']}
        return 1

    monkeypatch.setattr(app_module, 'query_db', query)
    monkeypatch.setattr(app_module, 'execute_db', execute)
    return records, updates


def _login(client, user_id=5101, role='job_seeker'):
    with client.session_transaction() as sess:
        sess.update(user_id=user_id, role=role, name='Optimizer Candidate')


def _csrf(client):
    response = client.get('/jobseeker/resume-optimizer')
    assert response.status_code == 200
    return re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()


def test_optimizer_reuses_ats_score_and_keeps_drafts_grounded_in_saved_text():
    from resume_optimizer import optimize_resume

    resume = _resume('Candidate One', 'Python developer building Flask services.', ['Python', 'Flask', 'SQL'], 'Built a Flask project using Python and SQL.', 'Developed Python services with Flask.')
    result = optimize_resume(resume, 'Python Flask SQL Docker cloud engineer')
    assert 0 <= result['analysis']['score'] <= 100
    assert 'python' in result['analysis']['matched_keywords']
    assert 'docker' in result['analysis']['missing_keywords']
    drafts = result['suggestions']
    for item in drafts:
        if item['section'] in {'summary', 'projects', 'experience'} and item['available']:
            assert not item['suggested'] or item['suggested'] in item['original']
    assert any(item['section'] == 'skills' for item in drafts)
    assert any(item['section'] == 'Projects' for item in result['recommendations'])


def test_optimizer_analyze_does_not_change_saved_resume_and_shows_recommendations(app, monkeypatch):
    records, updates = _setup(app, monkeypatch)
    original = records[5101]['resume_data']
    client = app.test_client()
    _login(client)
    token = _csrf(client)
    response = client.post('/jobseeker/resume-optimizer', data={
        'csrf_token': token, 'action': 'analyze',
        'job_description': 'Python Flask SQL Docker project experience',
    })
    assert response.status_code == 200
    assert b'Compatibility analysis' in response.data
    assert b'Matched keywords' in response.data
    assert b'Missing keywords' in response.data
    assert b'Section-specific recommendations' in response.data
    assert b'Editable draft' in response.data
    assert updates == []
    assert records[5101]['resume_data'] == original


def test_optimizer_applies_only_selected_edited_suggestion_to_current_user(app, monkeypatch):
    records, updates = _setup(app, monkeypatch)
    client = app.test_client()
    _login(client)
    token = _csrf(client)
    response = client.post('/jobseeker/resume-optimizer', data={
        'csrf_token': token, 'action': 'apply',
        'job_description': 'Python Flask SQL Docker project experience',
        'selected_suggestions': ['summary'],
        'suggestion_summary': 'Python developer building Flask services. Revised by the candidate.',
        'suggestion_skills': 'SHOULD NOT APPLY',
        'user_id': '5102',
    })
    assert response.status_code == 200
    assert len(updates) == 1
    updated = json.loads(records[5101]['resume_data'])
    other = json.loads(records[5102]['resume_data'])
    assert updated['summary'].endswith('Revised by the candidate.')
    assert updated['skills'] == ['Python', 'Flask', 'SQL']
    assert other['summary'] == 'Java analyst.'
    assert b'Selected suggestions were applied' in response.data


def test_optimizer_requires_login_and_job_seeker_role(app, monkeypatch):
    _setup(app, monkeypatch)
    client = app.test_client()
    assert client.get('/jobseeker/resume-optimizer').status_code == 302
    _login(client, role='employer')
    assert client.get('/jobseeker/resume-optimizer').status_code == 403


def test_optimizer_rejects_empty_job_description_without_saving(app, monkeypatch):
    _records, updates = _setup(app, monkeypatch)
    client = app.test_client()
    _login(client)
    token = _csrf(client)
    response = client.post('/jobseeker/resume-optimizer', data={
        'csrf_token': token, 'action': 'analyze', 'job_description': '',
    })
    assert response.status_code == 400
    assert b'Paste a target job description' in response.data
    assert updates == []
