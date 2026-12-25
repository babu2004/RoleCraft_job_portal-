-- Smart Job Portal SQLite schema. Apply explicitly with scripts/initialize_database.py.
PRAGMA foreign_keys = ON;

-- 1. Users table (Central authentication table)
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    password VARCHAR(255) NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('job_seeker', 'employer', 'admin')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Job Seeker Profiles table
CREATE TABLE IF NOT EXISTS jobseeker_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INT NOT NULL,
    phone VARCHAR(25) NULL,
    education VARCHAR(255) NULL,
    skills TEXT NULL,
    experience TEXT NULL,
    resume_path VARCHAR(255) NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_profile_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE (user_id)
);

-- 3. Job seeker resume builder documents (one editable resume per seeker)
CREATE TABLE IF NOT EXISTS resumes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INT NOT NULL,
    resume_data TEXT NOT NULL,
    template VARCHAR(20) NOT NULL DEFAULT 'classic',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_resume_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE (user_id)
);

-- 4. Job seeker interview preparation workspaces, keyed by user and job description
CREATE TABLE IF NOT EXISTS interview_preparations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INT NOT NULL,
    job_description_hash CHAR(64) NOT NULL,
    job_description TEXT NOT NULL,
    practice_data TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_interview_prep_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE (user_id, job_description_hash)
);

-- 5. Companies table
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employer_id INT NOT NULL,
    company_name VARCHAR(150) NOT NULL,
    description TEXT NULL,
    industry VARCHAR(100) NULL,
    location VARCHAR(150) NULL,
    website VARCHAR(200) NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_company_employer FOREIGN KEY (employer_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE (employer_id)
);

-- 6. Jobs table
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INT NOT NULL,
    job_title VARCHAR(150) NOT NULL,
    job_description TEXT NOT NULL,
    required_skills TEXT NOT NULL,
    location VARCHAR(150) NOT NULL,
    salary VARCHAR(100) NULL,
    qualification VARCHAR(150) NULL,
    employment_type TEXT NOT NULL DEFAULT 'Full Time' CHECK (employment_type IN ('Full Time', 'Part Time', 'Internship')),
    is_active INTEGER NOT NULL DEFAULT 1,
    posted_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    expires_at DATETIME NULL,
    CONSTRAINT fk_job_company FOREIGN KEY (company_id) REFERENCES companies(id) ON DELETE CASCADE
);

-- 7. Applications table (with unique constraint on job_id and jobseeker_id)
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INT NOT NULL,
    jobseeker_id INT NOT NULL,
    resume_path VARCHAR(255) NULL,
    status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending', 'Shortlisted', 'Rejected', 'Selected')),
    applied_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_app_job FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE,
    CONSTRAINT fk_app_jobseeker FOREIGN KEY (jobseeker_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT uq_job_jobseeker UNIQUE (job_id, jobseeker_id)
);

-- 8. Job seeker-owned application notes, stage overrides, and manual external tracking
CREATE TABLE IF NOT EXISTS jobseeker_application_tracker (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jobseeker_id INT NOT NULL,
    application_id INT NULL,
    external_job_title VARCHAR(150) NULL,
    external_company_name VARCHAR(150) NULL,
    application_url VARCHAR(500) NULL,
    applied_date DATE NULL,
    tracker_status TEXT NULL CHECK (tracker_status IN ('Applied', 'Under Review', 'Interview', 'Offer', 'Rejected', 'Withdrawn')),
    interview_date DATE NULL,
    personal_notes TEXT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_tracker_jobseeker FOREIGN KEY (jobseeker_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_tracker_application FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE,
    UNIQUE (application_id)
);

-- 9. Append-only status history for internal and manually tracked external applications
CREATE TABLE IF NOT EXISTS application_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jobseeker_id INT NOT NULL,
    application_type TEXT NOT NULL CHECK (application_type IN ('internal', 'external')),
    application_id INT NULL,
    tracker_id BIGINT NULL,
    previous_status TEXT NULL CHECK (previous_status IN ('Applied', 'Under Review', 'Interview', 'Offer', 'Rejected', 'Withdrawn')),
    new_status TEXT NOT NULL CHECK (new_status IN ('Applied', 'Under Review', 'Interview', 'Offer', 'Rejected', 'Withdrawn')),
    changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    note VARCHAR(1000) NULL,
    CONSTRAINT fk_status_history_user FOREIGN KEY (jobseeker_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_status_history_application FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE,
    CONSTRAINT fk_status_history_tracker FOREIGN KEY (tracker_id) REFERENCES jobseeker_application_tracker(id) ON DELETE CASCADE
);

-- 10. External public job listings (kept separate from employer-created jobs)
CREATE TABLE IF NOT EXISTS external_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source VARCHAR(30) NOT NULL,
    external_id VARCHAR(160) NOT NULL,
    job_title VARCHAR(150) NOT NULL,
    company_name VARCHAR(150) NOT NULL,
    job_description TEXT NULL,
    required_skills TEXT NULL,
    location VARCHAR(255) NOT NULL DEFAULT 'Remote',
    remote_details VARCHAR(255) NULL,
    salary VARCHAR(100) NULL,
    qualification VARCHAR(150) NULL,
    employment_type VARCHAR(50) NOT NULL DEFAULT 'Remote',
    original_url VARCHAR(500) NOT NULL,
    posted_date DATETIME NULL,
    expires_at DATETIME NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    last_seen_at DATETIME NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source, external_id)
);

