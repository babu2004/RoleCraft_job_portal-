"""Public remote job feed parsing and hourly SQLite cache synchronization."""

import json
import logging
from datetime import datetime, timezone
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from database import get_db, query_db

logger = logging.getLogger(__name__)

JOBICY_URL = 'https://jobicy.com/api/v2/remote-jobs?count=100'
REMOTE_OK_URL = 'https://remoteok.com/api'
REQUEST_TIMEOUT_SECONDS = 10


def _clean(value, limit=None):
    if value is None:
        return ''
    result = str(value).strip()
    return result[:limit] if limit else result


def _date(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except (TypeError, ValueError):
        return None


def _source_url(value, source):
    url = _clean(value, 500)
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or '').lower()
        port = parsed.port
        allowed = 'jobicy.com' if source == 'Jobicy' else 'remoteok.com'
        invalid_port = port is not None and not (
            (parsed.scheme == 'https' and port == 443) or (parsed.scheme == 'http' and port == 80)
        )
        if (parsed.scheme not in ('http', 'https') or not (host == allowed or host.endswith('.' + allowed))
                or parsed.username is not None or parsed.password is not None
                or any(char.isspace() for char in url)
                or invalid_port):
            return None
        return url
    except ValueError:
        return None


def _employment_type(value):
    if isinstance(value, list):
        value = ' '.join(str(item) for item in value)
    text = _clean(value).lower().replace('_', '-').replace(' ', '-')
    if 'intern' in text:
        return 'Internship'
    if 'part' in text:
        return 'Part Time'
    if 'full' in text:
        return 'Full Time'
    if 'contract' in text:
        return 'Contract'
    return 'Remote'


def _salary(minimum, maximum, currency='', period=''):
    values = []
    for amount in (minimum, maximum):
        try:
            number = int(float(amount or 0))
        except (TypeError, ValueError):
            number = 0
        values.append(number)
    low, high = values
    if not low and not high:
        return ''
    text = f'{currency} ' if currency else ''
    text += str(low) if low == high or not high else f'{low} - {high}'
    return (text + (f' / {period}' if period else ''))[:100]


def parse_jobicy(payload):
    """Convert Jobicy's public {jobs: [...]} response into cache rows."""
    if not isinstance(payload, dict) or not isinstance(payload.get('jobs'), list):
        raise ValueError('Malformed Jobicy response: expected a jobs array')
    result, seen = [], set()
    for item in payload['jobs']:
        if not isinstance(item, dict):
            continue
        external_id = _clean(item.get('id') or item.get('jobSlug'), 160)
        url = _source_url(item.get('url'), 'Jobicy')
        title = _clean(item.get('jobTitle'), 150)
        company = _clean(item.get('companyName'), 150)
        if not external_id or external_id in seen or not url or not title or not company:
            continue
        seen.add(external_id)
        skills = item.get('jobTypeSlugs') or item.get('jobType') or []
        if isinstance(skills, str):
            skills = [skills]
        result.append({
            'source': 'Jobicy', 'external_id': external_id, 'job_title': title,
            'company_name': company, 'job_description': _clean(item.get('jobDescription') or item.get('jobExcerpt')),
            'required_skills': ', '.join(_clean(tag) for tag in (item.get('jobIndustry') or []) if tag)
                if isinstance(item.get('jobIndustry'), list) else _clean(item.get('jobIndustry')),
            'location': _clean(item.get('jobGeo') or 'Remote', 255),
            'remote_details': _clean(item.get('jobGeo') or 'Remote', 255),
            'salary': _salary(item.get('salaryMin'), item.get('salaryMax'), item.get('salaryCurrency'), item.get('salaryPeriod')),
            'qualification': _clean(item.get('jobLevel') or '', 150),
            'employment_type': _employment_type(skills), 'original_url': url,
            'posted_date': _date(item.get('pubDate')),
            'expires_at': _date(item.get('expiryDate')),
        })
    return result


def parse_remote_ok(payload):
    """Convert Remote OK's metadata-prefixed JSON array into cache rows."""
    if not isinstance(payload, list):
        raise ValueError('Malformed Remote OK response: expected an array')
    result, seen = [], set()
    for item in payload:
        if not isinstance(item, dict) or not item.get('position'):
            continue
        external_id = _clean(item.get('id') or item.get('slug'), 160)
        url = _source_url(item.get('url') or item.get('apply_url'), 'Remote OK')
        title = _clean(item.get('position'), 150)
        company = _clean(item.get('company'), 150)
        if not external_id or external_id in seen or not url or not company:
            continue
        seen.add(external_id)
        tags = item.get('tags') if isinstance(item.get('tags'), list) else []
        result.append({
            'source': 'Remote OK', 'external_id': external_id, 'job_title': title,
            'company_name': company, 'job_description': _clean(item.get('description')),
            'required_skills': ', '.join(_clean(tag) for tag in tags if tag),
            'location': _clean(item.get('location') or 'Remote', 255),
            'remote_details': _clean(item.get('location') or 'Remote', 255),
            'salary': _salary(item.get('salary_min'), item.get('salary_max'), item.get('salary_currency')),
            'qualification': '', 'employment_type': _employment_type(tags),
            'original_url': url, 'posted_date': _date(item.get('date')),
            'expires_at': None,
        })
    return result


