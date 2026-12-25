import os
import uuid
import logging
import json
from datetime import date, datetime
from io import BytesIO
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, send_file, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from sqlite3 import IntegrityError
from werkzeug.utils import secure_filename
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from config import Config
from database import query_db, execute_db, close_db, get_db
from external_jobs import cached_external_jobs, merge_job_lists, sync_external_jobs_if_due
from ats_checker import ResumeTextError, calculate_ats_score, extract_resume_text
from resume_builder import ResumeValidationError, decode_resume, parse_resume_form, profile_prefill, resume_form_draft
from resume_optimizer import apply_selected_suggestions, optimize_resume
from interview_prep import (
    CATEGORY_LABELS, decode_practice_data, generate_questions,
    grouped_questions, job_description_hash, merge_practice_data,
    save_practice_answers,
)
from job_recommendations import recommend_jobs
from application_tracker import (
    EMPLOYER_STATUS_MAP, PIPELINE_STATUSES, TrackerValidationError, external_tracker_card,
    filter_tracker_cards, internal_tracker_card, tracker_statistics,
    validate_external_application, validate_external_tracker_update,
    validate_internal_tracker_update,
)
from application_analytics import DATE_FILTERS, build_application_analytics
from application_history import HistoryValidationError, insert_status_history, validate_history_note
from interview_scheduling import (
    INTERVIEW_MODES, INTERVIEW_STATUSES, REVIEW_BUCKETS,
    InterviewValidationError, insert_interview_history, is_safe_meeting_url,
    insert_interview_notification, schedule_changed, validate_interview_form,
    validate_review_form,
)
from admin_control import AdminValidationError, clean_admin_text, insert_admin_audit, parse_optional_job_expiry
from account_settings import (
    AccountSettingsError, employer_profile_completion, seeker_profile_completion,
    validate_account_details, validate_new_password,
)
from notification_preferences import DEFAULT_PREFERENCES, insert_application_notification
from web_security import safe_referrer_or
from job_alerts import (
    ALERT_FREQUENCIES, JOB_TYPES, SavedSearchValidationError,
    is_safe_alert_url, validate_saved_search_form,
)

app = Flask(__name__)
app.config.from_object(Config)
csrf = CSRFProtect(app)
limiter = Limiter(key_func=get_remote_address, app=app, default_limits=[], storage_uri='memory://')
logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper())
logger = logging.getLogger(__name__)


@app.context_processor
def inject_unread_job_alert_count():
    """Expose only the current seeker's unread notification count to navigation."""
    unread_count = 0
    if session.get('role') == 'job_seeker' and session.get('user_id'):
        try:
            row = query_db(
                "SELECT COUNT(*) AS count FROM job_alert_notifications WHERE user_id = ? AND read_at IS NULL;",
                (session['user_id'],), one=True,
            )
            unread_count = row['count'] if row else 0
        except Exception:
            logger.debug('Could not load unread job alert count', exc_info=True)
        try:
            row = query_db(
                "SELECT COUNT(*) AS count FROM interview_notifications WHERE user_id = ? AND read_at IS NULL;",
                (session['user_id'],), one=True,
            )
            unread_count += row['count'] if row else 0
        except Exception:
            logger.debug('Could not load unread interview notification count', exc_info=True)
        try:
            row = query_db(
                "SELECT COUNT(*) AS count FROM application_notifications WHERE user_id = ? AND read_at IS NULL;",
                (session['user_id'],), one=True,
            )
            unread_count += row['count'] if row else 0
        except Exception:
            logger.debug('Could not load unread application notification count', exc_info=True)
    return {'unread_job_alert_count': unread_count}

# Register database teardown callback
app.teardown_appcontext(close_db)

# Ensure upload directory exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)


def allowed_file(filename):
    """Verify that file has an allowed extension (PDF only)."""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in app.config['ALLOWED_EXTENSIONS']


def valid_pdf(stream):
    """Check PDF signature and terminal marker while restoring stream position."""
    try:
        current = stream.tell()
        stream.seek(0)
        head = stream.read(5)
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(max(0, size - 2048))
        tail = stream.read(2048).rstrip()
        stream.seek(current)
        return head == b'%PDF-' and b'%%EOF' in tail and size > 8
    except (OSError, ValueError):
        return False


# ==============================================================
# Role-based Access Control (RBAC) Decorators
# ==============================================================