-- 11. Job seeker saved searches and alert-processing cadence
CREATE TABLE IF NOT EXISTS saved_job_searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INT NOT NULL,
    name VARCHAR(100) NOT NULL,
    keywords VARCHAR(255) NULL,
    location VARCHAR(150) NULL,
    job_type VARCHAR(50) NULL,
    skills VARCHAR(500) NULL,
    experience_level VARCHAR(100) NULL,
    frequency TEXT NOT NULL DEFAULT 'daily' CHECK (frequency IN ('daily', 'weekly')),
    is_active INTEGER NOT NULL DEFAULT 1,
    last_processed_at DATETIME NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_saved_search_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 12. In-app notifications; one notification per saved search and listing
CREATE TABLE IF NOT EXISTS job_alert_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INT NOT NULL,
    saved_search_id BIGINT NOT NULL,
    listing_key VARCHAR(180) NOT NULL,
    source VARCHAR(30) NOT NULL,
    internal_job_id INT NULL,
    external_job_id BIGINT NULL,
    job_title VARCHAR(150) NOT NULL,
    company_name VARCHAR(150) NOT NULL,
    location VARCHAR(255) NOT NULL DEFAULT '',
    original_url VARCHAR(500) NULL,
    match_score TINYINT NOT NULL,
    matched_terms TEXT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    read_at DATETIME NULL,
    CONSTRAINT fk_alert_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT fk_alert_search FOREIGN KEY (saved_search_id) REFERENCES saved_job_searches(id) ON DELETE CASCADE,
    CONSTRAINT fk_alert_internal_job FOREIGN KEY (internal_job_id) REFERENCES jobs(id) ON DELETE CASCADE,
    CONSTRAINT fk_alert_external_job FOREIGN KEY (external_job_id) REFERENCES external_jobs(id) ON DELETE CASCADE,
    UNIQUE (saved_search_id, listing_key)
);

-- 13. Shared hourly refresh lease and last successful sync timestamp
CREATE TABLE IF NOT EXISTS external_job_sync (
    provider VARCHAR(30) PRIMARY KEY,
    last_attempt DATETIME NULL,
    last_success DATETIME NULL
);

-- 14. Employer-private review labels and notes for a portal application
CREATE TABLE IF NOT EXISTS employer_applicant_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INT NOT NULL,
    employer_id INT NOT NULL,
    review_bucket TEXT NOT NULL DEFAULT 'New' CHECK (review_bucket IN ('New', 'Shortlisted', 'Interview', 'Hired', 'Rejected')),
    is_favorite INTEGER NOT NULL DEFAULT 0,
    private_notes TEXT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_employer_review_application FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE,
    CONSTRAINT fk_employer_review_employer FOREIGN KEY (employer_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE (application_id, employer_id)
);

