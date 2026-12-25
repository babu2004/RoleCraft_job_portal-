from datetime import datetime


def jobicy_item(job_id='j-1', title='Python Engineer', url='https://jobicy.com/jobs/python-engineer'):
    return {
        'id': job_id, 'jobTitle': title, 'companyName': 'Remote Co',
        'jobDescription': 'Build Python services', 'jobExcerpt': 'Python role',
        'jobIndustry': ['engineering'], 'jobType': ['full-time'],
        'jobGeo': 'Worldwide', 'url': url, 'pubDate': '2026-01-01T00:00:00Z',
        'expiryDate': '2027-01-01T00:00:00Z', 'salaryMin': 80000,
        'salaryMax': 100000, 'salaryCurrency': 'USD', 'salaryPeriod': 'year',
    }


def test_provider_parsers_map_fields_and_drop_duplicates(test_database_settings):
    from external_jobs import parse_jobicy, parse_remote_ok

    parsed = parse_jobicy({'jobs': [jobicy_item(), jobicy_item()]})
    assert len(parsed) == 1
    assert parsed[0]['source'] == 'Jobicy'
    assert parsed[0]['employment_type'] == 'Full Time'
    assert parsed[0]['location'] == 'Worldwide'
    assert parsed[0]['original_url'].startswith('https://jobicy.com/')

    remote = parse_remote_ok([
        {'last_updated': 123, 'legal': 'attribution metadata'},
        {'id': 'r-1', 'position': 'Backend Engineer', 'company': 'Remote Co',
         'tags': ['python', 'full-time'], 'location': 'US only',
         'url': 'https://remoteok.com/remote-jobs/backend-r-1',
         'date': '2026-02-01T00:00:00Z'},
    ])
    assert len(remote) == 1
    assert remote[0]['source'] == 'Remote OK'
    assert remote[0]['location'] == 'US only'
    assert remote[0]['employment_type'] == 'Full Time'


def test_provider_parsers_reject_bad_envelopes_and_unsafe_urls(test_database_settings):
    import pytest
    from external_jobs import parse_jobicy, parse_remote_ok

    with pytest.raises(ValueError):
        parse_jobicy({'results': []})
    with pytest.raises(ValueError):
        parse_remote_ok({'jobs': []})
    assert parse_jobicy({'jobs': [jobicy_item(url='https://evil.example/job')]}) == []
    assert parse_jobicy({'jobs': [jobicy_item(url='https://user:pass@jobicy.com/job')]}) == []
    assert parse_jobicy({'jobs': [jobicy_item(url='https://jobicy.com:8443/job')]}) == []


def test_merge_keeps_local_duplicates_and_suppresses_external_duplicates(test_database_settings):
    from external_jobs import merge_job_lists

    local = {'job_title': 'Same Role', 'company_name': 'Same Co', 'posted_date': None, 'is_external': 0}
    duplicate = {'job_title': ' same role ', 'company_name': 'SAME CO', 'posted_date': None, 'is_external': 1}
    distinct = {'job_title': 'Other Role', 'company_name': 'Remote Co', 'posted_date': None, 'is_external': 1}
    merged = merge_job_lists([local], [duplicate, distinct])
    assert merged == [local, distinct]


def test_refresh_is_hourly_and_provider_failure_does_not_clear_cache(test_database_settings, monkeypatch):
    import external_jobs

    class Cursor:
        def __init__(self):
            self.rowcount = 1
            self.calls = []

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, sql, params=None):
            self.calls.append((sql, params))
            self.rowcount = 1

    class Connection:
        def __init__(self):
            self.cursor_value = Cursor()

        def cursor(self):
            return self.cursor_value

        def commit(self):
            pass

        def rollback(self):
            pass

    connection = Connection()
    monkeypatch.setattr(external_jobs, 'get_db', lambda: connection)
    monkeypatch.setattr(external_jobs, 'fetch_jobicy', lambda: (_ for _ in ()).throw(TimeoutError('timeout')))
    remote_jobs = external_jobs.parse_remote_ok([{
        'id': 'remote-1', 'position': 'Cached Remote Role', 'company': 'Cache Co',
        'tags': ['python'], 'url': 'https://remoteok.com/remote-jobs/remote-1',
    }])
    monkeypatch.setattr(external_jobs, 'fetch_remote_ok', lambda: remote_jobs)

    assert external_jobs.sync_external_jobs_if_due() is True
    sql = [statement for statement, _ in connection.cursor_value.calls]
    assert any('INSERT OR IGNORE INTO external_job_sync' in statement for statement in sql)
    assert not any('UPDATE external_jobs' in statement and 'Jobicy' in str(params)
                   for statement, params in connection.cursor_value.calls)
    upserts = [(statement, params) for statement, params in connection.cursor_value.calls
               if 'INSERT INTO external_jobs' in statement]
    assert len(upserts) == 1
    assert upserts[0][1][0:2] == ('Remote OK', 'remote-1')
    assert any('last_success = CURRENT_TIMESTAMP' in statement for statement in sql)