def login_required(f):
    """Ensures user is logged in."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash("Please sign in to access this page.", "warning")
            return redirect(url_for('login'))
        active_user = query_db("SELECT is_active FROM users WHERE id = ?;", (session['user_id'],), one=True)
        if not active_user or active_user['is_active'] != 1:
            session.clear()
            flash("Your account is inactive. Please contact support.", "error")
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


def role_required(*allowed_roles):
    """Ensures user has one of the required roles."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                flash("Please sign in to continue.", "warning")
                return redirect(url_for('login'))
            user_role = session.get('role')
            if user_role not in allowed_roles:
                abort(403)
            active_user = query_db("SELECT is_active FROM users WHERE id = ?;", (session['user_id'],), one=True)
            if not active_user or active_user['is_active'] != 1:
                session.clear()
                flash("Your account is inactive. Please contact support.", "error")
                return redirect(url_for('login'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator


# ==============================================================
# Error Handlers (403, 404, 500)
# ==============================================================

@app.errorhandler(403)
def forbidden_error(e):
    return render_template('errors/403.html'), 403

@app.errorhandler(404)
def not_found_error(e):
    return render_template('errors/404.html'), 404

@app.errorhandler(500)
def internal_error(e):
    logger.error("Unhandled application error: %s", e, exc_info=(type(e), e, e.__traceback__))
    return render_template('errors/500.html'), 500


# ==============================================================
# Public Routes: Homepage, Job Listings & Details
# ==============================================================

@app.route('/')
def index():
    """
    Public Homepage:
    - Hero headline and search bar
    - Latest active jobs pulled directly from SQLite database
    - Popular skills and workflow steps
    """
    sql = """
        SELECT j.id, j.job_title, j.required_skills, j.location, j.salary,
               j.qualification, j.employment_type, j.posted_date,
               c.company_name, NULL AS source, NULL AS original_url, 0 AS is_external
        FROM jobs j
        JOIN companies c ON j.company_id = c.id
        WHERE j.is_active = 1 AND (j.expires_at IS NULL OR j.expires_at > CURRENT_TIMESTAMP)
        ORDER BY j.posted_date DESC
        LIMIT 6;
    """
    latest_jobs = query_db(sql)
    external = []
    try:
        sync_external_jobs_if_due()
        external = cached_external_jobs()
    except Exception:
        logger.exception('Could not load cached external jobs for homepage')
    latest_jobs = merge_job_lists(latest_jobs, external)[:6]
    return render_template('index.html', latest_jobs=latest_jobs)


@app.route('/jobs')
def jobs():
    """
    Public Job Browsing Page:
    - Search by keyword (title, description, skills, company name)
    - Filter by location and employment type
    """
    keyword = request.args.get('keyword', '').strip()
    location = request.args.get('location', '').strip()
    emp_type = request.args.get('type', '').strip()

    sql = """
        SELECT j.id, j.job_title, j.job_description, j.required_skills, j.location,
               j.salary, j.qualification, j.employment_type, j.posted_date,
               c.company_name, NULL AS source, NULL AS original_url, 0 AS is_external
        FROM jobs j
        JOIN companies c ON j.company_id = c.id
        WHERE j.is_active = 1 AND (j.expires_at IS NULL OR j.expires_at > CURRENT_TIMESTAMP)
    """
    params = []

    if keyword:
        sql += """ AND (j.job_title LIKE ? OR j.job_description LIKE ?
                   OR j.required_skills LIKE ? OR c.company_name LIKE ?)"""
        kw_pattern = f"%{keyword}%"
        params.extend([kw_pattern, kw_pattern, kw_pattern, kw_pattern])

    if location:
        sql += " AND j.location LIKE ?"
        params.append(f"%{location}%")

    if emp_type:
        sql += " AND j.employment_type = ?"
        params.append(emp_type)

    sql += " ORDER BY j.posted_date DESC;"
    job_list = query_db(sql, tuple(params))
    external = []
    try:
        sync_external_jobs_if_due()
        external = cached_external_jobs(keyword, location, emp_type)
    except Exception:
        logger.exception('Could not load cached external jobs for listings')
    job_list = merge_job_lists(job_list, external)

    return render_template(
        'jobs.html',
        jobs=job_list,
        keyword=keyword,
        location=location,
        emp_type=emp_type
    )


@app.route('/job/<int:job_id>')
def job_details(job_id):
    """
    Job Details Page:
    - Full details of selected job and hiring company
    - If user is logged in as job seeker, checks if already applied
    """
    sql = """
        SELECT j.*, (j.is_active = 1 AND j.expires_at IS NOT NULL AND j.expires_at <= CURRENT_TIMESTAMP) AS is_expired,
               c.company_name, c.description AS company_description,
               c.industry, c.location AS company_location, c.website
        FROM jobs j
        JOIN companies c ON j.company_id = c.id
        WHERE j.id = ?;
    """
    job = query_db(sql, (job_id,), one=True)
    if not job:
        abort(404)

    has_applied = False
    app_status = None
    user_profile = None

    if session.get('user_id') and session.get('role') == 'job_seeker':
        existing_app = query_db(
            "SELECT status FROM applications WHERE job_id = ? AND jobseeker_id = ?;",
            (job_id, session['user_id']),
            one=True
        )
        if existing_app:
            has_applied = True
            app_status = existing_app['status']

        user_profile = query_db(
            "SELECT resume_path FROM jobseeker_profiles WHERE user_id = ?;",
            (session['user_id'],),
            one=True
        )

    return render_template(
        'job_details.html',
        job=job,
        has_applied=has_applied,
        application_status=app_status,
        user_profile=user_profile
    )


# ==============================================================
# Authentication: Login, Register, Logout
# ==============================================================

@app.route('/login', methods=['GET', 'POST'])
@limiter.limit(os.getenv('LOGIN_RATE_LIMIT', '5 per minute'), methods=['POST'])
def login():
    """
    Unified Login Page for all roles:
    - Role-based redirect upon successful verification
    - Block deactivated users
    """
    if 'user_id' in session:
        role = session.get('role')
        if role == 'job_seeker':
            return redirect(url_for('jobseeker_dashboard'))
        elif role == 'employer':
            return redirect(url_for('employer_dashboard'))
        elif role == 'admin':
            return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        if not email or not password:
            flash("Please enter both email address and password.", "error")
            return render_template('login.html')

        user = query_db("SELECT * FROM users WHERE email = ?;", (email,), one=True)

        if not user or not check_password_hash(user['password'], password):
            flash("Invalid email or password. Please check your credentials.", "error")
            return render_template('login.html')

        if user['is_active'] != 1:
            flash("Your account has been deactivated. Please contact support.", "error")
            return render_template('login.html')

        # Set session variables
        session.clear()
        session['user_id'] = user['id']
        session['name'] = user['name']
        session['email'] = user['email']
        session['role'] = user['role']

        flash(f"Welcome back, {user['name']}!", "success")

        # Redirect according to role
        if user['role'] == 'job_seeker':
            return redirect(url_for('jobseeker_dashboard'))
        elif user['role'] == 'employer':
            return redirect(url_for('employer_dashboard'))
        elif user['role'] == 'admin':
            return redirect(url_for('admin_dashboard'))

    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    """
    Public Registration:
    - Allows only 'job_seeker' and 'employer' roles
    - Does not provide any public admin registration
    """
    if 'user_id' in session:
        return redirect(url_for('index'))

    if request.method == 'POST':
        role = request.form.get('role', '').strip()
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if role not in ('job_seeker', 'employer'):
            flash("Invalid role selection. Only Job Seeker and Employer accounts can be registered.", "error")
            return render_template('register.html')

        if not name or not email or not password:
            flash("All fields are required.", "error")
            return render_template('register.html')

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template('register.html')

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template('register.html')

        # Check for existing email
        existing = query_db("SELECT id FROM users WHERE email = ?;", (email,), one=True)
        if existing:
            flash("An account with this email address already exists. Please log in.", "error")
            return render_template('register.html')

        hashed_password = generate_password_hash(password)
        db = get_db()
        try:
            with db.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO users (name, email, password, role, is_active) VALUES (?, ?, ?, ?, 1);",
                    (name, email, hashed_password, role),
                )
                new_user_id = cursor.lastrowid
                if role == 'job_seeker':
                    cursor.execute("INSERT INTO jobseeker_profiles (user_id) VALUES (?);", (new_user_id,))
                else:
                    cursor.execute(
                        "INSERT INTO companies (employer_id, company_name) VALUES (?, ?);",
                        (new_user_id, f"{name}'s Company"),
                    )
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Registration transaction failed for role %s", role)
            flash("Registration could not be completed. Please try again.", "error")
            return render_template('register.html'), 500

        flash("Registration successful! You may now log in with your credentials.", "success")
        return redirect(url_for('login'))

    return render_template('register.html')


@app.route('/logout', methods=['POST'])
def logout():
    """Clears user session completely."""
    session.clear()
    flash("You have been signed out successfully.", "info")
    return redirect(url_for('index'))


@app.route('/account/settings', methods=['GET', 'POST'])
@login_required
def account_settings():
    """Manage the authenticated user's own account details and notification controls."""
    user_id = session['user_id']
    if request.method == 'POST':
        action = request.form.get('action', '')
        if action == 'account':
            try:
                name, email = validate_account_details(request.form.get('name'), request.form.get('email'))
            except AccountSettingsError as exc:
                flash(str(exc), 'error')
                return redirect(url_for('account_settings'))
            existing = query_db(
                "SELECT id FROM users WHERE email = ? AND id <> ?;", (email, user_id), one=True,
            )
            if existing:
                flash('That email address is already used by another account.', 'error')
                return redirect(url_for('account_settings'))
            try:
                execute_db("UPDATE users SET name = ?, email = ? WHERE id = ?;", (name, email, user_id))
            except IntegrityError:
                get_db().rollback()
                flash('That email address is already used by another account.', 'error')
                return redirect(url_for('account_settings'))
            session['name'] = name
            session['email'] = email
            flash('Account information updated.', 'success')
            return redirect(url_for('account_settings'))
        if action == 'password':
            try:
                current_password, new_password = validate_new_password(
                    request.form.get('current_password'), request.form.get('new_password'),
                    request.form.get('confirm_password'),
                )
            except AccountSettingsError as exc:
                flash(str(exc), 'error')
                return redirect(url_for('account_settings'))
            stored = query_db("SELECT password FROM users WHERE id = ?;", (user_id,), one=True)
            if not stored or not check_password_hash(stored['password'], current_password):
                flash('Current password is incorrect.', 'error')
                return redirect(url_for('account_settings'))
            execute_db("UPDATE users SET password = ? WHERE id = ?;", (generate_password_hash(new_password), user_id))
            flash('Password changed successfully.', 'success')
            return redirect(url_for('account_settings'))
        if action == 'notifications':
            prefs = {
                'job_alerts_enabled': int(request.form.get('job_alerts_enabled') == '1'),
                'interview_updates_enabled': int(request.form.get('interview_updates_enabled') == '1'),
                'application_updates_enabled': int(request.form.get('application_updates_enabled') == '1'),
            }
            execute_db(
                """INSERT INTO user_notification_preferences
                   (user_id, job_alerts_enabled, interview_updates_enabled, application_updates_enabled)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET
                     job_alerts_enabled = excluded.job_alerts_enabled,
                     interview_updates_enabled = excluded.interview_updates_enabled,
                     application_updates_enabled = excluded.application_updates_enabled;""",
                (user_id, prefs['job_alerts_enabled'], prefs['interview_updates_enabled'],
                 prefs['application_updates_enabled']),
            )
            flash('Notification preferences saved.', 'success')
            return redirect(url_for('account_settings'))
        abort(400)

    user = query_db(
        "SELECT id, name, email, role, is_active, created_at FROM users WHERE id = ?;", (user_id,), one=True,
    )
    if not user:
        session.clear()
        return redirect(url_for('login'))
    prefs = query_db(
        "SELECT job_alerts_enabled, interview_updates_enabled, application_updates_enabled FROM user_notification_preferences WHERE user_id = ?;",
        (user_id,), one=True,
    ) or DEFAULT_PREFERENCES.copy()
    profile = None
    company = None
    completion = None
    missing_sections = []
    if user['role'] == 'job_seeker':
        profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = ?;", (user_id,), one=True) or {}
        resume_row = query_db("SELECT resume_data, template FROM resumes WHERE user_id = ?;", (user_id,), one=True)
        try:
            resume_data = decode_resume(resume_row)[0] if resume_row else {}
        except (TypeError, ValueError):
            resume_data = {}
        completion, missing_sections = seeker_profile_completion(user, profile, resume_data, bool(resume_row))
    elif user['role'] == 'employer':
        company = query_db("SELECT * FROM companies WHERE employer_id = ?;", (user_id,), one=True) or {}
        completion, missing_sections = employer_profile_completion(user, company)
    return render_template(
        'account/settings.html', user=user, profile=profile, company=company,
        preferences=prefs, profile_completion=completion, missing_sections=missing_sections,
    )


# ==============================================================
# Job Seeker Routes
# ==============================================================

@app.route('/jobseeker/saved-searches', methods=['GET', 'POST'])
@role_required('job_seeker')
def jobseeker_saved_searches():
    """Manage owner-scoped job searches and alert cadence."""
    user_id = session['user_id']
    if request.method == 'POST':
        action = request.form.get('action', '')
        try:
            if action == 'save':
                values = validate_saved_search_form(request.form)
                raw_id = request.form.get('search_id', '').strip()
                if raw_id:
                    try:
                        search_id = int(raw_id)
                    except ValueError:
                        abort(404)
                    owned = query_db("SELECT id FROM saved_job_searches WHERE id = ? AND user_id = ?;", (search_id, user_id), one=True)
                    if not owned:
                        abort(404)
                    execute_db(
                        """UPDATE saved_job_searches SET name = ?, keywords = ?, location = ?,
                                  job_type = ?, skills = ?, experience_level = ?,
                                  frequency = ?, last_processed_at = NULL
                           WHERE id = ? AND user_id = ?;""",
                        (user_id, values['name'], values['keywords'], values['location'], values['job_type'],
                         values['skills'], values['experience_level'], values['frequency']),
                    )
                flash('Saved search updated. Matching alerts will be processed on the next scheduled run.', 'success')
            elif action in {'pause', 'resume', 'delete'}:
                try:
                    search_id = int(request.form.get('search_id', ''))
                except (TypeError, ValueError):
                    abort(404)
                owned = query_db("SELECT id FROM saved_job_searches WHERE id = ? AND user_id = ?;", (search_id, user_id), one=True)
                if not owned:
                    abort(404)
                if action == 'delete':
                    execute_db("DELETE FROM saved_job_searches WHERE id = ? AND user_id = ?;", (search_id, user_id))
                    flash('Saved search deleted.', 'success')
                elif action == 'pause':
                    execute_db("UPDATE saved_job_searches SET is_active = 0 WHERE id = ? AND user_id = ?;", (search_id, user_id))
                    flash('Alerts paused for this search.', 'info')
                else:
                    execute_db("UPDATE saved_job_searches SET is_active = 1, last_processed_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?;", (search_id, user_id))
                    flash('Alerts resumed. New matches will be checked on the next scheduled run.', 'success')
            else:
                raise SavedSearchValidationError('Choose a valid saved-search action.')
        except SavedSearchValidationError as exc:
            flash(str(exc), 'error')
        return redirect(url_for('jobseeker_saved_searches'))

    searches = query_db("SELECT * FROM saved_job_searches WHERE user_id = ? ORDER BY updated_at DESC, id DESC;", (user_id,)) or []
    editing = None
    edit_id = request.args.get('edit', '').strip()
    if edit_id:
        try:
            editing = query_db("SELECT * FROM saved_job_searches WHERE id = ? AND user_id = ?;", (int(edit_id), user_id), one=True)
        except ValueError:
            abort(404)
        if not editing:
            abort(404)
    return render_template('job_seeker/saved_searches.html', searches=searches, editing=editing,
                           job_types=JOB_TYPES, frequencies=ALERT_FREQUENCIES)


@app.route('/jobseeker/notifications', methods=['GET', 'POST'])
@role_required('job_seeker')
def jobseeker_notifications():
    """Show and update only the signed-in seeker's notifications."""
    user_id = session['user_id']
    if request.method == 'POST':
        action = request.form.get('action', '')
        if action == 'mark_all_read':
            execute_db("UPDATE job_alert_notifications SET read_at = CURRENT_TIMESTAMP WHERE user_id = ? AND read_at IS NULL;", (user_id,))
            execute_db("UPDATE interview_notifications SET read_at = CURRENT_TIMESTAMP WHERE user_id = ? AND read_at IS NULL;", (user_id,))
            execute_db("UPDATE application_notifications SET read_at = CURRENT_TIMESTAMP WHERE user_id = ? AND read_at IS NULL;", (user_id,))
        elif action == 'mark_read':
            try:
                notification_id = int(request.form.get('notification_id', ''))
            except (TypeError, ValueError):
                abort(404)
            execute_db("""UPDATE job_alert_notifications SET read_at = CURRENT_TIMESTAMP
                         WHERE id = ? AND user_id = ? AND read_at IS NULL;""", (notification_id, user_id))
        elif action == 'mark_interview_read':
            try:
                notification_id = int(request.form.get('notification_id', ''))
            except (TypeError, ValueError):
                abort(404)
            execute_db(
                """UPDATE interview_notifications SET read_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND user_id = ? AND read_at IS NULL;""",
                (notification_id, user_id),
            )
        elif action == 'mark_application_read':
            try:
                notification_id = int(request.form.get('notification_id', ''))
            except (TypeError, ValueError):
                abort(404)
            execute_db(
                """UPDATE application_notifications SET read_at = CURRENT_TIMESTAMP
                   WHERE id = ? AND user_id = ? AND read_at IS NULL;""",
                (notification_id, user_id),
            )
        else:
            abort(400)
        return redirect(url_for('jobseeker_notifications'))

    notifications = query_db("""SELECT * FROM job_alert_notifications WHERE user_id = ?
                               ORDER BY created_at DESC, id DESC LIMIT 200;""", (user_id,)) or []
    for notification in notifications:
        notification['safe_external_url'] = (
            notification.get('original_url') if notification.get('source') in {'Jobicy', 'Remote OK'}
            and is_safe_alert_url(notification.get('source'), notification.get('original_url')) else None
        )
    interview_notifications = query_db(
        """SELECT n.id, n.event_type, n.created_at, n.read_at,
                  h.new_date AS interview_date, h.new_start_time AS start_time,
                  h.new_end_time AS end_time, h.new_mode AS interview_mode,
                  h.new_details AS meeting_details, h.new_status AS interview_status,
                  h.note, a.id AS application_id, j.job_title, c.company_name
           FROM interview_notifications n
           JOIN interview_schedules i ON i.id = n.interview_id
           JOIN interview_schedule_history h ON h.id = n.history_event_id
           JOIN applications a ON a.id = i.application_id
           JOIN jobs j ON j.id = a.job_id
           JOIN companies c ON c.id = j.company_id
           WHERE n.user_id = ?
           ORDER BY n.created_at DESC, n.id DESC LIMIT 100;""",
        (user_id,),
    ) or []
    application_notifications = query_db(
        """SELECT n.id, n.created_at, n.read_at, h.previous_status, h.new_status,
                  a.id AS application_id, j.job_title, c.company_name
           FROM application_notifications n
           JOIN application_status_history h ON h.id = n.history_event_id
           JOIN applications a ON a.id = h.application_id
           JOIN jobs j ON j.id = a.job_id
           LEFT JOIN companies c ON c.id = j.company_id
           WHERE n.user_id = ?
           ORDER BY n.created_at DESC, n.id DESC LIMIT 100;""",
        (user_id,),
    ) or []
    for notification in interview_notifications:
        notification['safe_meeting_url'] = (
            notification.get('meeting_details')
            if notification.get('interview_mode') == 'Online'
            and is_safe_meeting_url(notification.get('meeting_details')) else None
        )
    return render_template(
        'job_seeker/notifications.html', notifications=notifications,
        interview_notifications=interview_notifications,
        application_notifications=application_notifications,
    )


@app.route('/jobseeker/dashboard')
@role_required('job_seeker')
def jobseeker_dashboard():
    """Job seeker dashboard with metrics, completion %, and recent applications."""
    user_id = session['user_id']
    user = query_db("SELECT * FROM users WHERE id = ?;", (user_id,), one=True)
    profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = ?;", (user_id,), one=True) or {}
    resume_row = query_db("SELECT resume_data, template FROM resumes WHERE user_id = ?;", (user_id,), one=True)
    try:
        resume_data = decode_resume(resume_row)[0] if resume_row else {}
    except (TypeError, ValueError):
        logger.warning('Saved resume data could not be read while calculating profile completion for user %s', user_id)
        resume_data = {}
    profile_completion, missing_sections = seeker_profile_completion(user, profile, resume_data, bool(resume_row))

    # Application Statistics
    total_apps = query_db("SELECT COUNT(*) AS count FROM applications WHERE jobseeker_id = ?;", (user_id,), one=True)['count']
    pending_apps = query_db("SELECT COUNT(*) AS count FROM applications WHERE jobseeker_id = ? AND status = 'Pending';", (user_id,), one=True)['count']
    shortlisted_apps = query_db("SELECT COUNT(*) AS count FROM applications WHERE jobseeker_id = ? AND status = 'Shortlisted';", (user_id,), one=True)['count']

    # Recent Applications
    recent_apps = query_db("""
        SELECT a.id, a.status, a.applied_date, j.job_title, c.company_name
        FROM applications a
        JOIN jobs j ON a.job_id = j.id
        JOIN companies c ON j.company_id = c.id
        WHERE a.jobseeker_id = ?
        ORDER BY a.applied_date DESC
        LIMIT 5;
    """, (user_id,))

    # Recent Job Matches
    recent_jobs = query_db("""
        SELECT j.id, j.job_title, j.location, j.employment_type, j.salary, c.company_name
        FROM jobs j
        JOIN companies c ON j.company_id = c.id
        WHERE j.is_active = 1 AND (j.expires_at IS NULL OR j.expires_at > CURRENT_TIMESTAMP)
        ORDER BY j.posted_date DESC
        LIMIT 5;
    """)

    return render_template(
        'job_seeker/dashboard.html',
        user=user,
        profile=profile,
        profile_completion=profile_completion,
        missing_profile_sections=missing_sections,
        total_applications=total_apps,
        pending_count=pending_apps,
        shortlisted_count=shortlisted_apps,
        recent_applications=recent_apps,
        recent_jobs=recent_jobs
    )


@app.route('/jobseeker/recommendations')
@role_required('job_seeker')
def jobseeker_recommendations():
    """Rank active public listings against the signed-in seeker's profile."""
    user_id = session['user_id']
    profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = ?;", (user_id,), one=True) or {}
    resume_row = query_db("SELECT resume_data FROM resumes WHERE user_id = ?;", (user_id,), one=True)
    saved_resume = None
    try:
        saved_resume = decode_resume(resume_row)
        resume_data = saved_resume[0] if saved_resume else {}
    except (ValueError, TypeError):
        logger.exception('Stored resume data is invalid for recommendations user %s', user_id)
        resume_data = {}

    location = request.args.get('location', '').strip()[:150]
    supported_types = {'Full Time', 'Part Time', 'Internship', 'Contract', 'Remote'}
    employment_type = request.args.get('type', '').strip()
    if employment_type not in supported_types:
        employment_type = ''

    sql = """
        SELECT j.id, j.job_title, j.job_description, j.required_skills, j.location,
               j.salary, j.qualification, j.employment_type, j.posted_date,
               c.company_name, NULL AS source, NULL AS original_url, 0 AS is_external
        FROM jobs j
        JOIN companies c ON j.company_id = c.id
        WHERE j.is_active = 1 AND (j.expires_at IS NULL OR j.expires_at > CURRENT_TIMESTAMP)
    """
    params = []
    if location:
        sql += " AND j.location LIKE ?"
        params.append(f'%{location}%')
    if employment_type in {'Full Time', 'Part Time', 'Internship'}:
        sql += " AND j.employment_type = ?"
        params.append(employment_type)
    sql += " ORDER BY j.posted_date DESC;"
    jobs = query_db(sql, tuple(params))

    external = []
    external_available = True
    try:
        sync_external_jobs_if_due()
        external = cached_external_jobs(location=location, employment_type=employment_type)
    except Exception:
        external_available = False
        logger.exception('Could not load cached external jobs for recommendations')
    jobs = merge_job_lists(jobs, external)
    recommendations = recommend_jobs(profile, resume_data, jobs)
    has_skills = bool(profile.get('skills') or resume_data.get('skills'))
    has_resume = bool(saved_resume)
    return render_template(
        'job_seeker/recommendations.html', jobs=recommendations,
        location=location, emp_type=employment_type,
        has_skills=has_skills, has_resume=has_resume,
        profile=profile, external_available=external_available,
    )


@app.route('/jobseeker/application-tracker', methods=['GET', 'POST'])
@role_required('job_seeker')
def jobseeker_application_tracker():
    """Show portal applications and private external tracking for one seeker."""
    user_id = session['user_id']
    if request.method == 'POST':
        action = request.form.get('action', '')
        try:
            if action == 'add_external':
                title, company, url, applied_date, status, interview_date, notes = validate_external_application(request.form)
                status_note = validate_history_note(request.form.get('status_note'))
                db = get_db()
                with db.cursor() as cursor:
                    cursor.execute(
                        """INSERT INTO jobseeker_application_tracker
                           (jobseeker_id, external_job_title, external_company_name, application_url,
                            applied_date, tracker_status, interview_date, personal_notes)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?);""",
                        (user_id, title, company, url, applied_date, status, interview_date, notes),
                    )
                    tracker_id = cursor.lastrowid
                    insert_status_history(cursor, user_id=user_id, application_type='external',
                                          tracker_id=tracker_id, new_status=status, note=status_note)
                db.commit()
                flash('External application added to your tracker.', 'success')
            elif action == 'update_external':
                tracker_id = request.form.get('record_id', type=int)
                if not tracker_id:
                    abort(404)
                status, applied_date, interview_date, notes = validate_external_tracker_update(request.form)
                status_note = validate_history_note(request.form.get('status_note'))
                db = get_db()
                with db.cursor() as cursor:
                    cursor.execute("SELECT tracker_status FROM jobseeker_application_tracker WHERE id = ? AND jobseeker_id = ? AND application_id IS NULL;", (tracker_id, user_id))
                    previous = cursor.fetchone()
                    if not previous:
                        abort(404)
                    cursor.execute(
                        """UPDATE jobseeker_application_tracker SET tracker_status = ?, applied_date = ?,
                           interview_date = ?, personal_notes = ? WHERE id = ? AND jobseeker_id = ? AND application_id IS NULL;""",
                        (status, applied_date, interview_date, notes, tracker_id, user_id),
                    )
                    insert_status_history(cursor, user_id=user_id, application_type='external', tracker_id=tracker_id,
                                          previous_status=previous['tracker_status'], new_status=status, note=status_note)
                db.commit()
                flash('External application tracking was updated.', 'success')
            elif action == 'update_internal':
                application_id = request.form.get('application_id', type=int)
                if not application_id:
                    abort(404)
                status, interview_date, notes = validate_internal_tracker_update(request.form)
                status_note = validate_history_note(request.form.get('status_note'))
                row = query_db(
                    """SELECT a.status, t.id AS tracker_id, t.tracker_status FROM applications a
                       LEFT JOIN jobseeker_application_tracker t ON t.application_id = a.id AND t.jobseeker_id = a.jobseeker_id
                       WHERE a.id = ? AND a.jobseeker_id = ?;""", (application_id, user_id), one=True,
                )
                if not row:
                    abort(404)
                old_status = row['tracker_status'] or EMPLOYER_STATUS_MAP.get(row['status'], 'Applied')
                new_status = status or EMPLOYER_STATUS_MAP.get(row['status'], 'Applied')
                db = get_db()
                with db.cursor() as cursor:
                    if row['tracker_id']:
                        cursor.execute(
                            "UPDATE jobseeker_application_tracker SET tracker_status = ?, interview_date = ?, personal_notes = ? WHERE id = ? AND jobseeker_id = ?;",
                            (status, interview_date, notes, row['tracker_id'], user_id),
                        )
                    else:
                        cursor.execute(
                            "INSERT INTO jobseeker_application_tracker (jobseeker_id, application_id, tracker_status, interview_date, personal_notes) VALUES (?, ?, ?, ?, ?);",
                            (user_id, application_id, status, interview_date, notes),
                        )
                    insert_status_history(cursor, user_id=user_id, application_type='internal', application_id=application_id,
                                          previous_status=old_status, new_status=new_status, note=status_note)
                db.commit()
                flash('Application tracking was updated.', 'success')
            else:
                abort(400)
        except TrackerValidationError as exc:
            flash(str(exc), 'error')
        except HistoryValidationError as exc:
            flash(str(exc), 'error')
        return redirect(url_for('jobseeker_application_tracker'))

    internal_rows = query_db(
        """SELECT a.id, a.job_id, a.applied_date, a.status AS employer_status, t.tracker_status,
                  t.interview_date, t.personal_notes, j.job_title, j.location, j.employment_type,
                  c.company_name
           FROM applications a JOIN jobs j ON j.id = a.job_id JOIN companies c ON c.id = j.company_id
           LEFT JOIN jobseeker_application_tracker t ON t.application_id = a.id AND t.jobseeker_id = a.jobseeker_id
           WHERE a.jobseeker_id = ? ORDER BY a.applied_date DESC;""", (user_id,),
    ) or []
    external_rows = query_db(
        """SELECT id, external_job_title AS job_title, external_company_name AS company_name,
                  application_url, applied_date, tracker_status AS status, interview_date, personal_notes
           FROM jobseeker_application_tracker WHERE jobseeker_id = ? AND application_id IS NULL
           ORDER BY applied_date DESC, id DESC;""", (user_id,),
    ) or []
    cards = [internal_tracker_card(row) for row in internal_rows] + [external_tracker_card(row) for row in external_rows]
    title_filter = request.args.get('title', '').strip()[:150]
    company_filter = request.args.get('company', '').strip()[:150]
    status_filter = request.args.get('status', '')
    if status_filter not in PIPELINE_STATUSES:
        status_filter = ''
    cards = filter_tracker_cards(cards, title_filter, company_filter, status_filter)
    lanes = {status: [card for card in cards if card['status'] == status] for status in PIPELINE_STATUSES}
    return render_template(
        'job_seeker/application_tracker.html', statuses=PIPELINE_STATUSES, lanes=lanes,
        stats=tracker_statistics(cards), title_filter=title_filter, company_filter=company_filter,
        status_filter=status_filter, today_iso=date.today().isoformat(),
    )


@app.route('/jobseeker/applications/<application_type>/<int:item_id>/timeline')
@role_required('job_seeker')
def jobseeker_application_timeline(application_type, item_id):
    user_id = session['user_id']
    if application_type == 'internal':
        row = query_db(
            """SELECT a.id, a.applied_date, a.status AS employer_status, t.tracker_status, t.interview_date,
                      t.personal_notes, j.job_id, j.job_title, j.location, j.employment_type, c.company_name
               FROM applications a JOIN jobs j ON j.id = a.job_id JOIN companies c ON c.id = j.company_id
               LEFT JOIN jobseeker_application_tracker t ON t.application_id = a.id AND t.jobseeker_id = a.jobseeker_id
               WHERE a.id = ? AND a.jobseeker_id = ?;""", (item_id, user_id), one=True,
        )
        if not row:
            abort(404)
        card = internal_tracker_card(row)
        created_at = row['applied_date']
        events = query_db(
            "SELECT previous_status, new_status, changed_at, note FROM application_status_history WHERE application_type = 'internal' AND application_id = ? AND jobseeker_id = ? ORDER BY changed_at, id;",
            (item_id, user_id),
        ) or []
    elif application_type == 'external':
        row = query_db(
            """SELECT id, external_job_title AS job_title, external_company_name AS company_name,
                      application_url, applied_date, tracker_status AS status, interview_date, personal_notes, created_at
               FROM jobseeker_application_tracker WHERE id = ? AND jobseeker_id = ? AND application_id IS NULL;""",
            (item_id, user_id), one=True,
        )
        if not row:
            abort(404)
        card = external_tracker_card(row)
        created_at = row['created_at']
        events = query_db(
            "SELECT previous_status, new_status, changed_at, note FROM application_status_history WHERE application_type = 'external' AND tracker_id = ? AND jobseeker_id = ? ORDER BY changed_at, id;",
            (item_id, user_id),
        ) or []
    else:
        abort(404)
    return render_template('job_seeker/application_timeline.html', application_type=application_type,
                           card=card, created_at=created_at, events=events)


@app.route('/jobseeker/application-analytics')
@role_required('job_seeker')
def jobseeker_application_analytics():
    user_id = session['user_id']
    internal = query_db(
        """SELECT a.id, a.job_id, a.applied_date, a.status AS employer_status, t.tracker_status,
                  t.interview_date, t.personal_notes, j.job_title, j.location, j.employment_type, c.company_name
           FROM applications a JOIN jobs j ON j.id = a.job_id JOIN companies c ON c.id = j.company_id
           LEFT JOIN jobseeker_application_tracker t ON t.application_id = a.id AND t.jobseeker_id = a.jobseeker_id
           WHERE a.jobseeker_id = ?;""", (user_id,),
    ) or []
    external = query_db(
        """SELECT id, external_job_title AS job_title, external_company_name AS company_name,
                  applied_date, tracker_status AS status, interview_date, personal_notes
           FROM jobseeker_application_tracker WHERE jobseeker_id = ? AND application_id IS NULL;""", (user_id,),
    ) or []
    cards = [internal_tracker_card(row) for row in internal] + [external_tracker_card(row) for row in external]
    period = request.args.get('period', '30')
    events = query_db("SELECT application_type, application_id, tracker_id, previous_status, new_status, changed_at FROM application_status_history WHERE jobseeker_id = ? ORDER BY changed_at, id;", (user_id,)) or []
    analytics = build_application_analytics(cards, period=period, history_events=events)
    period_options = [('7', 'Last 7 days'), ('30', 'Last 30 days'), ('90', 'Last 90 days'), ('all', 'All time')]
    return render_template('job_seeker/application_analytics.html', analytics=analytics, period_options=period_options)


@app.route('/jobseeker/resume-builder', methods=['GET', 'POST'])
@role_required('job_seeker')
def jobseeker_resume_builder():
    user_id = session['user_id']
    user = query_db("SELECT * FROM users WHERE id = ?;", (user_id,), one=True)
    profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = ?;", (user_id,), one=True)
    row = query_db("SELECT resume_data, template FROM resumes WHERE user_id = ?;", (user_id,), one=True)
    try:
        saved = decode_resume(row)
    except (ValueError, TypeError):
        logger.exception('Stored resume data is invalid for builder user %s', user_id)
        saved = None
    error = None
    if request.method == 'POST':
        try:
            resume_data, template = parse_resume_form(request.form)
            execute_db(
                """INSERT INTO resumes (user_id, resume_data, template) VALUES (?, ?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET resume_data = excluded.resume_data, template = excluded.template;""",
                (user_id, json.dumps(resume_data, ensure_ascii=False), template),
            )
            flash('Your resume was saved.', 'success')
            return redirect(url_for('jobseeker_resume_builder'))
        except ResumeValidationError as exc:
            error = str(exc)
            resume_data = resume_form_draft(request.form, user, profile)
            template = request.form.get('template') if request.form.get('template') in {'classic', 'modern'} else 'classic'
    else:
        resume_data, template = saved if saved else (profile_prefill(user, profile), 'classic')
    return render_template('job_seeker/resume_builder.html', user=user, resume_data=resume_data,
                           template=template, saved=bool(saved), error=error), (400 if error else 200)


@app.route('/jobseeker/resume-builder/pdf')
@role_required('job_seeker')
def jobseeker_resume_builder_pdf():
    user_id = session['user_id']
    row = query_db("SELECT resume_data, template FROM resumes WHERE user_id = ?;", (user_id,), one=True)
    try:
        saved = decode_resume(row)
    except (ValueError, TypeError):
        logger.exception('Could not decode resume for PDF export for user %s', user_id)
        saved = None
    if not saved:
        flash('Save your resume before downloading a PDF.', 'warning')
        return redirect(url_for('jobseeker_resume_builder'))
    from resume_pdf import generate_resume_pdf
    content = generate_resume_pdf(*saved)
    return send_file(BytesIO(content), mimetype='application/pdf', as_attachment=True, download_name='resume.pdf')


@app.route('/jobseeker/resume-optimizer', methods=['GET', 'POST'])
@role_required('job_seeker')
def jobseeker_resume_optimizer():
    """Analyze and explicitly apply grounded suggestions to the seeker's resume."""
    user_id = session['user_id']
    row = query_db("SELECT resume_data, template FROM resumes WHERE user_id = ?;", (user_id,), one=True)
    try:
        saved = decode_resume(row)
    except (ValueError, TypeError):
        logger.exception('Stored resume data is invalid for optimizer user %s', user_id)
        saved = None

    analysis_result = None
    job_description = request.form.get('job_description', '').strip() if request.method == 'POST' else ''
    error = None
    notice = None
    if request.method == 'POST' and not saved:
        error = 'Save a resume in Resume Builder before optimizing it.'
    elif request.method == 'POST' and not job_description:
        error = 'Paste a target job description to analyze your resume.'
    elif request.method == 'POST' and len(job_description) > 30000:
        error = 'Job descriptions must be 30,000 characters or fewer.'
    elif request.method == 'POST':
        resume_data, template = saved
        try:
            analysis_result = optimize_resume(resume_data, job_description)
            if request.form.get('action') == 'apply':
                updated, selected = apply_selected_suggestions(
                    resume_data, analysis_result['suggestions'],
                    request.form.getlist('selected_suggestions'), request.form,
                )
                if selected:
                    execute_db(
                        "UPDATE resumes SET resume_data = ? WHERE user_id = ?;",
                        (json.dumps(updated, ensure_ascii=False), user_id),
                    )
                    saved = (updated, template)
                    analysis_result = optimize_resume(updated, job_description)
                    notice = 'Selected suggestions were applied to your saved resume.'
                else:
                    notice = 'No suggestions were selected; your saved resume was left unchanged.'
        except ValueError as exc:
            error = str(exc)

    return render_template(
        'job_seeker/resume_optimizer.html', has_resume=bool(saved),
        analysis_result=analysis_result, job_description=job_description,
        error=error, notice=notice,
    ), (400 if error else 200)


@app.route('/jobseeker/interview-prep', methods=['GET', 'POST'])
@role_required('job_seeker')
def jobseeker_interview_prep():
    """Prepare and save interview practice notes for the signed-in seeker."""
    user_id = session['user_id']
    resume_exists = query_db("SELECT id FROM resumes WHERE user_id = ?;", (user_id,), one=True)
    error = None
    notice = None

    if request.method == 'POST' and request.form.get('action') == 'prepare':
        job_description = request.form.get('job_description', '').strip()
        resume_row = query_db("SELECT resume_data FROM resumes WHERE user_id = ?;", (user_id,), one=True)
        try:
            saved_resume = decode_resume(resume_row)
        except (ValueError, TypeError):
            logger.exception('Stored resume data is invalid for interview prep user %s', user_id)
            saved_resume = None
        if not saved_resume:
            error = 'Save a resume in Resume Builder before preparing interview questions.'
        else:
            resume_data, _template = saved_resume
            try:
                generated = generate_questions(resume_data, job_description)
                jd_hash = job_description_hash(job_description)
                existing = query_db(
                    "SELECT id, practice_data FROM interview_preparations WHERE user_id = ? AND job_description_hash = ?;",
                    (user_id, jd_hash), one=True,
                )
                if existing:
                    practice_data = merge_practice_data(existing['practice_data'], generated)
                    prep_id = existing['id']
                    execute_db(
                        "UPDATE interview_preparations SET job_description = ?, practice_data = ? WHERE id = ? AND user_id = ?;",
                        (job_description, json.dumps(practice_data, ensure_ascii=False), prep_id, user_id),
                    )
                else:
                    practice_data = merge_practice_data(None, generated)
                    prep_id = execute_db(
                        "INSERT INTO interview_preparations (user_id, job_description_hash, job_description, practice_data) VALUES (?, ?, ?, ?);",
                        (user_id, jd_hash, job_description, json.dumps(practice_data, ensure_ascii=False)),
                    )
                return redirect(url_for('jobseeker_interview_prep', prep=prep_id))
            except ValueError as exc:
                error = str(exc)
    elif request.method == 'POST' and request.form.get('action') == 'save':
        try:
            prep_id = int(request.form.get('prep_id', ''))
        except (TypeError, ValueError):
            abort(404)
        row = query_db(
            "SELECT id, job_description, practice_data FROM interview_preparations WHERE id = ? AND user_id = ?;",
            (prep_id, user_id), one=True,
        )
        if not row:
            abort(404)
        try:
            practice_data = save_practice_answers(decode_practice_data(row['practice_data']), request.form)
        except ValueError as exc:
            error = str(exc)
        else:
            execute_db(
                "UPDATE interview_preparations SET practice_data = ? WHERE id = ? AND user_id = ?;",
                (json.dumps(practice_data, ensure_ascii=False), prep_id, user_id),
            )
            flash('Your interview answers and practice progress were saved.', 'success')
            return redirect(url_for('jobseeker_interview_prep', prep=prep_id))

    preparations = query_db(
        "SELECT id, job_description, updated_at FROM interview_preparations WHERE user_id = ? ORDER BY updated_at DESC;",
        (user_id,),
    )
    prep_id = request.args.get('prep', type=int)
    if request.method == 'POST' and request.form.get('action') == 'save':
        prep_id = int(request.form.get('prep_id'))
    current = None
    if prep_id is not None:
        current = query_db(
            "SELECT id, job_description, practice_data FROM interview_preparations WHERE id = ? AND user_id = ?;",
            (prep_id, user_id), one=True,
        )
        if not current:
            abort(404)
    elif preparations:
        current = query_db(
            "SELECT id, job_description, practice_data FROM interview_preparations WHERE id = ? AND user_id = ?;",
            (preparations[0]['id'], user_id), one=True,
        )

    practice_data = None
    question_groups = {}
    practiced_count = 0
    progress_percent = 0
    if current:
        try:
            practice_data = decode_practice_data(current['practice_data'])
            question_groups = grouped_questions(practice_data)
            practiced_count = sum(1 for answer in practice_data['answers'].values() if answer.get('practiced'))
            total_questions = len(practice_data['questions'])
            progress_percent = round(100 * practiced_count / total_questions) if total_questions else 0
        except (ValueError, TypeError):
            logger.exception('Stored interview preparation is invalid for user %s', user_id)
            error = 'This saved preparation could not be read. Prepare questions again for this job description.'
            current = None

    target_job_description = (
        request.form.get('job_description', '').strip()
        if request.method == 'POST' and request.form.get('action') == 'prepare'
        else (current['job_description'] if current else '')
    )
    return render_template(
        'job_seeker/interview_prep.html', has_resume=bool(resume_exists),
        preparations=preparations or [], current=current,
        practice_data=practice_data, question_groups=question_groups,
        category_labels=CATEGORY_LABELS, practiced_count=practiced_count,
        total_questions=len(practice_data['questions']) if practice_data else 0,
        progress_percent=progress_percent, error=error, notice=notice,
        target_job_description=target_job_description,
    ), (400 if error else 200)


@app.route('/jobseeker/ats-checker', methods=['GET', 'POST'])
@role_required('job_seeker')
def jobseeker_ats_checker():
    """Compare an in-memory resume PDF with a pasted job description."""
    result = None
    error = None
    job_description = ''
    if request.method == 'POST':
        job_description = request.form.get('job_description', '').strip()
        resume = request.files.get('resume')
        if not job_description:
            error = 'Please enter a job description.'
        elif not resume or not resume.filename:
            error = 'Please choose a PDF resume.'
        elif not allowed_file(resume.filename) or not valid_pdf(resume.stream):
            error = 'Only a valid PDF resume can be checked.'
        else:
            try:
                result = calculate_ats_score(extract_resume_text(resume.stream), job_description)
            except (ResumeTextError, ValueError) as exc:
                error = str(exc)
    return render_template(
        'job_seeker/ats_checker.html', result=result,
        job_description=job_description, error=error,
    ), (400 if error else 200)


@app.route('/jobseeker/profile', methods=['GET', 'POST'])
@role_required('job_seeker')
def jobseeker_profile():
    """Job seeker profile management and resume upload."""
    user_id = session['user_id']
    user = query_db("SELECT * FROM users WHERE id = ?;", (user_id,), one=True)
    profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = ?;", (user_id,), one=True)

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        phone = request.form.get('phone', '').strip()
        education = request.form.get('education', '').strip()
        skills = request.form.get('skills', '').strip()
        experience = request.form.get('experience', '').strip()

        if not name:
            flash("Full name cannot be empty.", "error")
            return redirect(url_for('jobseeker_profile'))

        # Update User Name
        execute_db("UPDATE users SET name = ? WHERE id = ?;", (name, user_id))
        session['name'] = name

        resume_filename = profile['resume_path'] if profile else None

        # Check for resume file upload
        if 'resume' in request.files:
            file = request.files['resume']
            if file and file.filename != '':
                if not allowed_file(file.filename) or not valid_pdf(file.stream):
                    flash("Only PDF files are permitted for resumes.", "error")
                    return redirect(url_for('jobseeker_profile'))

                # Generate secure unique filename
                filename = secure_filename(file.filename)
                unique_name = f"resume_{user_id}_{uuid.uuid4().hex[:8]}_{filename}"
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_name)
                file.save(file_path)
                resume_filename = unique_name

        # Update or Insert Job Seeker Profile
        if profile:
            execute_db("""
                UPDATE jobseeker_profiles
                SET phone = ?, education = ?, skills = ?, experience = ?, resume_path = ?
                WHERE user_id = ?;
            """, (phone, education, skills, experience, resume_filename, user_id))
        else:
            execute_db("""
                INSERT INTO jobseeker_profiles (user_id, phone, education, skills, experience, resume_path)
                VALUES (?, ?, ?, ?, ?, ?);
            """, (user_id, phone, education, skills, experience, resume_filename))

        flash("Profile updated successfully!", "success")
        return redirect(url_for('jobseeker_profile'))

    return render_template('job_seeker/profile.html', user=user, profile=profile)


