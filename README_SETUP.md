# SMART JOB SEARCH AND RECRUITMENT PORTAL
## Quick Setup Guide for New Laptop

This package contains the complete academic project ready to run on any Windows laptop with Python and MySQL.

---

### Step 1: Install Python Dependencies
Open PowerShell or Command Prompt in this folder and run:
```powershell
python -m pip install -r requirements.txt
```

---

### Step 2: Set up MySQL Database
Make sure MySQL or XAMPP is running on the laptop.

1. Check your MySQL port in `.env` (default is standard MySQL port `3306` or XAMPP port `3307`).
2. Import the database and all pre-existing records by running:
```powershell
mysql -u root -p < smart_job_portal_dump.sql
```
*(If your root user has no password, you can run: `mysql -u root < smart_job_portal_dump.sql`)*

---

### Step 3: Run the Application
Start the Flask server:
```powershell
python app.py
```
Open your browser and navigate to:
**http://127.0.0.1:5000**

---

### Demo Accounts Ready to Use

| Role | Email | Password | Purpose |
| :--- | :--- | :--- | :--- |
| **Administrator** | `admin@smartjob.com` | `admin123` | Control panel, user management, moderation, audits |
| **Employer** | `hr@apexsoftware.com` | `password123` | Post jobs, evaluate applicants, update statuses |
| **Employer 2** | `v@gmail.com` | `password123` | Employer account created during testing |
| **Job Seeker** | `alex_seeker@example.com` | `password123` | Profile, uploaded PDF resume, application tracking |
| **Job Seeker 2** | `veera@gmail.com` | `password123` | Candidate account |

---

### Helpful Utility Commands
- **View all data stored in MySQL in terminal**: `python view_db.py`
- **Run the automated test suite (verifies all 6 flows)**: `python test_e2e.py`
- **Create or reset Administrator account**: `python create_admin.py`
- **Re-seed demo jobs/companies**: `python seed_data.py`

---

### Phase 1 Regression Tests (Isolated Database)

The pytest suite requires a dedicated schema. It refuses to run if `TEST_DB_NAME` is missing or matches `DB_NAME`. It connects only with the `TEST_DB_*` settings below; do not point these values at the demo or production database.

In one PowerShell session, set the test connection explicitly. Set the password in that session only; do not commit it:

```powershell
$env:TEST_DB_NAME = "smart_job_portal_test"
$env:TEST_DB_HOST = "127.0.0.1"
$env:TEST_DB_PORT = "3306"
$env:TEST_DB_USER = "root"
$env:TEST_DB_PASSWORD = "<local test-account password>"
$env:DB_NAME = "smart_job_portal"
```

Run the safe, repeatable initializer. It accepts only `smart_job_portal_test`, omits the two hard-coded database-selection statements from `schema.sql` without editing that file, imports the complete schema into the test database, then verifies the seven expected tables. MySQL prompts for the local account password; press Enter if it has none.

```powershell
.\scripts\initialize_test_database.ps1
```

Install the declared project dependencies in your local virtual environment, then run the suite:

```powershell
python -m pip install -r requirements.txt
pytest -q
```

Each test creates uniquely named records and removes its `phase1-test-*` users during teardown. Resume files are written only to pytest's temporary directory. Configuration rejection tests run in subprocesses and do not connect to MySQL.

### External Job Feed Tables

The public Jobicy and Remote OK feeds are cached in separate `external_jobs` and `external_job_sync` tables. Existing local `jobs` rows are not modified. On an existing installation, re-run the idempotent schema file against the application database to add the tables:

```powershell
mysql -u root -p < schema.sql
```

The application requests each provider at most once per hour and continues showing cached records if a provider is unavailable. External listings link directly to their source; Jobicy and Remote OK are attributed on the listing cards.
