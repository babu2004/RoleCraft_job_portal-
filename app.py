import os
import uuid
import logging
from functools import wraps
from flask import (
    Flask, render_template, request, redirect, url_for,
    flash, session, send_from_directory, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from config import Config
from database import query_db, execute_db, close_db, get_db
from external_jobs import cached_external_jobs, merge_job_lists, sync_external_jobs_if_due
from ats_checker import ResumeTextError, calculate_ats_score, extract_resume_text

app = Flask(__name__)
app.config.from_object(Config)
csrf = CSRFProtect(app)
limiter = Limiter(key_func=get_remote_address, app=app, default_limits=[], storage_uri='memory://')
logging.basicConfig(level=os.getenv('LOG_LEVEL', 'INFO').upper())
logger = logging.getLogger(__name__)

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
        active_user = query_db("SELECT is_active FROM users WHERE id = %s;", (session['user_id'],), one=True)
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
            active_user = query_db("SELECT is_active FROM users WHERE id = %s;", (session['user_id'],), one=True)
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
    - Latest active jobs pulled directly from MySQL database
    - Popular skills and workflow steps
    """
    sql = """
        SELECT j.id, j.job_title, j.required_skills, j.location, j.salary,
               j.qualification, j.employment_type, j.posted_date,
               c.company_name, NULL AS source, NULL AS original_url, 0 AS is_external
        FROM jobs j
        JOIN companies c ON j.company_id = c.id
        WHERE j.is_active = 1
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
        WHERE j.is_active = 1
    """
    params = []

    if keyword:
        sql += """ AND (j.job_title LIKE %s OR j.job_description LIKE %s 
                   OR j.required_skills LIKE %s OR c.company_name LIKE %s)"""
        kw_pattern = f"%{keyword}%"
        params.extend([kw_pattern, kw_pattern, kw_pattern, kw_pattern])

    if location:
        sql += " AND j.location LIKE %s"
        params.append(f"%{location}%")

    if emp_type:
        sql += " AND j.employment_type = %s"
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
        SELECT j.*, c.company_name, c.description AS company_description,
               c.industry, c.location AS company_location, c.website
        FROM jobs j
        JOIN companies c ON j.company_id = c.id
        WHERE j.id = %s;
    """
    job = query_db(sql, (job_id,), one=True)
    if not job:
        abort(404)

    has_applied = False
    app_status = None
    user_profile = None

    if session.get('user_id') and session.get('role') == 'job_seeker':
        existing_app = query_db(
            "SELECT status FROM applications WHERE job_id = %s AND jobseeker_id = %s;",
            (job_id, session['user_id']),
            one=True
        )
        if existing_app:
            has_applied = True
            app_status = existing_app['status']

        user_profile = query_db(
            "SELECT resume_path FROM jobseeker_profiles WHERE user_id = %s;",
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

        user = query_db("SELECT * FROM users WHERE email = %s;", (email,), one=True)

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
        existing = query_db("SELECT id FROM users WHERE email = %s;", (email,), one=True)
        if existing:
            flash("An account with this email address already exists. Please log in.", "error")
            return render_template('register.html')

        hashed_password = generate_password_hash(password)
        db = get_db()
        try:
            with db.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO users (name, email, password, role, is_active) VALUES (%s, %s, %s, %s, 1);",
                    (name, email, hashed_password, role),
                )
                new_user_id = cursor.lastrowid
                if role == 'job_seeker':
                    cursor.execute("INSERT INTO jobseeker_profiles (user_id) VALUES (%s);", (new_user_id,))
                else:
                    cursor.execute(
                        "INSERT INTO companies (employer_id, company_name) VALUES (%s, %s);",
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


# ==============================================================
# Job Seeker Routes
# ==============================================================

@app.route('/jobseeker/dashboard')
@role_required('job_seeker')
def jobseeker_dashboard():
    """Job seeker dashboard with metrics, completion %, and recent applications."""
    user_id = session['user_id']
    user = query_db("SELECT * FROM users WHERE id = %s;", (user_id,), one=True)
    profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = %s;", (user_id,), one=True)

    # Compute Profile Completion Percentage
    fields = [
        user['name'],
        user['email'],
        profile['phone'] if profile else None,
        profile['education'] if profile else None,
        profile['skills'] if profile else None,
        profile['experience'] if profile else None,
        profile['resume_path'] if profile else None
    ]
    completed_fields = sum(1 for f in fields if f and str(f).strip())
    profile_completion = int((completed_fields / len(fields)) * 100)

    # Application Statistics
    total_apps = query_db("SELECT COUNT(*) AS count FROM applications WHERE jobseeker_id = %s;", (user_id,), one=True)['count']
    pending_apps = query_db("SELECT COUNT(*) AS count FROM applications WHERE jobseeker_id = %s AND status = 'Pending';", (user_id,), one=True)['count']
    shortlisted_apps = query_db("SELECT COUNT(*) AS count FROM applications WHERE jobseeker_id = %s AND status = 'Shortlisted';", (user_id,), one=True)['count']

    # Recent Applications
    recent_apps = query_db("""
        SELECT a.id, a.status, a.applied_date, j.job_title, c.company_name
        FROM applications a
        JOIN jobs j ON a.job_id = j.id
        JOIN companies c ON j.company_id = c.id
        WHERE a.jobseeker_id = %s
        ORDER BY a.applied_date DESC
        LIMIT 5;
    """, (user_id,))

    # Recent Job Matches
    recent_jobs = query_db("""
        SELECT j.id, j.job_title, j.location, j.employment_type, j.salary, c.company_name
        FROM jobs j
        JOIN companies c ON j.company_id = c.id
        WHERE j.is_active = 1
        ORDER BY j.posted_date DESC
        LIMIT 5;
    """)

    return render_template(
        'job_seeker/dashboard.html',
        user=user,
        profile=profile,
        profile_completion=profile_completion,
        total_applications=total_apps,
        pending_count=pending_apps,
        shortlisted_count=shortlisted_apps,
        recent_applications=recent_apps,
        recent_jobs=recent_jobs
    )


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
    user = query_db("SELECT * FROM users WHERE id = %s;", (user_id,), one=True)
    profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = %s;", (user_id,), one=True)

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
        execute_db("UPDATE users SET name = %s WHERE id = %s;", (name, user_id))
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
                SET phone = %s, education = %s, skills = %s, experience = %s, resume_path = %s
                WHERE user_id = %s;
            """, (phone, education, skills, experience, resume_filename, user_id))
        else:
            execute_db("""
                INSERT INTO jobseeker_profiles (user_id, phone, education, skills, experience, resume_path)
                VALUES (%s, %s, %s, %s, %s, %s);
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
    job = query_db("SELECT id, is_active FROM jobs WHERE id = %s;", (job_id,), one=True)
    if not job or job['is_active'] != 1:
        flash("This job posting is inactive or does not exist.", "error")
        return redirect(url_for('jobs'))

    # Check for existing duplicate application
    existing_app = query_db(
        "SELECT id FROM applications WHERE job_id = %s AND jobseeker_id = %s;",
        (job_id, user_id),
        one=True
    )
    if existing_app:
        flash("You have already applied for this position. Duplicate applications are not allowed.", "warning")
        return redirect(url_for('job_details', job_id=job_id))

    profile = query_db("SELECT * FROM jobseeker_profiles WHERE user_id = %s;", (user_id,), one=True)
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
            execute_db("UPDATE jobseeker_profiles SET resume_path = %s WHERE user_id = %s;", (resume_path, user_id))

    if not resume_path:
        flash("Please upload a PDF resume before applying.", "error")
        return redirect(url_for('jobseeker_profile'))

    try:
        query_db("""
            INSERT INTO applications (job_id, jobseeker_id, resume_path, status)
            VALUES (%s, %s, %s, 'Pending');
        """, (job_id, user_id, resume_path), commit=True)
        flash("Your application has been submitted successfully!", "success")
    except Exception as e:
        logger.exception("Application submission failed for job %s and user %s", job_id, user_id)
        flash("Could not submit application. You may have already applied for this job.", "error")

    return redirect(url_for('jobseeker_applications'))


@app.route('/jobseeker/applications')
@role_required('job_seeker')
def jobseeker_applications():
    """View candidate applications with color-coded status badges."""
    user_id = session['user_id']
    apps = query_db("""
        SELECT a.id, a.job_id, a.resume_path, a.status, a.applied_date,
               j.job_title, j.location, j.employment_type, j.salary,
               c.company_name, c.website
        FROM applications a
        JOIN jobs j ON a.job_id = j.id
        JOIN companies c ON j.company_id = c.id
        WHERE a.jobseeker_id = %s
        ORDER BY a.applied_date DESC;
    """, (user_id,))
    return render_template('job_seeker/applications.html', applications=apps)


# ==============================================================
# Employer Routes
# ==============================================================

@app.route('/employer/dashboard')
@role_required('employer')
def employer_dashboard():
    """Employer dashboard with job counts, applicant counts, and recent applicants."""
    employer_id = session['user_id']
    user = query_db("SELECT * FROM users WHERE id = %s;", (employer_id,), one=True)
    company = query_db("SELECT * FROM companies WHERE employer_id = %s;", (employer_id,), one=True)

    company_id = company['id'] if company else None

    total_jobs = 0
    active_jobs = 0
    total_applications = 0
    shortlisted_count = 0
    recent_applicants = []

    if company_id:
        total_jobs = query_db("SELECT COUNT(*) AS count FROM jobs WHERE company_id = %s;", (company_id,), one=True)['count']
        active_jobs = query_db("SELECT COUNT(*) AS count FROM jobs WHERE company_id = %s AND is_active = 1;", (company_id,), one=True)['count']
        total_applications = query_db("""
            SELECT COUNT(*) AS count 
            FROM applications a
            JOIN jobs j ON a.job_id = j.id
            WHERE j.company_id = %s;
        """, (company_id,), one=True)['count']

        shortlisted_count = query_db("""
            SELECT COUNT(*) AS count 
            FROM applications a
            JOIN jobs j ON a.job_id = j.id
            WHERE j.company_id = %s AND a.status = 'Shortlisted';
        """, (company_id,), one=True)['count']

        recent_applicants = query_db("""
            SELECT a.id, a.job_id, a.resume_path, a.status, a.applied_date,
                   j.job_title, u.name AS candidate_name, u.email AS candidate_email
            FROM applications a
            JOIN jobs j ON a.job_id = j.id
            JOIN users u ON a.jobseeker_id = u.id
            WHERE j.company_id = %s
            ORDER BY a.applied_date DESC
            LIMIT 5;
        """, (company_id,))

    return render_template(
        'employer/dashboard.html',
        user=user,
        company=company,
        total_jobs=total_jobs,
        active_jobs=active_jobs,
        total_applications=total_applications,
        shortlisted_count=shortlisted_count,
        recent_applicants=recent_applicants
    )


@app.route('/employer/profile', methods=['GET', 'POST'])
@role_required('employer')
def employer_profile():
    """Manage company profile (name, industry, location, website, description)."""
    employer_id = session['user_id']
    company = query_db("SELECT * FROM companies WHERE employer_id = %s;", (employer_id,), one=True)

    if request.method == 'POST':
        company_name = request.form.get('company_name', '').strip()
        industry = request.form.get('industry', '').strip()
        location = request.form.get('location', '').strip()
        website = request.form.get('website', '').strip()
        description = request.form.get('description', '').strip()

        if not company_name:
            flash("Company name is required.", "error")
            return redirect(url_for('employer_profile'))

        if company:
            execute_db("""
                UPDATE companies 
                SET company_name = %s, industry = %s, location = %s, website = %s, description = %s
                WHERE employer_id = %s;
            """, (company_name, industry, location, website, description, employer_id))
        else:
            execute_db("""
                INSERT INTO companies (employer_id, company_name, industry, location, website, description)
                VALUES (%s, %s, %s, %s, %s, %s);
            """, (employer_id, company_name, industry, location, website, description))

        flash("Company profile updated successfully!", "success")
        return redirect(url_for('employer_profile'))

    return render_template('employer/profile.html', company=company)


@app.route('/employer/jobs')
@role_required('employer')
def employer_jobs():
    """Manage posted jobs with applicant counts."""
    employer_id = session['user_id']
    company = query_db("SELECT id FROM companies WHERE employer_id = %s;", (employer_id,), one=True)

    if not company:
        flash("Please set up your company profile first.", "info")
        return redirect(url_for('employer_profile'))

    jobs_list = query_db("""
        SELECT j.*, 
               (SELECT COUNT(*) FROM applications WHERE job_id = j.id) AS applicant_count
        FROM jobs j
        WHERE j.company_id = %s
        ORDER BY j.posted_date DESC;
    """, (company['id'],))

    return render_template('employer/jobs.html', jobs=jobs_list)


@app.route('/employer/jobs/post', methods=['GET', 'POST'])
@role_required('employer')
def employer_post_job():
    """Post a new job opening."""
    employer_id = session['user_id']
    company = query_db("SELECT id, company_name FROM companies WHERE employer_id = %s;", (employer_id,), one=True)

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

        if not job_title or not location or not required_skills or not job_description:
            flash("Please fill in all mandatory job fields.", "error")
            return render_template('employer/post_job.html')

        if employment_type not in ('Full Time', 'Part Time', 'Internship'):
            employment_type = 'Full Time'

        query_db("""
            INSERT INTO jobs (company_id, job_title, job_description, required_skills, location, salary, qualification, employment_type, is_active)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1);
        """, (company['id'], job_title, job_description, required_skills, location, salary, qualification, employment_type), commit=True)

        flash("Job posted successfully!", "success")
        return redirect(url_for('employer_jobs'))

    return render_template('employer/post_job.html')


@app.route('/employer/jobs/edit/<int:job_id>', methods=['GET', 'POST'])
@role_required('employer')
def employer_edit_job(job_id):
    """Edit existing job, ensuring ownership check."""
    employer_id = session['user_id']
    company = query_db("SELECT id FROM companies WHERE employer_id = %s;", (employer_id,), one=True)
    if not company:
        abort(403)

    job = query_db("SELECT * FROM jobs WHERE id = %s AND company_id = %s;", (job_id, company['id']), one=True)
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
        is_active = int(request.form.get('is_active', 1))

        if not job_title or not location or not required_skills or not job_description:
            flash("Please fill in all required job fields.", "error")
            return render_template('employer/edit_job.html', job=job)

        execute_db("""
            UPDATE jobs
            SET job_title = %s, employment_type = %s, location = %s, salary = %s,
                qualification = %s, required_skills = %s, job_description = %s, is_active = %s
            WHERE id = %s AND company_id = %s;
        """, (job_title, employment_type, location, salary, qualification, required_skills, job_description, is_active, job_id, company['id']))

        flash("Job updated successfully!", "success")
        return redirect(url_for('employer_jobs'))

    return render_template('employer/edit_job.html', job=job)


@app.route('/employer/jobs/delete/<int:job_id>', methods=['POST'])
@role_required('employer')
def employer_delete_job(job_id):
    """Delete a job posting owned by current employer."""
    employer_id = session['user_id']
    company = query_db("SELECT id FROM companies WHERE employer_id = %s;", (employer_id,), one=True)
    if not company:
        abort(403)

    job = query_db("SELECT id FROM jobs WHERE id = %s AND company_id = %s;", (job_id, company['id']), one=True)
    if not job:
        abort(404)

    execute_db("DELETE FROM jobs WHERE id = %s AND company_id = %s;", (job_id, company['id']))
    flash("Job posting deleted successfully.", "success")
    return redirect(url_for('employer_jobs'))


@app.route('/employer/jobs/<int:job_id>/applicants')
@role_required('employer')
def employer_job_applicants(job_id):
    """View applicants for a specific job owned by the current employer."""
    employer_id = session['user_id']
    company = query_db("SELECT id FROM companies WHERE employer_id = %s;", (employer_id,), one=True)
    if not company:
        abort(403)

    job = query_db("SELECT * FROM jobs WHERE id = %s AND company_id = %s;", (job_id, company['id']), one=True)
    if not job:
        abort(404)

    applicants = query_db("""
        SELECT a.id, a.resume_path, a.status, a.applied_date,
               u.id AS candidate_id, u.name AS candidate_name, u.email AS candidate_email,
               p.phone, p.education, p.skills, p.experience
        FROM applications a
        JOIN users u ON a.jobseeker_id = u.id
        LEFT JOIN jobseeker_profiles p ON u.id = p.user_id
        WHERE a.job_id = %s
        ORDER BY a.applied_date DESC;
    """, (job_id,))

    return render_template('employer/applicants.html', job=job, applicants=applicants)


@app.route('/employer/application/<int:app_id>/status', methods=['POST'])
@role_required('employer')
def update_application_status(app_id):
    """
    Update candidate application status:
    - Allowed values: Pending, Shortlisted, Rejected, Selected
    - Ownership verification ensures only owning employer can change status
    """
    employer_id = session['user_id']
    new_status = request.form.get('status', '').strip()

    if new_status not in ('Pending', 'Shortlisted', 'Rejected', 'Selected'):
        flash("Invalid status specified.", "error")
        return redirect(request.referrer or url_for('employer_jobs'))

    # Check ownership via job and company join
    app_record = query_db("""
        SELECT a.id, a.job_id 
        FROM applications a
        JOIN jobs j ON a.job_id = j.id
        JOIN companies c ON j.company_id = c.id
        WHERE a.id = %s AND c.employer_id = %s;
    """, (app_id, employer_id), one=True)

    if not app_record:
        abort(403)

    execute_db("UPDATE applications SET status = %s WHERE id = %s;", (new_status, app_id))
    flash(f"Application status updated to '{new_status}'.", "success")
    return redirect(url_for('employer_job_applicants', job_id=app_record['job_id']))


# ==============================================================
# Admin Routes
# ==============================================================

@app.route('/admin/dashboard')
@role_required('admin')
def admin_dashboard():
    """Administrator dashboard overview with system-wide counts and recent activity."""
    counts = {
        'job_seekers': query_db("SELECT COUNT(*) AS c FROM users WHERE role = 'job_seeker';", one=True)['c'],
        'employers': query_db("SELECT COUNT(*) AS c FROM users WHERE role = 'employer';", one=True)['c'],
        'companies': query_db("SELECT COUNT(*) AS c FROM companies;", one=True)['c'],
        'jobs': query_db("SELECT COUNT(*) AS c FROM jobs;", one=True)['c'],
        'applications': query_db("SELECT COUNT(*) AS c FROM applications;", one=True)['c']
    }

    recent_users = query_db("SELECT id, name, email, role, is_active, created_at FROM users ORDER BY created_at DESC LIMIT 5;")
    recent_jobs = query_db("""
        SELECT j.id, j.job_title, j.location, j.is_active, c.company_name
        FROM jobs j
        LEFT JOIN companies c ON j.company_id = c.id
        ORDER BY j.posted_date DESC
        LIMIT 5;
    """)

    return render_template(
        'admin/dashboard.html',
        counts=counts,
        recent_users=recent_users,
        recent_jobs=recent_jobs
    )


@app.route('/admin/users')
@role_required('admin')
def admin_users():
    """List all registered users for administration."""
    users_list = query_db("SELECT * FROM users ORDER BY id DESC;")
    return render_template('admin/users.html', users=users_list)


@app.route('/admin/user/<int:user_id>/toggle', methods=['POST'])
@role_required('admin')
def admin_toggle_user(user_id):
    """Deactivate or reactivate a user account."""
    if user_id == session.get('user_id'):
        flash("You cannot deactivate your own administrative account.", "warning")
        return redirect(url_for('admin_users'))

    user = query_db("SELECT is_active FROM users WHERE id = %s;", (user_id,), one=True)
    if not user:
        abort(404)

    new_state = 0 if user['is_active'] == 1 else 1
    execute_db("UPDATE users SET is_active = %s WHERE id = %s;", (new_state, user_id))
    action_text = "activated" if new_state == 1 else "deactivated"
    flash(f"User account #{user_id} has been {action_text}.", "success")
    return redirect(url_for('admin_users'))


@app.route('/admin/user/<int:user_id>/delete', methods=['POST'])
@role_required('admin')
def admin_delete_user(user_id):
    """Permanently delete a user account."""
    if user_id == session.get('user_id'):
        flash("You cannot delete your own administrative account.", "warning")
        return redirect(url_for('admin_users'))

    execute_db("DELETE FROM users WHERE id = %s;", (user_id,))
    flash(f"User account #{user_id} deleted successfully.", "success")
    return redirect(url_for('admin_users'))


@app.route('/admin/jobs')
@role_required('admin')
def admin_jobs():
    """View and moderate all job postings across the portal."""
    jobs_list = query_db("""
        SELECT j.*, c.company_name, c.employer_id
        FROM jobs j
        LEFT JOIN companies c ON j.company_id = c.id
        ORDER BY j.posted_date DESC;
    """)
    return render_template('admin/jobs.html', jobs=jobs_list)


@app.route('/admin/jobs/delete/<int:job_id>', methods=['POST'])
@role_required('admin')
def admin_delete_job(job_id):
    """Moderator action to remove inappropriate job posting."""
    execute_db("DELETE FROM jobs WHERE id = %s;", (job_id,))
    flash(f"Job posting #{job_id} has been removed by administrator.", "success")
    return redirect(url_for('admin_jobs'))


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
            "SELECT id FROM jobseeker_profiles WHERE user_id = %s AND resume_path = %s;",
            (user_id, safe_filename),
            one=True
        )
        own_app = query_db(
            "SELECT id FROM applications WHERE jobseeker_id = %s AND resume_path = %s;",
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
            WHERE c.employer_id = %s AND a.resume_path = %s;
        """, (user_id, safe_filename), one=True)
        if employer_app:
            return send_from_directory(app.config['UPLOAD_FOLDER'], safe_filename, as_attachment=True)

    abort(403)


# ==============================================================
# Application Entry Point
# ==============================================================

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=5000, debug=False)
