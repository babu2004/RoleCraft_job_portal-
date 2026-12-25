# SMART JOB SEARCH AND RECRUITMENT PORTAL
## Complete Academic Project Documentation & Technical Report

---

### 1. Project Overview
The **Smart Job Search and Recruitment Portal** is a web-based recruitment management platform engineered using Python Flask, SQLite, and modern front-end technologies (HTML5, CSS3, Bootstrap 5, and vanilla JavaScript). The platform bridges the communication and coordination gap between job seekers seeking career opportunities and employers searching for qualified candidates, overseen by an authorized system administrator.

Designed specifically as an academic-grade full-stack project, the system adheres strictly to clean architectural principles, role-based access control (RBAC), database normalization, parameterized SQL queries, secure password hashing, and server-side file verification.

---

### 2. Problem Statement
In traditional and uncoordinated recruitment setups:
1. **Scattered Applications**: Job seekers frequently send applications through unstructured email threads, leading to lost resumes and lack of visibility.
2. **Duplicate Submissions**: Candidates accidentally apply multiple times to the same role, cluttering recruiters' databases and skewing statistics.
3. **No Real-Time Status Tracking**: Applicants are left uninformed regarding whether their applications are under review, shortlisted, or rejected.
4. **Unregulated Postings**: Fraudulent or outdated job listings persist without centralized moderation.
5. **Over-Engineered Alternatives**: Commercial enterprise enterprise-scale ATS (Applicant Tracking Systems) are bloated with microservices, third-party trackers, and payment gateways that are unsuitable for academic evaluation.

---

### 3. Objectives
- **Centralized Job Search Engine**: Enable candidates to filter and search active job listings based on title, keywords, location, and employment type.
- **One-Click Application with Duplicate Prevention**: Ensure candidates can apply once per job posting via database-level unique constraints.
- **Role-Based Workspaces**: Provide tailored, secure dashboards for Job Seekers, Employers, and Platform Administrators.
- **Dynamic Application Workflow**: Allow employers to update candidate statuses (`Pending`, `Shortlisted`, `Rejected`, `Selected`) with instantaneous candidate visibility.
- **Robust Security & Data Integrity**: Protect sensitive credentials using Werkzeug cryptographic hashing (`scrypt`/`pbkdf2`), parameterized SQL queries to prevent SQL Injection, and authenticated resume downloads.

---

### 4. Scope
#### In-Scope:
- User registration and authentication for Job Seekers and Employers.
- CLI-governed setup script for Administrator creation (no public admin registration).
- Candidate profile management with education, skills, experience, and PDF resume upload.
- Employer company profile management with industry, website, and description.
- Job posting, editing, reversible closure, and applicant counting.
- Applicant evaluation and status progression by employers.
- Admin dashboard displaying platform-wide counts, reversible user suspension, job moderation, and application audits.
- Custom error pages (`403 Forbidden`, `404 Not Found`, `500 Internal Server Error`).

#### Out-of-Scope (Deliberate Architectural Decisions):
- Third-party social logins (OAuth) and complex microservices.
- Payment processing or subscription billing gateways.
- AI resume parsing or automated bot screening.

---

### 5. Existing vs. Proposed System

| Feature / Dimension | Existing Manual / Generic Systems | Proposed Smart Job Portal |
| :--- | :--- | :--- |
| **Application Submission** | Manual email attachments, no receipt validation | Standardized form with PDF validation and immediate database persistence |
| **Duplicate Prevention** | Manual recruiter filtering; error-prone | Database-enforced UNIQUE constraint on `(job_id, jobseeker_id)` |
| **Status Feedback** | Little to no feedback; ghosting is common | Live color-coded status badges: Amber (Pending), Teal (Shortlisted), Red (Rejected), Green (Selected) |
| **Role Authorization** | Unprotected endpoints or front-end hiding | Python decorators (`@role_required`) and server-side entity ownership checks |
| **Administrative Control**| Fragmented database access | Centralized Admin Control Panel for user moderation and listing cleanup |

---

### 6. Hardware and Software Requirements

#### Hardware Requirements:
- **Processor**: Dual-Core x86/x64 processor (Intel Core i3/i5/i7 or AMD Ryzen equivalent).
- **RAM**: Minimum 4 GB RAM (8 GB recommended).
- **Storage**: Minimum 500 MB free hard drive space for runtime files, uploads, and the local SQLite database.

#### Software Requirements:
- **Operating System**: Microsoft Windows 10 / 11 (64-bit).
- **Runtime Environment**: Python 3.10+ (Tested on Python 3.11.5).
- **Database**: SQLite, included with Python; no separate database server is required.
- **Web Browser**: Google Chrome, Mozilla Firefox, Microsoft Edge, or Safari.

---

### 7. Technology Stack