@app.route('/jobseeker/apply/<int:job_id>', methods=['POST'])
@role_required('job_seeker')
def apply_job(job_id):
    """
    Submits a job application:
    - Enforces unique constraint (job_id, jobseeker_id) on DB
    - Validates resume presence (existing profile resume or new PDF upload)
    """
    user_id = session['user_id']

    # Verify job exists and is active
    job = query_db("SELECT id, is_active, expires_at FROM jobs WHERE id = ?;", (job_id,), one=True)
    if not job or job['is_active'] != 1 or (job.get('expires_at') and job['expires_at'] <= datetime.utcnow()):
        flash("This job posting is inactive or does not exist.", "error")
        return redirect(url_for('jobs'))

    # Check for existing duplicate application
    existing_app = query_db(
        "SELECT id FROM applications WHERE job_id = ? AND jobseeker_id = ?;",
        (job_id, user_id),
        one=True
    )
    if existing_app:
        flash("You have already applied for this position. Duplicate applications are not allowed.", "warning")
        return redirect(url_for('job_details', job_id=job_id))

    profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = ?;", (user_id,), one=True)
    resume_path = profile['resume_path'] if profile else None

    # Handle optional new resume upload during application
    if 'resume' in request.files:
        file = request.files['resume']
        if file and file.filename != '':
            if not allowed_file(file.filename) or not valid_pdf(file.stream):
                flash("Only PDF format resumes are allowed.", "error")
                return redirect(url_for('job_details', job_id=job_id))

            filename = secure_filename(file.filename)
            unique_name = f"resume_{user_id}_{uuid.uuid4().hex[:8]}_{filename}"
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_name)
            file.save(file_path)
            resume_path = unique_name

            # Also update profile resume
            execute_db("UPDATE jobseeker_profiles SET resume_path = ? WHERE user_id = ?;", (resume_path, user_id))

    if not resume_path:
        flash("Please upload a PDF resume before applying.", "error")
        return redirect(url_for('jobseeker_profile'))

    db = None
    try:
        db = get_db()
        with db.cursor() as cursor:
            cursor.execute(
                "INSERT INTO applications (job_id, jobseeker_id, resume_path, status) VALUES (?, ?, ?, 'Pending');",
                (job_id, user_id, resume_path),
            )
            application_id = cursor.lastrowid
            insert_status_history(
                cursor, user_id=user_id, application_type='internal',
                application_id=application_id, new_status='Applied',
            )
        db.commit()
        flash("Your application has been submitted successfully!", "success")
    except Exception as e:
        if db is not None:
            db.rollback()
        logger.exception("Application submission failed for job %s and user %s", job_id, user_id)
        flash("Could not submit application. You may have already applied for this job.", "error")

    return redirect(url_for('jobseeker_applications'))