-- 15. Employer interview schedules, separate from application status
CREATE TABLE IF NOT EXISTS interview_schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INT NOT NULL,
    employer_id INT NOT NULL,
    interview_date DATE NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    interview_mode TEXT NOT NULL CHECK (interview_mode IN ('Online', 'Phone', 'In-person')),
    meeting_details VARCHAR(500) NOT NULL,
    interview_notes TEXT NULL,
    interview_status TEXT NOT NULL DEFAULT 'Scheduled' CHECK (interview_status IN ('Scheduled', 'Completed', 'Cancelled', 'Rescheduled')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_interview_application FOREIGN KEY (application_id) REFERENCES applications(id) ON DELETE CASCADE,
    CONSTRAINT fk_interview_employer FOREIGN KEY (employer_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 16. Immutable snapshots of interview schedule changes
CREATE TABLE IF NOT EXISTS interview_schedule_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    interview_id BIGINT NOT NULL,
    actor_id INT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('scheduled', 'rescheduled', 'cancelled', 'completed', 'updated')),
    previous_date DATE NULL,
    previous_start_time TIME NULL,
    previous_end_time TIME NULL,
    previous_mode TEXT NULL CHECK (previous_mode IN ('Online', 'Phone', 'In-person')),
    previous_details VARCHAR(500) NULL,
    previous_status TEXT NULL CHECK (previous_status IN ('Scheduled', 'Completed', 'Cancelled', 'Rescheduled')),
    new_date DATE NULL,
    new_start_time TIME NULL,
    new_end_time TIME NULL,
    new_mode TEXT NULL CHECK (new_mode IN ('Online', 'Phone', 'In-person')),
    new_details VARCHAR(500) NULL,
    new_status TEXT NULL CHECK (new_status IN ('Scheduled', 'Completed', 'Cancelled', 'Rescheduled')),
    note VARCHAR(1000) NULL,
    changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_interview_history_interview FOREIGN KEY (interview_id) REFERENCES interview_schedules(id) ON DELETE CASCADE,
    CONSTRAINT fk_interview_history_actor FOREIGN KEY (actor_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 17. User-scoped in-app notices, one per schedule-history event
CREATE TABLE IF NOT EXISTS interview_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    history_event_id BIGINT NOT NULL,
    interview_id BIGINT NOT NULL,
    user_id INT NOT NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('scheduled', 'rescheduled', 'cancelled')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    read_at DATETIME NULL,
    CONSTRAINT fk_interview_notification_event FOREIGN KEY (history_event_id) REFERENCES interview_schedule_history(id) ON DELETE CASCADE,
    CONSTRAINT fk_interview_notification_interview FOREIGN KEY (interview_id) REFERENCES interview_schedules(id) ON DELETE CASCADE,
    CONSTRAINT fk_interview_notification_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE (history_event_id)
);

-- 18. Private admin job moderation state and notes
CREATE TABLE IF NOT EXISTS admin_job_moderation (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INT NOT NULL,
    last_admin_id INT NOT NULL,
    moderation_state TEXT NOT NULL DEFAULT 'clear' CHECK (moderation_state IN ('clear', 'flagged', 'reviewed')),
    private_notes TEXT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_admin_moderation_job FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE,
    CONSTRAINT fk_admin_moderation_admin FOREIGN KEY (last_admin_id) REFERENCES users(id) ON DELETE RESTRICT,
    UNIQUE (job_id)
);

-- 19. Append-only admin audit trail (no credentials or session data)
CREATE TABLE IF NOT EXISTS admin_audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_user_id INT NOT NULL,
    action_type VARCHAR(80) NOT NULL,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('user', 'job')),
    target_id INT NOT NULL,
    details VARCHAR(1000) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_admin_audit_actor FOREIGN KEY (admin_user_id) REFERENCES users(id) ON DELETE RESTRICT
);

-- 20. Per-user preferences for existing and application-status in-app notifications
CREATE TABLE IF NOT EXISTS user_notification_preferences (
    user_id INT PRIMARY KEY,
    job_alerts_enabled INTEGER NOT NULL DEFAULT 1,
    interview_updates_enabled INTEGER NOT NULL DEFAULT 1,
    application_updates_enabled INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_notification_preferences_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- 21. User-scoped notices for actual internal application status transitions
CREATE TABLE IF NOT EXISTS application_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    history_event_id BIGINT NOT NULL,
    user_id INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    read_at DATETIME NULL,
    CONSTRAINT fk_application_notification_history FOREIGN KEY (history_event_id) REFERENCES application_status_history(id) ON DELETE CASCADE,
    CONSTRAINT fk_application_notification_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE (history_event_id)
);

CREATE INDEX IF NOT EXISTS idx_user_email ON users (email);

CREATE INDEX IF NOT EXISTS idx_user_role ON users (role);