- **Backend Framework**: Python Flask 3.1.3 (WSGI micro-framework).
- **Database Driver**: Python standard-library `sqlite3` module.
- **Database Engine**: SQLite file database with foreign-key enforcement and WAL mode.
- **Security & Hashing**: Werkzeug 3.1.9 (`generate_password_hash`, `check_password_hash`, `secure_filename`).
- **Configuration Management**: `python-dotenv` 1.0.1 (environment variable isolation).
- **Frontend Presentation**: HTML5, CSS3, Bootstrap 5.3.3, Bootstrap Icons 1.11.3, Jinja2 Templates.
- **Client Scripting**: Vanilla ECMAScript (JavaScript ES6).

---

### 8. System Architecture
The application implements the classic **Model-View-Controller (MVC)** architectural pattern:

```mermaid
flowchart TD
    Client["Client Browser (HTML5 / Bootstrap 5 / Vanilla JS)"]
    Controller["Flask Controller & Routes (app.py)"]
    AuthDecorator["RBAC Decorator (@role_required)"]
    DBLayer["Parameterized Database Layer (database.py)"]
    SQLiteDB[("SQLite Database File")]
    FileSystem["Secure File Storage (uploads/resumes/)"]

    Client -->|HTTP GET/POST Requests| Controller
    Controller -->|Session / Role Validation| AuthDecorator
    AuthDecorator -->|Authorized Execution| Controller
    Controller -->|Parameterized SQL Queries| DBLayer
    DBLayer -->|CRUD Operations| SQLiteDB
    Controller -->|Validated PDF Writes / Reads| FileSystem
    Controller -->|Rendered Jinja2 Templates| Client
```

---

### 9. Database Schema & Tables

The SQLite schema defines 21 tables for account/profile, jobs and applications, resume tools, external job cache, alerts, application history, interviews, moderation, audit, and notification preferences. The following ER diagram focuses on the core account/job/application relationships:

```mermaid
erDiagram
    USERS ||--o| JOBSEEKER_PROFILES : "has one"
    USERS ||--o| COMPANIES : "owns"
    USERS ||--o{ APPLICATIONS : "submits"
    COMPANIES ||--o{ JOBS : "publishes"
    JOBS ||--o{ APPLICATIONS : "receives"

    USERS {
        int id PK
        varchar name
        varchar email UK
        varchar password
        enum role "job_seeker, employer, admin"
        tinyint is_active
        timestamp created_at
    }

    JOBSEEKER_PROFILES {
        int id PK
        int user_id FK, UK
        varchar phone
        varchar education
        text skills
        text experience
        varchar resume_path
        timestamp updated_at
    }

    COMPANIES {
        int id PK
        int employer_id FK, UK
        varchar company_name
        text description
        varchar industry
        varchar location
        varchar website
        timestamp created_at
    }

    JOBS {
        int id PK
        int company_id FK
        varchar job_title
        text job_description
        text required_skills
        varchar location
        varchar salary
        varchar qualification
        enum employment_type "Full Time, Part Time, Internship"
        tinyint is_active
        timestamp posted_date
    }

    APPLICATIONS {
        int id PK
        int job_id FK
        int jobseeker_id FK
        varchar resume_path
        enum status "Pending, Shortlisted, Rejected, Selected"
        timestamp applied_date
    }
```

---

### 10. Data Flow Diagrams (DFD)

#### DFD Level 0 (Context Diagram):
```mermaid
flowchart LR
    JS[Job Seeker] -->|Register / Profile / Apply| Portal((Smart Job Search Portal))
    Portal -->|Status Updates / Job Listings| JS
    EMP[Employer] -->|Post Jobs / Update Status| Portal
    Portal -->|Applications & Resumes| EMP
    ADM[Administrator] -->|Moderate Jobs & Users| Portal
    Portal -->|System Metrics & Audits| ADM
```

#### DFD Level 1 (Decomposition Diagram):
```mermaid
flowchart TD
    User([User]) -->|Credentials| P1[1.0 Authentication & Session Management]
    P1 -->|Session Token & Role| User
    
    JS([Job Seeker]) -->|Profile & Resume PDF| P2[2.0 Profile & Document Management]
    P2 -->|Save Profile| D2[(jobseeker_profiles)]
    
    EMP([Employer]) -->|Job Specifications| P3[3.0 Job Posting Management]
    P3 -->|Store Job| D4[(jobs)]
    
    JS -->|Apply Request| P4[4.0 Application Processing Engine]
    P4 -->|Verify Unique Constraint| D5[(applications)]
    
    EMP -->|Update Status| P5[5.0 Candidate Evaluation]
    P5 -->|Set Status| D5
    
    ADM([Administrator]) -->|Manage Records| P6[6.0 Administrative Oversight]
    P6 -->|Suspend / Reactivate| D1[(users)]
    P6 -->|Close / Reactivate| D4
```

---