@app.route('/jobseeker/applications')
@role_required('job_seeker')
def jobseeker_applications():
    """View a seeker's own applications and employer-provided interview details."""
    user_id = session['user_id']
    applications = query_db(
        """SELECT a.id, a.job_id, a.resume_path, a.status, a.applied_date,
                  j.job_title, j.location, j.employment_type, j.salary,
                  c.company_name, c.website
           FROM applications a JOIN jobs j ON a.job_id = j.id
           JOIN companies c ON j.company_id = c.id
           WHERE a.jobseeker_id = ? ORDER BY a.applied_date DESC;""",
        (user_id,),
    ) or []
    for application in applications:
        interviews = query_db(
            """SELECT i.id, i.application_id, i.interview_date, i.start_time, i.end_time,
                      i.interview_mode, i.meeting_details, i.interview_status
               FROM interview_schedules i JOIN applications a ON a.id = i.application_id
               WHERE a.jobseeker_id = ? AND a.id = ? AND i.interview_status <> 'Cancelled'
               ORDER BY i.interview_date DESC, i.start_time DESC;""",
            (user_id, application['id']),
        ) or []
        safe_interviews = []
        for interview in interviews:
            item = dict(interview)
            item['safe_meeting_url'] = item['meeting_details'] if item['interview_mode'] == 'Online' and is_safe_meeting_url(item['meeting_details']) else None
            safe_interviews.append(item)
        application['interviews'] = safe_interviews
    return render_template('job_seeker/applications.html', applications=applications)