def _fetch_json(url):
    request = Request(url, headers={
        'Accept': 'application/json',
        'User-Agent': 'SmartJobPortal/1.0 (public job feed client)',
    })
    with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        if getattr(response, 'status', 200) != 200:
            raise ValueError(f'Provider returned HTTP {response.status}')
        return json.loads(response.read().decode('utf-8'))


def fetch_jobicy():
    return parse_jobicy(_fetch_json(JOBICY_URL))


def fetch_remote_ok():
    return parse_remote_ok(_fetch_json(REMOTE_OK_URL))


UPSERT_SQL = """
    INSERT INTO external_jobs
        (source, external_id, job_title, company_name, job_description, required_skills,
         location, remote_details, salary, qualification, employment_type, original_url,
         posted_date, expires_at, is_active, last_seen_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(source, external_id) DO UPDATE SET
        job_title = excluded.job_title, company_name = excluded.company_name,
        job_description = excluded.job_description, required_skills = excluded.required_skills,
        location = excluded.location, remote_details = excluded.remote_details,
        salary = excluded.salary, qualification = excluded.qualification,
        employment_type = excluded.employment_type, original_url = excluded.original_url,
        posted_date = excluded.posted_date, expires_at = excluded.expires_at,
        is_active = excluded.is_active, last_seen_at = excluded.last_seen_at
"""
def sync_external_jobs_if_due():
    """Claim a shared hourly refresh slot, then update only external tables."""
    try:
        db = get_db()
        with db.cursor() as cursor:
            cursor.execute("INSERT OR IGNORE INTO external_job_sync (provider) VALUES ('combined')")
            db.commit()
            cursor.execute("""
                UPDATE external_job_sync SET last_attempt = CURRENT_TIMESTAMP
                WHERE provider = 'combined'
                  AND (last_attempt IS NULL OR last_attempt <= datetime('now', '-1 hour'))
            """)
            claimed = cursor.rowcount == 1
            db.commit()
        if not claimed:
            return False
    except Exception:
        logger.exception('Could not claim external jobs refresh slot')
        return False

    sync_time = datetime.utcnow().replace(microsecond=0)
    successful_sources = set()
    providers = (('Jobicy', fetch_jobicy), ('Remote OK', fetch_remote_ok))
    for source, fetcher in providers:
        try:
            jobs = fetcher()
            if not isinstance(jobs, list):
                raise ValueError('Provider parser did not return a list')
            db = get_db()
            with db.cursor() as cursor:
                for job in jobs:
                    expires_at = job.get('expires_at')
                    active = not expires_at or expires_at > sync_time
                    cursor.execute(UPSERT_SQL, (
                        job['source'], job['external_id'], job['job_title'], job['company_name'],
                        job['job_description'], job['required_skills'], job['location'],
                        job['remote_details'], job['salary'], job['qualification'],
                        job['employment_type'], job['original_url'], job['posted_date'],
                        expires_at, int(active), sync_time,
                    ))
                if source == 'Remote OK':
                    cursor.execute("""
                        UPDATE external_jobs SET is_active = 0
                        WHERE source = ? AND is_active = 1 AND last_seen_at < ?
                    """, (source, sync_time))
            db.commit()
            successful_sources.add(source)
        except Exception as exc:
            try:
                get_db().rollback()
            except Exception:
                pass
            logger.warning('External job provider %s failed: %s', source, exc)

    if successful_sources:
        try:
            with get_db().cursor() as cursor:
                cursor.execute("UPDATE external_job_sync SET last_success = CURRENT_TIMESTAMP WHERE provider = 'combined'")
            get_db().commit()
        except Exception:
            logger.exception('Could not record external jobs refresh success')
    return bool(successful_sources)


def cached_external_jobs(keyword='', location='', employment_type=''):
    sql = """
        SELECT id, job_title, job_description, required_skills, location, remote_details,
               salary, qualification, employment_type, posted_date, company_name,
               source, original_url, created_at, 1 AS is_external
        FROM external_jobs
        WHERE is_active = 1 AND (expires_at IS NULL OR expires_at > CURRENT_TIMESTAMP)
    """
    params = []
    if keyword:
        pattern = f'%{keyword}%'
        sql += " AND (job_title LIKE ? OR job_description LIKE ? OR required_skills LIKE ? OR company_name LIKE ?)"
        params.extend([pattern] * 4)
    if location:
        sql += ' AND location LIKE ?'
        params.append(f'%{location}%')
    if employment_type:
        sql += ' AND employment_type = ?'
        params.append(employment_type)
    sql += ' ORDER BY posted_date DESC'
    return query_db(sql, tuple(params))


def merge_job_lists(local_jobs, external_jobs):
    """Keep every local post and suppress duplicate external title/company pairs."""
    merged = list(local_jobs or [])
    seen = {
        (_clean(job.get('job_title')).casefold(), _clean(job.get('company_name')).casefold())
        for job in merged
    }
    for job in external_jobs or []:
        key = (_clean(job.get('job_title')).casefold(), _clean(job.get('company_name')).casefold())
        if key not in seen:
            merged.append(job)
            seen.add(key)
    return sorted(merged, key=lambda job: job.get('posted_date') or datetime.min, reverse=True)


