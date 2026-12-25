# Smart Job Portal

A Flask job portal using Python's built-in SQLite database. It includes seeker, employer, and admin workflows, external public job feeds, resume tools, application tracking, interviews, notifications, and analytics.

## Requirements

- Python 3.10 or newer
- No MySQL/MariaDB server is required
- SQLite is included with Python

Install the project dependencies:

    python -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt

## Configure and initialize

The default SQLite file is instance\smart_job_portal.sqlite3. The application creates its parent directory and opens the file on first use. Set DATABASE_PATH to choose another file. DATABASE_TIMEOUT and DATABASE_BUSY_TIMEOUT_MS control lock waits.

Copy .env.example to .env if you want persistent local settings. .env is ignored by Git. Production must provide a randomly generated SECRET_KEY of at least 32 characters and set FLASK_ENV=production.

Apply the complete schema explicitly from the project root:

    python .\scripts\initialize_database.py

This script creates missing tables, indexes, and triggers and verifies schema integrity. It does not drop tables or reset existing data. Flask startup never applies schema changes.

For a specific file:

    python .\scripts\initialize_database.py --database "E:\data\smart_job_portal.sqlite3"

To initialize a dedicated test file through the guarded test configuration:

    $env:TEST_DATABASE_PATH = (Join-Path $PWD "instance\smart_job_portal_test.sqlite3")
    .\scripts\initialize_test_database.ps1

The test initializer refuses to use the configured application database.

### Existing MySQL data

The application no longer connects to MySQL. Existing MySQL databases and smart_job_portal_dump.sql are not modified or imported by this project. A new SQLite file starts empty; create an administrator with python .\create_admin.py and optionally add demo data with python .\seed_data.py. Copying old MySQL data requires a separate reviewed export, conversion, and import process. Do not point DATABASE_PATH at a MySQL data directory.

## Run the application

    python .\app.py

Open http://127.0.0.1:5000. The built-in development server runs with debug disabled. Use a production WSGI server for deployment.

Optional setup commands:

    python .\create_admin.py
    python .\seed_data.py
    python .\view_db.py

create_admin.py and seed_data.py use the configured SQLite file and require the schema to be initialized first.

## Tests

Tests create a new SQLite file under pytest's temporary directory for every test. They do not connect to the application database or any MySQL service.

    python -m pytest -q

TestConfig requires an explicit TEST_DATABASE_PATH and rejects a path equal to DATABASE_PATH. The pytest fixture sets this to its isolated temporary file. Tests can therefore run without MySQL credentials, a server, or a persistent test schema.

## Database design

schema.sql defines the complete 21-table SQLite schema. It includes users and profiles, companies/jobs/applications, resumes and interview prep, external job cache and sync state, saved searches and alerts, application tracking/history, interview schedules/history/notifications, employer review metadata, admin moderation/audit logs, and notification preferences. Foreign-key enforcement is enabled on every application connection. SQLite WAL mode and a configurable busy timeout support concurrent portal requests.

No schema migration is performed automatically when Flask starts. Back up an existing SQLite file before applying schema updates explicitly.

## External job listings and alerts

Jobicy and Remote OK are fetched from their public APIs without API keys or scraping. External posts are cached in SQLite and refreshed no more than once per hour. Provider failures leave the prior cache available.

Saved-search alerts are processed by a standalone command:

    python .\scripts\process_job_alerts.py

It uses the configured application database. It is safe to schedule with Windows Task Scheduler; set the project root as Start in and use the virtual-environment Python executable. Daily Task Scheduler runs are sufficient because the processor enforces each saved search's daily or weekly cadence. No background thread is started by Flask.

## Project files

- app.py — Flask routes and role-aware workflows
- database.py — SQLite connection lifecycle, row handling, and explicit schema initialization
- config.py — environment and isolated test configuration
- schema.sql — complete SQLite schema
- ats_checker.py, resume_builder.py, resume_optimizer.py, resume_pdf.py — resume tools
- job_recommendations.py, job_alerts.py, external_jobs.py — deterministic matching and public feed cache
- tests/ — isolated pytest regression and mocked integration tests