@app.route('/employer/dashboard')
@role_required('employer')
def employer_dashboard():
    """Employer dashboard with owned jobs, applications, and interview actions."""
    employer_id = session['user_id']
    user = query_db("SELECT * FROM users WHERE id = ?;", (employer_id,), one=True)
    company = query_db("SELECT * FROM companies WHERE employer_id = ?;", (employer_id,), one=True)
    profile_completion, missing_profile_sections = employer_profile_completion(user, company)
    company_id = company['id'] if company else None
    total_jobs = active_jobs = total_applications = shortlisted_count = 0
    recent_applicants = []
    interview_counts = {'upcoming': 0, 'requiring_action': 0, 'completed': 0}
    upcoming_interviews = action_interviews = completed_interviews = []
    if company_id:
        total_jobs = query_db("SELECT COUNT(*) AS count FROM jobs WHERE company_id = ?;", (company_id,), one=True)['count']
        active_jobs = query_db(
            "SELECT COUNT(*) AS count FROM jobs WHERE company_id = ? AND is_active = 1 AND (expires_at IS NULL OR expires_at > CURRENT_TIMESTAMP);",
            (company_id,), one=True,
        )['count']
        total_applications = query_db(
            "SELECT COUNT(*) AS count FROM applications a JOIN jobs j ON a.job_id = j.id WHERE j.company_id = ?;",
            (company_id,), one=True,
        )['count']
        shortlisted_count = query_db(
            "SELECT COUNT(*) AS count FROM applications a JOIN jobs j ON a.job_id = j.id WHERE j.company_id = ? AND a.status = 'Shortlisted';",
            (company_id,), one=True,
        )['count']
        recent_applicants = query_db(
            """SELECT a.id, a.job_id, a.resume_path, a.status, a.applied_date,
                      j.job_title, u.name AS candidate_name, u.email AS candidate_email
               FROM applications a JOIN jobs j ON a.job_id = j.id JOIN users u ON a.jobseeker_id = u.id
               WHERE j.company_id = ? ORDER BY a.applied_date DESC LIMIT 5;""",
            (company_id,),
        ) or []
        interview_counts = query_db(
            """SELECT
                 COALESCE(SUM(interview_status IN ('Scheduled', 'Rescheduled') AND
                   (interview_date > DATE('now','localtime') OR
                    (interview_date = DATE('now','localtime') AND start_time >= TIME('now','localtime')))), 0) AS upcoming,
                 COALESCE(SUM(interview_status IN ('Scheduled', 'Rescheduled') AND
                   (interview_date < DATE('now','localtime') OR
                    (interview_date = DATE('now','localtime') AND start_time < TIME('now','localtime')))), 0) AS requiring_action,
                 COALESCE(SUM(interview_status = 'Completed'), 0) AS completed
               FROM interview_schedules WHERE employer_id = ?;""",
            (employer_id,), one=True,
        ) or interview_counts
        common = """SELECT i.*, a.id AS application_id, a.job_id, u.name AS candidate_name, j.job_title
                    FROM interview_schedules i JOIN applications a ON a.id = i.application_id
                    JOIN users u ON u.id = a.jobseeker_id JOIN jobs j ON j.id = a.job_id
                    WHERE i.employer_id = ? AND """
        upcoming_interviews = query_db(
            common + "i.interview_status IN ('Scheduled','Rescheduled') AND (i.interview_date > DATE('now','localtime') OR (i.interview_date = DATE('now','localtime') AND i.start_time >= TIME('now','localtime'))) ORDER BY i.interview_date, i.start_time LIMIT 10;",
            (employer_id,),
        ) or []
        action_interviews = query_db(
            common + "i.interview_status IN ('Scheduled','Rescheduled') AND (i.interview_date < DATE('now','localtime') OR (i.interview_date = DATE('now','localtime') AND i.start_time < TIME('now','localtime'))) ORDER BY i.interview_date DESC, i.start_time DESC LIMIT 10;",
            (employer_id,),
        ) or []
        completed_interviews = query_db(
            common + "i.interview_status = 'Completed' ORDER BY i.interview_date DESC, i.start_time DESC LIMIT 10;",
            (employer_id,),
        ) or []
    return render_template(
        'employer/dashboard.html', user=user, company=company,
        profile_completion=profile_completion, missing_profile_sections=missing_profile_sections,
        total_jobs=total_jobs, active_jobs=active_jobs, total_applications=total_applications,
        shortlisted_count=shortlisted_count, recent_applicants=recent_applicants,
        interview_counts=interview_counts, upcoming_interviews=upcoming_interviews,
        action_interviews=action_interviews, completed_interviews=completed_interviews,
    )


@app.route('/employer/profile', methods=['GET', 'POST'])
@role_required('employer')
def employer_profile():
    employer_id = session['user_id']
    company = query_db("SELECT * FROM companies WHERE employer_id = ?;", (employer_id,), one=True)
    if request.method == 'POST':
        company_name = request.form.get('company_name', '').strip()
        industry = request.form.get('industry', '').strip()
        location = request.form.get('location', '').strip()
        website = request.form.get('website', '').strip()
        description = request.form.get('description', '').strip()
        if not company_name:
            flash('Company name is required.', 'error')
            return redirect(url_for('employer_profile'))
        if company:
            execute_db(
                """UPDATE companies SET company_name = ?, industry = ?, location = ?, website = ?, description = ?
                   WHERE employer_id = ?;""",
                (company_name, industry, location, website, description, employer_id),
            )
        else:
            execute_db(
                """INSERT INTO companies (employer_id, company_name, industry, location, website, description)
                   VALUES (?, ?, ?, ?, ?, ?);""",
                (employer_id, company_name, industry, location, website, description),
            )
        flash('Company profile updated successfully.', 'success')
        return redirect(url_for('employer_profile'))
    return render_template('employer/profile.html', company=company)