def test_refresh_skips_when_hourly_slot_is_not_available(test_database_settings, monkeypatch):
    import external_jobs

    class Cursor:
        rowcount = 0
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, *_args): pass

    class Connection:
        def cursor(self): return Cursor()
        def commit(self): pass

    monkeypatch.setattr(external_jobs, 'get_db', lambda: Connection())
    monkeypatch.setattr(external_jobs, 'fetch_jobicy', lambda: (_ for _ in ()).throw(AssertionError('must not fetch')))
    monkeypatch.setattr(external_jobs, 'fetch_remote_ok', lambda: (_ for _ in ()).throw(AssertionError('must not fetch')))
    assert external_jobs.sync_external_jobs_if_due() is False


def test_expired_provider_listing_is_saved_inactive(test_database_settings, monkeypatch):
    import external_jobs

    class Cursor:
        rowcount = 1
        calls = []
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def execute(self, sql, params=None): self.calls.append((sql, params))

    class Connection:
        def __init__(self): self.c = Cursor(); self.c.calls = []
        def cursor(self): return self.c
        def commit(self): pass
        def rollback(self): pass

    connection = Connection()
    expired = external_jobs.parse_jobicy({'jobs': [jobicy_item()]})[0]
    expired['expires_at'] = datetime(2000, 1, 1)
    monkeypatch.setattr(external_jobs, 'get_db', lambda: connection)
    monkeypatch.setattr(external_jobs, 'fetch_jobicy', lambda: [expired])
    monkeypatch.setattr(external_jobs, 'fetch_remote_ok', lambda: [])

    assert external_jobs.sync_external_jobs_if_due() is True
    insert = next(params for sql, params in connection.c.calls if 'INSERT INTO external_jobs' in sql)
    assert insert[14] == 0


def test_jobs_route_merges_cached_sources_and_keeps_local_apply_flow(app, monkeypatch):
    import app as app_module

    local_job = {
        'id': 7, 'job_title': 'Local Engineer', 'job_description': 'Local listing',
        'required_skills': 'Python', 'location': 'Remote', 'salary': '', 'qualification': '',
        'employment_type': 'Full Time', 'posted_date': None, 'company_name': 'Local Co',
        'source': None, 'original_url': None, 'is_external': 0,
    }
    external_job = {
        'id': 22, 'job_title': 'External Engineer', 'job_description': 'API listing',
        'required_skills': 'Python', 'location': 'Worldwide', 'remote_details': 'Worldwide',
        'salary': '', 'qualification': '', 'employment_type': 'Full Time',
        'posted_date': datetime(2026, 1, 1), 'company_name': 'Source Co',
        'source': 'Jobicy', 'original_url': 'https://jobicy.com/jobs/external-engineer',
        'is_external': 1,
    }
    monkeypatch.setattr(app_module, 'query_db', lambda *_args, **_kwargs: [local_job])
    monkeypatch.setattr(app_module, 'sync_external_jobs_if_due', lambda: False)
    monkeypatch.setattr(app_module, 'cached_external_jobs', lambda *_args: [external_job])

    response = app.test_client().get('/jobs?keyword=Engineer')
    assert response.status_code == 200
    assert b'Local Engineer' in response.data
    assert b'External Engineer' in response.data
    assert b'Apply on Jobicy' in response.data
    assert b'https://jobicy.com/jobs/external-engineer' in response.data
