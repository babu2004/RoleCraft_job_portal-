# Smart Job Portal
### Full-Stack Recruitment Platform with AI-Assisted Career Tools

Smart Job Portal is a Flask-based recruitment platform that brings job discovery, candidate applications, employer hiring workflows, and administrator moderation into one application. It uses SQLite for local persistence and includes career-support features such as resume analysis, resume building, interview preparation, and job recommendations.

> **Local development project:** this README describes a Windows PowerShell setup. For additional setup notes and database guidance, see [`README_SETUP.md`](README_SETUP.md).

---

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [Technology Stack](#technology-stack)
- [Project Structure](#project-structure)
- [Quick Start--Windows](#quick-start--windows)
- [Using the Portal](#using-the-portal)
- [External Job Feeds and Alerts](#external-job-feeds-and-alerts)
- [Database](#database)
- [Tests](#tests)
- [Security Notes](#security-notes)
- [Troubleshooting](#troubleshooting)

---

## Features

### Job Seeker
- Register, sign in, and maintain a candidate profile.
- Browse and filter job listings.
- Discover external listings from public Jobicy and Remote OK feeds.
- Apply to jobs and track application progress.
- View application status history and timeline.
- Save searches and configure job alerts.
- Receive notifications and explore personalized job recommendations.
- Use resume tools:
  - ATS-style resume checking
  - Resume creation and PDF export
  - Job-specific resume optimization
- Prepare for interviews with interview-preparation tools.
- View application and career activity analytics.

### Employer
- Maintain a company profile and manage job postings.
- Review applicants for posted jobs.
- Shortlist candidates, update application statuses, and add review notes.
- Schedule, reschedule, cancel, or complete interviews.
- View relevant application and interview notifications.

### Administrator
- Access the platform control center.
- Manage users, including suspension controls.
- Moderate job listings.
- Review administrative audit logs.

---

## Architecture

```mermaid
flowchart TD
    Browser["Web Browser"]
    Flask["Flask Application and Role-Based Routes"]
    Career["Career Tools and Job Matching"]
    Feeds["Jobicy / Remote OK Public Feeds"]
    DB[("SQLite Database")]
    Files["Local Resume / PDF Files"]
    Seeker["Job Seeker Workspace"]
    Employer["Employer Workspace"]
    Admin["Admin Control Center"]

    Browser --> Flask
    Flask --> Seeker
    Flask --> Employer
    Flask --> Admin
    Flask --> Career
    Flask <--> DB
    Flask --> Files
    Flask <--> Feeds
```

## Technology Stack

| Layer | Technology |
|---|---|
| Backend | Python, Flask |
| Database | SQLite (`sqlite3`) |
| Frontend | HTML, CSS, JavaScript, Jinja templates |
| Resume / PDF tools | Python-based resume utilities and PDF generation |
| Job feed integrations | Jobicy API, Remote OK public feed |
| Testing | Pytest |

---

## Project Structure

```text
smart_job_portal/
├── app.py
├── config.py
├── database.py
├── schema.sql
├── create_admin.py
├── seed_data.py
├── ats_checker.py
├── resume_builder.py
├── resume_optimizer.py
├── resume_pdf.py
├── job_recommendations.py
├── job_alerts.py
├── external_jobs.py
├── scripts/
│   ├── initialize_database.py
│   ├── initialize_test_database.ps1
│   └── process_job_alerts.py
├── templates/
├── static/
├── tests/
├── requirements.txt
├── README.md
└── README_SETUP.md
```

*Directory and file names may evolve as the project changes.*

---

## Quick Start--Windows

### Prerequisites

- Windows 10/11
- Python 3.10 or newer
- Git
- PowerShell

### 1. Clone the repository

```powershell
git clone <YOUR_REPOSITORY_URL>
cd smart_job_portal
```

Replace `<YOUR_REPOSITORY_URL>` with your GitHub repository URL.

### 2. Create and activate a virtual environment

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks activation, run this for the current terminal session and activate again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
python -m pip install -r .\requirements.txt
```

### 4. Initialize the SQLite database

```powershell
python .\scripts\initialize_database.py
```

The initializer creates the required schema and checks its integrity. It does not drop tables or reset existing records.

### 5. Create an administrator account

```powershell
python .\create_admin.py
```

Follow the prompts and set your own administrator credentials.

### 6. Start the application

```powershell
python .\app.py
```

Open the portal in your browser:

**http://127.0.0.1:5000**

Stop the development server with `Ctrl+C`.

For more configuration details, safe test database instructions, and troubleshooting, see [`README_SETUP.md`](README_SETUP.md).

---

## Using the Portal

1. Register a Job Seeker or Employer account from the portal.
2. Sign in and complete the profile appropriate to the account role.
3. Job Seekers can browse listings, apply, manage saved searches, and use resume/interview tools.
4. Employers can create job listings and manage applicants from their dashboard.
5. Administrators can moderate accounts and listings from the admin workspace.

The administrator account is created through the command-line setup script rather than public registration.

---

## External Job Feeds and Alerts

The portal can retrieve external job listings from public Jobicy and Remote OK feeds. External results are cached locally; provider failures can leave the previously cached listings available.

Saved-search alerts can be processed separately:

```powershell
python .\scripts\process_job_alerts.py
```

This command uses the configured application database. It can be scheduled with Windows Task Scheduler for periodic processing. See `README_SETUP.md` for alert cadence and scheduling notes.

---

## Database

The application uses SQLite and Python's built-in `sqlite3` module. A local database is configured at:

```text
instance\smart_job_portal.sqlite3
```

Schema initialization is explicit; the Flask app does not automatically apply schema changes at startup. Back up the SQLite database before applying schema updates.

The project no longer requires a MySQL server for its local setup. Existing MySQL data is not automatically imported into SQLite.

---

## Tests

Run the test suite from the project root:

```powershell
python -m pytest -q
```

Tests are configured to use isolated temporary SQLite databases rather than the application database. The project has previously reported **43 passing tests**; rerun the suite on your current checkout to confirm its present status.

---

## Security Notes

- Use a strong, unique administrator password.
- Keep `.env`, local database files, uploaded resumes, and other private runtime data out of public Git repositories.
- Do not commit credentials, personal candidate data, or database dumps.
- Use a production WSGI server and secure configuration for deployment; Flask's local development server is intended for development only.
- Review file upload validation and authorization settings before exposing the application publicly.

---

## Troubleshooting

| Issue | Suggested action |
|---|---|
| `py` command not found | Install Python with the Python Launcher, or use `python` instead of `py`. |
| Virtual environment activation is blocked | Run the process-scoped PowerShell execution policy command shown above. |
| Portal opens but database tables are missing | Run `python .\scripts\initialize_database.py` from the project root. |
| Dependency installation fails | Check internet/proxy connectivity and retry `python -m pip install -r .\requirements.txt`. |
| Port 5000 is already in use | Stop the other process using the port or configure the application to use another port. |
| Job alerts are not processed | Run `python .\scripts\process_job_alerts.py` manually and verify it uses the expected database configuration. |

---

## Documentation

- [Detailed Windows Setup and Database Guide](README_SETUP.md)