@app.route('/employer/jobs')
@role_required('employer')
def employer_jobs():
    employer_id = session['user_id']
    company = query_db("SELECT id FROM companies WHERE employer_id = ?;", (employer_id,), one=True)
    if not company:
        flash('Please set up your company profile first.', 'info')
        return redirect(url_for('employer_profile'))
    jobs_list = query_db(
        """SELECT j.*, (SELECT COUNT(*) FROM applications WHERE job_id = j.id) AS applicant_count
           FROM jobs j WHERE j.company_id = ? ORDER BY j.posted_date DESC;""",
        (company['id'],),
    ) or []
    return render_template('employer/jobs.html', jobs=jobs_list)

@app.route('/employer/jobs/post', methods=['GET', 'POST'])
@role_required('employer')
def employer_post_job():
    """Post a new job opening."""
    employer_id = session['user_id']
    company = query_db("SELECT id, company_name FROM companies WHERE employer_id = ?;", (employer_id,), one=True)

    if not company or not company['company_name']:
        flash("Please complete your company profile before posting jobs.", "warning")
        return redirect(url_for('employer_profile'))

    if request.method == 'POST':
        job_title = request.form.get('job_title', '').strip()
        employment_type = request.form.get('employment_type', 'Full Time')
        location = request.form.get('location', '').strip()
        salary = request.form.get('salary', '').strip()
        qualification = request.form.get('qualification', '').strip()
        required_skills = request.form.get('required_skills', '').strip()
        job_description = request.form.get('job_description', '').strip()
        try:
            expires_at = parse_optional_job_expiry(request.form.get('expires_on'))
        except AdminValidationError as exc:
            flash(str(exc), 'error')
            return render_template('employer/post_job.html')

        if not job_title or not location or not required_skills or not job_description:
            flash("Please fill in all mandatory job fields.", "error")
            return render_template('employer/post_job.html')

        if employment_type not in ('Full Time', 'Part Time', 'Internship'):
            employment_type = 'Full Time'

        query_db("""
            INSERT INTO jobs (company_id, job_title, job_description, required_skills, location, salary, qualification, employment_type, is_active, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?);
        """, (company['id'], job_title, job_description, required_skills, location, salary, qualification, employment_type, expires_at), commit=True)

        flash("Job posted successfully!", "success")
        return redirect(url_for('employer_jobs'))

    return render_template('employer/post_job.html')


@app.route('/employer/jobs/edit/<int:job_id>', methods=['GET', 'POST'])
@role_required('employer')
def employer_edit_job(job_id):
    """Edit existing job, ensuring ownership check."""
    employer_id = session['user_id']
    company = query_db("SELECT id FROM companies WHERE employer_id = ?;", (employer_id,), one=True)
    if not company:
        abort(403)

    job = query_db("SELECT * FROM jobs WHERE id = ? AND company_id = ?;", (job_id, company['id']), one=True)
    if not job:
        abort(404)

    if request.method == 'POST':
        job_title = request.form.get('job_title', '').strip()
        employment_type = request.form.get('employment_type', 'Full Time')
        location = request.form.get('location', '').strip()
        salary = request.form.get('salary', '').strip()
        qualification = request.form.get('qualification', '').strip()
        required_skills = request.form.get('required_skills', '').strip()
        job_description = request.form.get('job_description', '').strip()
        raw_active = request.form.get('is_active', '1')
        if raw_active not in {'0', '1'}:
            flash('Choose a valid job listing status.', 'error')
            return render_template('employer/edit_job.html', job=job)
        is_active = int(raw_active)
        try:
            expires_at = parse_optional_job_expiry(request.form.get('expires_on'))
        except AdminValidationError as exc:
            flash(str(exc), 'error')
            return render_template('employer/edit_job.html', job=job)

        if not job_title or not location or not required_skills or not job_description:
            flash("Please fill in all required job fields.", "error")
            return render_template('employer/edit_job.html', job=job)

        execute_db("""
            UPDATE jobs
            SET job_title = ?, employment_type = ?, location = ?, salary = ?,
                qualification = ?, required_skills = ?, job_description = ?, is_active = ?, expires_at = ?
            WHERE id = ? AND company_id = ?;
        """, (job_title, employment_type, location, salary, qualification, required_skills, job_description, is_active, expires_at, job_id, company['id']))

        flash("Job updated successfully!", "success")
        return redirect(url_for('employer_jobs'))

    return render_template('employer/edit_job.html', job=job)


@app.route('/employer/jobs/delete/<int:job_id>', methods=['POST'])
@role_required('employer')
def employer_delete_job(job_id):
    """Delete a job posting owned by current employer."""
    employer_id = session['user_id']
    company = query_db("SELECT id FROM companies WHERE employer_id = ?;", (employer_id,), one=True)
    if not company:
        abort(403)

    job = query_db("SELECT id FROM jobs WHERE id = ? AND company_id = ?;", (job_id, company['id']), one=True)
    if not job:
        abort(404)

    execute_db("DELETE FROM jobs WHERE id = ? AND company_id = ?;", (job_id, company['id']))
    flash("Job posting deleted successfully.", "success")
    return redirect(url_for('employer_jobs'))


@app.route('/employer/jobs/<int:job_id>/applicants')
@role_required('employer')
def employer_job_applicants(job_id):
    """View applicants for a specific job owned by the current employer."""
    employer_id = session['user_id']
    company = query_db("SELECT id FROM companies WHERE employer_id = ?;", (employer_id,), one=True)
    if not company:
        abort(403)
    job = query_db("SELECT * FROM jobs WHERE id = ? AND company_id = ?;", (job_id, company['id']), one=True)
    if not job:
        abort(404)
    applicants = query_db("""
        SELECT a.id, a.resume_path, a.status, a.applied_date,
               u.id AS candidate_id, u.name AS candidate_name, u.email AS candidate_email,
               p.phone, p.education, p.skills, p.experience,
               COALESCE(r.review_bucket, 'New') AS review_bucket,
               COALESCE(r.is_favorite, 0) AS is_favorite,
               r.private_notes AS review_notes
        FROM applications a JOIN users u ON a.jobseeker_id = u.id
        LEFT JOIN jobseeker_profiles p ON u.id = p.user_id
        LEFT JOIN employer_applicant_reviews r ON r.application_id = a.id AND r.employer_id = ?
        WHERE a.job_id = ? ORDER BY a.applied_date DESC;
    """, (employer_id, job_id)) or []
    enriched = []
    for applicant in applicants:
        interviews = query_db(
            "SELECT * FROM interview_schedules WHERE application_id = ? AND employer_id = ? ORDER BY interview_date DESC, start_time DESC;",
            (applicant['id'], employer_id),
        ) or []
        for interview in interviews:
            interview['history'] = query_db(
                "SELECT * FROM interview_schedule_history WHERE interview_id = ? ORDER BY changed_at DESC, id DESC;",
                (interview['id'],),
            ) or []
        item = dict(applicant)
        item['interviews'] = interviews
        enriched.append(item)
    return render_template(
        'employer/applicants.html', job=job, applicants=enriched,
        review_buckets=REVIEW_BUCKETS, interview_modes=INTERVIEW_MODES,
        interview_statuses=INTERVIEW_STATUSES,
    )


@app.route('/employer/application/<int:app_id>/review', methods=['POST'])
@role_required('employer')
def employer_review_applicant(app_id):
    employer_id = session['user_id']
    record = query_db(
        """SELECT a.id, j.id AS job_id FROM applications a
           JOIN jobs j ON j.id = a.job_id JOIN companies c ON c.id = j.company_id
           WHERE a.id = ? AND c.employer_id = ?;""",
        (app_id, employer_id), one=True,
    )
    if not record:
        abort(403)
    try:
        bucket, notes, favorite = validate_review_form(request.form)
    except InterviewValidationError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('employer_job_applicants', job_id=record['job_id']))
    execute_db(
        """INSERT INTO employer_applicant_reviews
           (application_id, employer_id, review_bucket, private_notes, is_favorite)
           VALUES (?, ?, ?, ?, ?)
           ON CONFLICT(application_id, employer_id) DO UPDATE SET
             review_bucket = excluded.review_bucket,
             private_notes = excluded.private_notes,
             is_favorite = excluded.is_favorite;""",
        (app_id, employer_id, bucket, notes or None, int(favorite)),
    )
    flash('Private applicant review saved.', 'success')
    return redirect(url_for('employer_job_applicants', job_id=record['job_id'], _anchor=f'applicant-{app_id}'))


@app.route('/employer/application/<int:app_id>/interviews', methods=['POST'])
@role_required('employer')
def employer_manage_interview(app_id):
    """Create or update an interview while recording schedule history and applicant notice."""
    employer_id = session['user_id']
    application = query_db(
        """SELECT a.id, a.job_id, a.jobseeker_id FROM applications a
           JOIN jobs j ON j.id = a.job_id JOIN companies c ON c.id = j.company_id
           WHERE a.id = ? AND c.employer_id = ?;""",
        (app_id, employer_id), one=True,
    )
    if not application:
        abort(403)
    action = request.form.get('action', 'save')
    db = get_db()
    try:
        if action == 'cancel':
            interview_id = request.form.get('interview_id', type=int)
            existing = query_db(
                "SELECT * FROM interview_schedules WHERE id = ? AND application_id = ? AND employer_id = ?;",
                (interview_id, app_id, employer_id), one=True,
            ) if interview_id else None
            if not existing:
                abort(404)
            if existing['interview_status'] == 'Cancelled':
                flash('Interview is already cancelled.', 'info')
                return redirect(url_for('employer_job_applicants', job_id=application['job_id']))
            previous = dict(existing)
            current = dict(previous, interview_status='Cancelled')
            event_note = validate_history_note(request.form.get('event_note'))
            db.execute('BEGIN IMMEDIATE')
            with db.cursor() as cursor:
                cursor.execute(
                    "UPDATE interview_schedules SET interview_status = 'Cancelled' WHERE id = ? AND application_id = ? AND employer_id = ?;",
                    (interview_id, app_id, employer_id),
                )
                event_id = insert_interview_history(
                    cursor, interview_id=interview_id, actor_id=employer_id, event_type='cancelled',
                    previous=previous, current=current, note=event_note,
                )
                insert_interview_notification(
                    cursor, history_event_id=event_id, interview_id=interview_id,
                    user_id=application['jobseeker_id'], event_type='cancelled',
                )
            db.commit()
            flash('Interview cancelled and the applicant was notified.', 'success')
            return redirect(url_for('employer_job_applicants', job_id=application['job_id']))

        if action != 'save':
            abort(400)
        try:
            values = validate_interview_form(request.form)
        except InterviewValidationError as exc:
            flash(str(exc), 'error')
            return redirect(url_for('employer_job_applicants', job_id=application['job_id']))
        interview_id = request.form.get('interview_id', type=int)
        existing = query_db(
            "SELECT * FROM interview_schedules WHERE id = ? AND application_id = ? AND employer_id = ?;",
            (interview_id, app_id, employer_id), one=True,
        ) if interview_id else None
        if interview_id and not existing:
            abort(404)
        db.execute('BEGIN IMMEDIATE')
        with db.cursor() as cursor:
            if existing:
                previous = dict(existing)
                cursor.execute(
                    """UPDATE interview_schedules SET interview_date = ?, start_time = ?, end_time = ?,
                       interview_mode = ?, meeting_details = ?, interview_notes = ?, interview_status = ?
                       WHERE id = ? AND application_id = ? AND employer_id = ?;""",
                    (values['interview_date'], values['start_time'], values['end_time'],
                     values['interview_mode'], values['meeting_details'], values['interview_notes'] or None,
                     values['interview_status'], interview_id, app_id, employer_id),
                )
                current = dict(previous)
                current.update({key: values[key] for key in (
                    'interview_date', 'start_time', 'end_time', 'interview_mode', 'meeting_details',
                    'interview_notes', 'interview_status',
                )})
                changed_schedule = schedule_changed(previous, values)
                changed_status = previous['interview_status'] != values['interview_status']
                changed_notes = (previous.get('interview_notes') or '') != (values['interview_notes'] or '')
                if not (changed_schedule or changed_status or changed_notes):
                    db.rollback()
                    flash('No interview schedule changes were made.', 'info')
                    return redirect(url_for('employer_job_applicants', job_id=application['job_id']))
                if values['interview_status'] == 'Cancelled':
                    event_type = 'cancelled'
                elif changed_schedule:
                    event_type = 'rescheduled'
                elif values['interview_status'] == 'Completed':
                    event_type = 'completed'
                else:
                    event_type = 'updated'
            else:
                cursor.execute(
                    """INSERT INTO interview_schedules
                       (application_id, employer_id, interview_date, start_time, end_time, interview_mode,
                        meeting_details, interview_notes, interview_status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);""",
                    (app_id, employer_id, values['interview_date'], values['start_time'], values['end_time'],
                     values['interview_mode'], values['meeting_details'], values['interview_notes'] or None,
                     values['interview_status']),
                )
                interview_id = cursor.lastrowid
                previous = None
                current = dict(values)
                event_type = 'scheduled'
            event_id = insert_interview_history(
                cursor, interview_id=interview_id, actor_id=employer_id, event_type=event_type,
                previous=previous, current=current, note=values.get('event_note'),
            )
            if event_type in {'scheduled', 'rescheduled', 'cancelled'}:
                insert_interview_notification(
                    cursor, history_event_id=event_id, interview_id=interview_id,
                    user_id=application['jobseeker_id'], event_type=event_type,
                )
        db.commit()
    except Exception:
        db.rollback()
        raise
    flash('Interview schedule saved.', 'success')
    return redirect(url_for('employer_job_applicants', job_id=application['job_id']))