CREATE INDEX IF NOT EXISTS idx_interview_prep_updated ON interview_preparations (user_id, updated_at);

CREATE INDEX IF NOT EXISTS idx_job_title ON jobs (job_title);

CREATE INDEX IF NOT EXISTS idx_job_location ON jobs (location);

CREATE INDEX IF NOT EXISTS idx_job_active ON jobs (is_active);

CREATE INDEX IF NOT EXISTS idx_app_status ON applications (status);

CREATE INDEX IF NOT EXISTS idx_tracker_owner_status ON jobseeker_application_tracker (jobseeker_id, tracker_status);

CREATE INDEX IF NOT EXISTS idx_tracker_owner_date ON jobseeker_application_tracker (jobseeker_id, applied_date);

CREATE INDEX IF NOT EXISTS idx_status_history_owner_time ON application_status_history (jobseeker_id, changed_at);

CREATE INDEX IF NOT EXISTS idx_status_history_application ON application_status_history (application_type, application_id, changed_at);

CREATE INDEX IF NOT EXISTS idx_status_history_tracker ON application_status_history (application_type, tracker_id, changed_at);

CREATE INDEX IF NOT EXISTS idx_external_active_posted ON external_jobs (is_active, posted_date);

CREATE INDEX IF NOT EXISTS idx_external_location ON external_jobs (location);

CREATE INDEX IF NOT EXISTS idx_saved_search_due ON saved_job_searches (is_active, frequency, last_processed_at);

CREATE INDEX IF NOT EXISTS idx_saved_search_owner ON saved_job_searches (user_id, updated_at);

CREATE INDEX IF NOT EXISTS idx_alert_user_unread ON job_alert_notifications (user_id, read_at, created_at);

CREATE INDEX IF NOT EXISTS idx_employer_review_owner_bucket ON employer_applicant_reviews (employer_id, review_bucket, is_favorite);

CREATE INDEX IF NOT EXISTS idx_interview_employer_upcoming ON interview_schedules (employer_id, interview_status, interview_date, start_time);

CREATE INDEX IF NOT EXISTS idx_interview_application_date ON interview_schedules (application_id, interview_date);

CREATE INDEX IF NOT EXISTS idx_interview_history_time ON interview_schedule_history (interview_id, changed_at);

CREATE INDEX IF NOT EXISTS idx_interview_notification_user_unread ON interview_notifications (user_id, read_at, created_at);

CREATE INDEX IF NOT EXISTS idx_admin_moderation_state ON admin_job_moderation (moderation_state, updated_at);

CREATE INDEX IF NOT EXISTS idx_admin_audit_time ON admin_audit_logs (created_at, id);

CREATE INDEX IF NOT EXISTS idx_admin_audit_target ON admin_audit_logs (entity_type, target_id, created_at);

CREATE INDEX IF NOT EXISTS idx_admin_audit_action ON admin_audit_logs (action_type, created_at);

CREATE INDEX IF NOT EXISTS idx_application_notification_user_unread ON application_notifications (user_id, read_at, created_at);

CREATE TRIGGER IF NOT EXISTS trg_jobseeker_profiles_updated_at
AFTER UPDATE ON jobseeker_profiles
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE jobseeker_profiles SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_resumes_updated_at
AFTER UPDATE ON resumes
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE resumes SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_interview_preparations_updated_at
AFTER UPDATE ON interview_preparations
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE interview_preparations SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_jobseeker_application_tracker_updated_at
AFTER UPDATE ON jobseeker_application_tracker
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE jobseeker_application_tracker SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_external_jobs_updated_at
AFTER UPDATE ON external_jobs
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE external_jobs SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_saved_job_searches_updated_at
AFTER UPDATE ON saved_job_searches
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE saved_job_searches SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_employer_applicant_reviews_updated_at
AFTER UPDATE ON employer_applicant_reviews
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE employer_applicant_reviews SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_interview_schedules_updated_at
AFTER UPDATE ON interview_schedules
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE interview_schedules SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_admin_job_moderation_updated_at
AFTER UPDATE ON admin_job_moderation
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE admin_job_moderation SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;

CREATE TRIGGER IF NOT EXISTS trg_user_notification_preferences_updated_at
AFTER UPDATE ON user_notification_preferences
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE user_notification_preferences SET updated_at = CURRENT_TIMESTAMP WHERE rowid = NEW.rowid;
END;