### 11. Use Case Diagram
```mermaid
flowchart LR
    subgraph JobSeekerActions ["Job Seeker"]
        UC1["Register / Login"]
        UC2["Manage Profile & Upload Resume"]
        UC3["Search & Filter Jobs"]
        UC4["Apply to Job (Once)"]
        UC5["Track Application Status"]
    end

    subgraph EmployerActions ["Employer"]
        UC6["Register / Login"]
        UC7["Manage Company Profile"]
        UC8["Post / Edit / Delete Jobs"]
        UC9["View Applicants per Job"]
        UC10["Download Candidate PDF Resume"]
        UC11["Update Application Status"]
    end

    subgraph AdminActions ["Administrator"]
        UC12["Login (Pre-seeded / Script)"]
        UC13["View Platform Analytics Cards"]
        UC14["Suspend / Reactivate Users"]
        UC15["Remove Inappropriate Jobs"]
        UC16["Audit All Platform Applications"]
    end
```

---

### 12. Verification and Test Cases

The platform includes an automated end-to-end test suite (`test_e2e.py`) verifying all scenarios:

| Test Case ID | Test Scenario | Input Data | Expected Output | Actual Result | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **TC-01** | Public Homepage Rendering | `GET /` | HTTP 200, Hero section, recent jobs | Displayed active jobs and search | **PASS** |
| **TC-02** | Job Search & Filter | `GET /jobs?keyword=Python` | Filtered list matching "Python" | Returned Python postings | **PASS** |
| **TC-03** | Employer Registration | Valid employer credentials | User & Company records initialized | Redirect to login with success | **PASS** |
| **TC-04** | Job Posting Creation | Title, Type, Skills, Description | New job saved with `is_active=1` | Listing visible in search & dashboard | **PASS** |
| **TC-05** | Job Seeker Profile & PDF Upload | Form data + `.pdf` file | `uploads/resumes/` stores file | Profile completion calculated | **PASS** |
| **TC-06** | Job Application Submission | `POST /jobseeker/apply/<id>` | Application row created with status `Pending` | Saved and redirected to tracking | **PASS** |
| **TC-07** | Duplicate Application Prevention | Second apply attempt on same job | Flash message warning duplicate | Blocked by UNIQUE constraint | **PASS** |
| **TC-08** | Status Change by Employer | Update status to `Shortlisted` | Database updated to `Shortlisted` | Flash confirmed, status updated | **PASS** |
| **TC-09** | Live Status View by Seeker | `GET /jobseeker/applications` | Status badge reflects `Shortlisted` | Displayed teal Shortlisted badge | **PASS** |
| **TC-10** | Admin Dashboard & Moderation | Admin session inspection | Accurate metric counts; toggle user | Users/Jobs managed successfully | **PASS** |

---

### 13. Step-by-Step Windows Setup Guide

#### Prerequisites:
1. Ensure Python 3.10+ is installed on your Windows machine.
2. No database server is required; Python includes SQLite.

#### Step 1: Clone or Navigate to the Workspace
Open PowerShell or Command Prompt:
```powershell
cd "d:\workout\smart job"
```

#### Step 2: Set up Virtual Environment (Optional but Recommended)
```powershell
python -m venv venv
.\venv\Scripts\activate
```

#### Step 3: Install Required Dependencies
```powershell
python -m pip install -r requirements.txt
```

#### Step 4: Configure and Initialize SQLite
1. Optionally copy `.env.example` to `.env` and set `DATABASE_PATH` to a local SQLite file path.
2. Apply the complete schema explicitly from the project root:
   ```powershell
   python .\scripts\initialize_database.py
   ```
   Flask does not initialize or migrate schema at startup. Existing MySQL files and the legacy SQL dump are not modified or imported; migrating old MySQL records requires a separate conversion process.

#### Step 5: Create Administrator Account
Run the interactive admin creation CLI:
```powershell
python create_admin.py
```
*Default admin credentials: `admin@smartjob.com` / `admin123`.*

#### Step 6: Populate Realistic Demo Data (Optional for Demo)
```powershell
python seed_data.py
```

#### Step 7: Run the Application
```powershell
python app.py
```
Open your browser and navigate to: **`http://127.0.0.1:5000`**

---

### 14. Conclusion & Future Enhancements

#### Conclusion:
The **Smart Job Search and Recruitment Portal** demonstrates the successful implementation of an academic web application using Flask, SQLite, and modern front-end technologies. The system uses parameterized queries, prevents duplicate applications, and delivers role-tailored dashboards.

#### Future Enhancements:
1. **Automated Email Notifications**: Integrating SMTP to dispatch notification emails when application statuses are updated.
2. **Interview Scheduling Module**: Allowing employers to attach meeting links and calendar invites for shortlisted candidates.
3. **Advanced Resume Keyword Highlighting**: Visually highlighting matching candidate skills on the employer applicant review page.