@app.route('/employer/application/<int:app_id>/status', methods=['POST'])
@role_required('employer')
def update_application_status(app_id):
    """Update an employer-owned application and append only real status transitions."""
    employer_id = session['user_id']
    new_status = request.form.get('status', '').strip()
    if new_status not in ('Pending', 'Shortlisted', 'Rejected', 'Selected'):
        flash('Invalid status specified.', 'error')
        return redirect(safe_referrer_or('employer_jobs'))
    app_record = query_db(
        """SELECT a.id, a.job_id, a.jobseeker_id, a.status FROM applications a
           JOIN jobs j ON a.job_id = j.id JOIN companies c ON j.company_id = c.id
           WHERE a.id = ? AND c.employer_id = ?;""",
        (app_id, employer_id), one=True,
    )
    if not app_record:
        abort(403)
    try:
        status_note = validate_history_note(request.form.get('status_note'))
    except HistoryValidationError as exc:
        flash(str(exc), 'error')
        return redirect(url_for('employer_job_applicants', job_id=app_record['job_id']))
    db = get_db()
    try:
        db.execute('BEGIN IMMEDIATE')
        with db.cursor() as cursor:
            cursor.execute("SELECT status FROM applications WHERE id = ?;", (app_id,))
            current = cursor.fetchone()
            if not current:
                abort(404)
            previous_status = EMPLOYER_STATUS_MAP.get(current['status'], 'Applied')
            new_pipeline_status = EMPLOYER_STATUS_MAP.get(new_status, 'Applied')
            cursor.execute("UPDATE applications SET status = ? WHERE id = ?;", (new_status, app_id))
            history_created = insert_status_history(
                cursor, user_id=app_record['jobseeker_id'], application_type='internal',
                application_id=app_id, previous_status=previous_status,
                new_status=new_pipeline_status, note=status_note,
            )
            if history_created:
                insert_application_notification(
                    cursor, user_id=app_record['jobseeker_id'], history_event_id=cursor.lastrowid,
                )
        db.commit()
    except Exception:
        db.rollback()
        raise
    flash(f"Application status updated to '{new_status}'.", 'success')
    return redirect(url_for('employer_job_applicants', job_id=app_record['job_id']))

# Admin Routes
# ==============================================================

@app.route('/admin/dashboard')
@role_required('admin')
def admin_dashboard():
    """Platform-wide aggregate monitoring without loading whole tables."""
    admin_account = query_db(
        "SELECT name, email, role, is_active, created_at FROM users WHERE id = ?;",
        (session['user_id'],), one=True,
    )
    user_counts = query_db(
        """SELECT COUNT(*) AS total_users,
                  SUM(role = 'job_seeker') AS job_seekers,
                  SUM(role = 'employer') AS employers,
                  SUM(role = 'admin') AS admins,
                  SUM(is_active = 1) AS active_users,
                  SUM(is_active = 0) AS suspended_users
           FROM users;""", (), one=True,
    ) or {}
    job_counts = query_db(
        """SELECT COUNT(*) AS total_jobs,
                  SUM(is_active = 1 AND (expires_at IS NULL OR expires_at > CURRENT_TIMESTAMP)) AS active_jobs,
                  SUM(is_active = 1 AND expires_at IS NOT NULL AND expires_at <= CURRENT_TIMESTAMP) AS expired_jobs,
                  SUM(is_active = 0) AS closed_jobs
           FROM jobs;""", (), one=True,
    ) or {}
    app_counts = query_db(
        """SELECT COUNT(*) AS total_applications,
                  SUM(applied_date >= DATETIME('now','-7 days')) AS applications_7d,
                  SUM(applied_date >= DATETIME('now','-30 days')) AS applications_30d
           FROM applications;""", (), one=True,
    ) or {}
    counts = {**user_counts, **job_counts, **app_counts}
    counts = {key: int(value or 0) for key, value in counts.items()}
    counts['companies'] = (query_db("SELECT COUNT(*) AS count FROM companies;", (), one=True) or {}).get('count', 0)
    recent_users = query_db(
        "SELECT id, name, email, role, is_active, created_at FROM users ORDER BY created_at DESC, id DESC LIMIT 6;"
    ) or []
    recent_jobs = query_db(
        """SELECT j.id, j.job_title, j.location, j.is_active, j.expires_at, j.posted_date,
                  (j.is_active = 1 AND j.expires_at IS NOT NULL AND j.expires_at <= CURRENT_TIMESTAMP) AS is_expired,
                  c.company_name, m.moderation_state
           FROM jobs j LEFT JOIN companies c ON j.company_id = c.id
           LEFT JOIN admin_job_moderation m ON m.job_id = j.id
           ORDER BY j.posted_date DESC, j.id DESC LIMIT 6;"""
    ) or []
    recent_audit = query_db(
        """SELECT l.id, l.action_type, l.entity_type, l.target_id, l.created_at, u.name AS admin_name
           FROM admin_audit_logs l JOIN users u ON u.id = l.admin_user_id
           ORDER BY l.created_at DESC, l.id DESC LIMIT 6;"""
    ) or []
    return render_template(
        'admin/dashboard.html', counts=counts, recent_users=recent_users,
        recent_jobs=recent_jobs, recent_audit=recent_audit, admin_account=admin_account,
    )


@app.route('/admin/users')
@role_required('admin')
def admin_users():
    """Search, filter, and paginate users with concise activity summaries."""
    search = request.args.get('q', '').strip()[:100]
    role = request.args.get('role', '')
    state = request.args.get('state', '')
    if role not in {'job_seeker', 'employer', 'admin'}:
        role = ''
    if state not in {'active', 'suspended'}:
        state = ''
    try:
        page = max(1, int(request.args.get('page', '1')))
    except ValueError:
        page = 1
    per_page = 25
    where, params = [], []
    if search:
        where.append('(u.name LIKE ? OR u.email LIKE ?)')
        params.extend([f'%{search}%', f'%{search}%'])
    if role:
        where.append('u.role = ?')
        params.append(role)
    if state:
        where.append('u.is_active = ?')
        params.append(1 if state == 'active' else 0)
    clause = (' WHERE ' + ' AND '.join(where)) if where else ''
    total = (query_db('SELECT COUNT(*) AS count FROM users u' + clause + ';', tuple(params), one=True) or {}).get('count', 0)
    users_list = query_db(
        """SELECT u.id, u.name, u.email, u.role, u.is_active, u.created_at,
                  (SELECT COUNT(*) FROM applications a WHERE a.jobseeker_id = u.id) AS application_count,
                  (SELECT COUNT(*) FROM companies c JOIN jobs j ON j.company_id = c.id WHERE c.employer_id = u.id) AS job_count
           FROM users u""" + clause + " ORDER BY u.created_at DESC, u.id DESC LIMIT ? OFFSET ?;",
        tuple(params + [per_page, (page - 1) * per_page]),
    ) or []
    pages = max(1, (total + per_page - 1) // per_page)
    return render_template(
        'admin/users.html', users=users_list, search=search, selected_role=role,
        selected_state=state, page=page, pages=pages, total=total,
    )


@app.route('/admin/users/<int:user_id>')
@role_required('admin')
def admin_user_detail(user_id):
    user = query_db(
        "SELECT id, name, email, role, is_active, created_at FROM users WHERE id = ?;",
        (user_id,), one=True,
    )
    if not user:
        abort(404)
    activity = {'total_applications': 0, 'total_jobs': 0, 'latest_application': None, 'latest_job': None}
    records = []
    profile = None
    if user['role'] == 'job_seeker':
        activity.update(query_db(
            """SELECT COUNT(*) AS total_applications, MAX(applied_date) AS latest_application
               FROM applications WHERE jobseeker_id = ?;""", (user_id,), one=True,
        ) or {})
        profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = ?;", (user_id,), one=True)
        records = query_db(
            """SELECT a.status, a.applied_date, j.job_title, c.company_name
               FROM applications a JOIN jobs j ON j.id = a.job_id
               LEFT JOIN companies c ON c.id = j.company_id
               WHERE a.jobseeker_id = ? ORDER BY a.applied_date DESC LIMIT 10;""", (user_id,),
        ) or []
    elif user['role'] == 'employer':
        profile = query_db("SELECT * FROM companies WHERE employer_id = ?;", (user_id,), one=True)
        activity.update(query_db(
            """SELECT COUNT(j.id) AS total_jobs, MAX(j.posted_date) AS latest_job
               FROM jobs j JOIN companies c ON c.id = j.company_id WHERE c.employer_id = ?;""",
            (user_id,), one=True,
        ) or {})
        records = query_db(
            """SELECT j.id, j.job_title, j.is_active, j.posted_date,
                      (SELECT COUNT(*) FROM applications a WHERE a.job_id = j.id) AS applicant_count
               FROM jobs j JOIN companies c ON c.id = j.company_id
               WHERE c.employer_id = ? ORDER BY j.posted_date DESC LIMIT 10;""", (user_id,),
        ) or []
    return render_template('admin/user_detail.html', user=user, activity=activity, records=records, profile=profile)


@app.route('/admin/user/<int:user_id>/toggle', methods=['POST'])
@role_required('admin')
def admin_toggle_user(user_id):
    if user_id == session.get('user_id'):
        flash("You cannot deactivate your own administrative account.", "warning")
        return redirect(url_for('admin_users'))

    try:
        reason = clean_admin_text(request.form.get('reason'), 'Reason', 500)
    except AdminValidationError as exc:
        flash(str(exc), 'error')
        return redirect(safe_referrer_or('admin_users'))
    db = get_db()
    try:
        db.execute('BEGIN IMMEDIATE')
        with db.cursor() as cursor:
            cursor.execute("SELECT id, role, is_active FROM users WHERE id = ?;", (user_id,))
            user = cursor.fetchone()
            if not user:
                abort(404)
            new_state = 0 if user['is_active'] == 1 else 1
            if user['role'] == 'admin' and user['is_active'] == 1:
                cursor.execute("SELECT id FROM users WHERE role = 'admin' AND is_active = 1;")
                active_admins = cursor.fetchall()
                if len(active_admins) <= 1:
                    db.rollback()
                    flash('The last active administrator cannot be suspended.', 'error')
                    return redirect(safe_referrer_or('admin_users'))
            cursor.execute("UPDATE users SET is_active = ? WHERE id = ?;", (new_state, user_id))
            action_type = 'user_reactivated' if new_state else 'user_suspended'
            details = reason or ('Account reactivated.' if new_state else 'Account suspended.')
            insert_admin_audit(cursor, admin_id=session['user_id'], action_type=action_type,
                               entity_type='user', target_id=user_id, details=details)
        db.commit()
    except Exception:
        db.rollback()
        raise
    flash(f"User account #{user_id} has been {'reactivated' if new_state else 'suspended'}.", 'success')
    return redirect(url_for('admin_users'))


@app.route('/admin/user/<int:user_id>/delete', methods=['POST'])
@role_required('admin')
def admin_delete_user(user_id):
    """Retained legacy endpoint; permanent user deletion is intentionally disabled."""
    flash('Permanent user deletion is disabled to preserve account history. Suspend the account instead.', 'warning')
    return redirect(url_for('admin_users'))


@app.route('/admin/jobs')
@role_required('admin')
def admin_jobs():
    """Search, filter, and paginate job listings with private moderation state."""
    search = request.args.get('q', '').strip()[:100]
    state = request.args.get('state', '')
    flag = request.args.get('flag', '')
    if state not in {'active', 'expired', 'closed'}:
        state = ''
    if flag not in {'flagged', 'clear'}:
        flag = ''
    try:
        page = max(1, int(request.args.get('page', '1')))
    except ValueError:
        page = 1
    per_page = 25
    where, params = [], []
    if search:
        where.append('(j.job_title LIKE ? OR c.company_name LIKE ? OR u.email LIKE ?)')
        params.extend([f'%{search}%', f'%{search}%', f'%{search}%'])
    if state == 'active':
        where.append('j.is_active = 1 AND (j.expires_at IS NULL OR j.expires_at > CURRENT_TIMESTAMP)')
    elif state == 'expired':
        where.append('j.is_active = 1 AND j.expires_at IS NOT NULL AND j.expires_at <= CURRENT_TIMESTAMP')
    elif state == 'closed':
        where.append('j.is_active = 0')
    if flag == 'flagged':
        where.append("COALESCE(m.moderation_state, 'clear') = 'flagged'")
    elif flag == 'clear':
        where.append("COALESCE(m.moderation_state, 'clear') <> 'flagged'")
    from_sql = " FROM jobs j JOIN companies c ON c.id = j.company_id JOIN users u ON u.id = c.employer_id LEFT JOIN admin_job_moderation m ON m.job_id = j.id"
    clause = (' WHERE ' + ' AND '.join(where)) if where else ''
    total = (query_db('SELECT COUNT(*) AS count' + from_sql + clause + ';', tuple(params), one=True) or {}).get('count', 0)
    jobs_list = query_db(
        """SELECT j.id, j.job_title, j.job_description, j.required_skills, j.location,
                  j.salary, j.qualification, j.employment_type, j.is_active, j.posted_date, j.expires_at,
                  c.company_name, c.employer_id, u.email AS employer_email,
                  COALESCE(m.moderation_state, 'clear') AS moderation_state,
                  m.private_notes AS moderation_notes
           """ + from_sql + clause + " ORDER BY j.posted_date DESC, j.id DESC LIMIT ? OFFSET ?;",
        tuple(params + [per_page, (page - 1) * per_page]),
    ) or []
    pages = max(1, (total + per_page - 1) // per_page)
    return render_template('admin/jobs.html', jobs=jobs_list, search=search, state=state,
                           flag=flag, page=page, pages=pages, total=total, now=datetime.utcnow())


@app.route('/admin/jobs/delete/<int:job_id>', methods=['POST'])
@role_required('admin')
def admin_delete_job(job_id):
    """Retained legacy endpoint; job records are closed, never deleted by admins."""
    flash('Permanent job deletion is disabled. Use the reversible Close listing action instead.', 'warning')
    return redirect(url_for('admin_jobs'))


@app.route('/admin/job/<int:job_id>/status', methods=['POST'])
@role_required('admin')
def admin_job_status(job_id):
    action = request.form.get('action', '')
    if action not in {'close', 'reactivate'}:
        abort(400)
    try:
        reason = clean_admin_text(request.form.get('reason'), 'Reason', 500)
        supplied_expiry = parse_optional_job_expiry(request.form.get('expires_on'))
    except AdminValidationError as exc:
        flash(str(exc), 'error')
        return redirect(safe_referrer_or('admin_jobs'))
    db = get_db()
    try:
        with db.cursor() as cursor:
            cursor.execute("SELECT id, is_active, expires_at FROM jobs WHERE id = ?;", (job_id,))
            job = cursor.fetchone()
            if not job:
                abort(404)
            if action == 'close':
                if job['is_active'] == 0:
                    db.rollback()
                    flash('Listing is already closed.', 'info')
                    return redirect(safe_referrer_or('admin_jobs'))
                cursor.execute("UPDATE jobs SET is_active = 0 WHERE id = ?;", (job_id,))
                action_type = 'job_closed'
                details = reason or 'Listing closed by administrator.'
            else:
                expiry = supplied_expiry if supplied_expiry else job['expires_at']
                if expiry and expiry <= datetime.utcnow():
                    expiry = None
                if job['is_active'] == 1 and (job['expires_at'] is None or job['expires_at'] > datetime.utcnow()) and not supplied_expiry:
                    db.rollback()
                    flash('Listing is already active.', 'info')
                    return redirect(safe_referrer_or('admin_jobs'))
                cursor.execute("UPDATE jobs SET is_active = 1, expires_at = ? WHERE id = ?;", (expiry, job_id))
                action_type = 'job_reactivated'
                details = reason or ('Listing reactivated without an expiration date.' if expiry is None else 'Listing reactivated.')
            insert_admin_audit(cursor, admin_id=session['user_id'], action_type=action_type,
                               entity_type='job', target_id=job_id, details=details)
        db.commit()
    except Exception:
        db.rollback()
        raise
    flash('Job listing ' + ('closed.' if action == 'close' else 'reactivated.'), 'success')
    return redirect(url_for('admin_jobs'))


@app.route('/admin/job/<int:job_id>/moderation', methods=['POST'])
@role_required('admin')
def admin_update_job_moderation(job_id):
    state = request.form.get('moderation_state', '')
    if state not in {'clear', 'flagged', 'reviewed'}:
        abort(400)
    try:
        notes = clean_admin_text(request.form.get('private_notes'), 'Moderation notes', 5000)
        reason = clean_admin_text(request.form.get('reason'), 'Reason', 500)
    except AdminValidationError as exc:
        flash(str(exc), 'error')
        return redirect(safe_referrer_or('admin_jobs'))
    db = get_db()
    try:
        with db.cursor() as cursor:
            cursor.execute("SELECT id FROM jobs WHERE id = ?;", (job_id,))
            if not cursor.fetchone():
                abort(404)
            cursor.execute("SELECT moderation_state, private_notes FROM admin_job_moderation WHERE job_id = ?;", (job_id,))
            previous = cursor.fetchone() or {'moderation_state': 'clear', 'private_notes': None}
            state_changed = previous['moderation_state'] != state
            notes_changed = (previous.get('private_notes') or '') != notes
            cursor.execute(
                """INSERT INTO admin_job_moderation (job_id, last_admin_id, moderation_state, private_notes)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(job_id) DO UPDATE SET last_admin_id = excluded.last_admin_id,
                     moderation_state = excluded.moderation_state, private_notes = excluded.private_notes;""",
                (job_id, session['user_id'], state, notes or None),
            )
            if state_changed:
                details = f"Moderation state changed from {previous['moderation_state']} to {state}."
                if reason:
                    details += ' ' + reason
                insert_admin_audit(cursor, admin_id=session['user_id'], action_type='job_flag_changed',
                                   entity_type='job', target_id=job_id, details=details[:1000])
            if notes_changed:
                details = 'Private moderation note created or updated.'
                if reason:
                    details += ' ' + reason
                insert_admin_audit(cursor, admin_id=session['user_id'], action_type='job_admin_note_updated',
                                   entity_type='job', target_id=job_id, details=details[:1000])
        db.commit()
    except Exception:
        db.rollback()
        raise
    flash('Moderation details saved.', 'success')
    return redirect(url_for('admin_jobs'))


@app.route('/admin/audit-logs')
@role_required('admin')
def admin_audit_logs():
    action = request.args.get('action', '').strip()[:80]
    entity = request.args.get('entity', '')
    target = request.args.get('target_id', '').strip()[:20]
    if entity not in {'user', 'job'}:
        entity = ''
    try:
        target_id = int(target) if target else None
        page = max(1, int(request.args.get('page', '1')))
    except ValueError:
        target_id, page = None, 1
    where, params = [], []
    if action:
        where.append('l.action_type = ?')
        params.append(action)
    if entity:
        where.append('l.entity_type = ?')
        params.append(entity)
    if target_id is not None:
        where.append('l.target_id = ?')
        params.append(target_id)
    clause = (' WHERE ' + ' AND '.join(where)) if where else ''
    total = (query_db('SELECT COUNT(*) AS count FROM admin_audit_logs l' + clause + ';', tuple(params), one=True) or {}).get('count', 0)
    per_page = 50
    logs = query_db(
        """SELECT l.id, l.action_type, l.entity_type, l.target_id, l.details, l.created_at,
                  u.id AS admin_id, u.name AS admin_name
           FROM admin_audit_logs l JOIN users u ON u.id = l.admin_user_id""" + clause +
        " ORDER BY l.created_at DESC, l.id DESC LIMIT ? OFFSET ?;",
        tuple(params + [per_page, (page - 1) * per_page]),
    ) or []
    pages = max(1, (total + per_page - 1) // per_page)
    actions = query_db("SELECT DISTINCT action_type FROM admin_audit_logs ORDER BY action_type;") or []
    return render_template('admin/audit_logs.html', logs=logs, actions=actions, selected_action=action,
                           entity=entity, target_id=target_id, page=page, pages=pages, total=total)


@app.route('/admin/applications')
@role_required('admin')
def admin_applications():
    """Audit view of all job applications platform-wide."""
    apps_list = query_db("""
        SELECT a.id, a.resume_path, a.status, a.applied_date,
               j.job_title, u.name AS candidate_name, u.email AS candidate_email,
               c.company_name
        FROM applications a
        JOIN jobs j ON a.job_id = j.id
        JOIN users u ON a.jobseeker_id = u.id
        LEFT JOIN companies c ON j.company_id = c.id
        ORDER BY a.applied_date DESC;
    """)
    return render_template('admin/applications.html', applications=apps_list)


# ==============================================================
# Secure Resume Download Handler
# ==============================================================

@app.route('/download/resume/<filename>')
@login_required
def download_resume(filename):
    """
    Secure file download endpoint:
    - Authorisation check: Only owning job seeker, hiring employer of applied job, or admin can download
    """
    safe_filename = secure_filename(filename)
    user_id = session['user_id']
    role = session['role']

    # Admin has universal audit access
    if role == 'admin':
        return send_from_directory(app.config['UPLOAD_FOLDER'], safe_filename, as_attachment=True)

    # Job Seeker can download if it's their own resume
    if role == 'job_seeker':
        own_profile = query_db(
            "SELECT id FROM jobseeker_profiles WHERE user_id = ? AND resume_path = ?;",
            (user_id, safe_filename),
            one=True
        )
        own_app = query_db(
            "SELECT id FROM applications WHERE jobseeker_id = ? AND resume_path = ?;",
            (user_id, safe_filename),
            one=True
        )
        if own_profile or own_app:
            return send_from_directory(app.config['UPLOAD_FOLDER'], safe_filename, as_attachment=True)

    # Employer can download if candidate submitted it for one of their jobs
    if role == 'employer':
        employer_app = query_db("""
            SELECT a.id
            FROM applications a
            JOIN jobs j ON a.job_id = j.id
            JOIN companies c ON j.company_id = c.id
            WHERE c.employer_id = ? AND a.resume_path = ?;
        """, (user_id, safe_filename), one=True)
        if employer_app:
            return send_from_directory(app.config['UPLOAD_FOLDER'], safe_filename, as_attachment=True)

    abort(403)


# ==============================================================
# Application Entry Point
# ==============================================================

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=False)
