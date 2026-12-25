-- ==============================================================
-- Smart Job Search and Recruitment Portal - Database Schema
-- Database Name: smart_job_portal
-- Technology: MySQL 8.0 / MariaDB with utf8mb4 encoding
-- ==============================================================

CREATE DATABASE IF NOT EXISTS smart_job_portal CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE smart_job_portal;

-- 1. Users table (Central authentication table)
CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(150) NOT NULL UNIQUE,
    password VARCHAR(255) NOT NULL,
    role ENUM('job_seeker', 'employer', 'admin') NOT NULL,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_user_email (email),
    INDEX idx_user_role (role)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Job Seeker Profiles table
CREATE TABLE IF NOT EXISTS jobseeker_profiles (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    phone VARCHAR(25) NULL,
    education VARCHAR(255) NULL,
    skills TEXT NULL,
    experience TEXT NULL,
    resume_path VARCHAR(255) NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_profile_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE KEY uq_profile_user (user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Companies table
CREATE TABLE IF NOT EXISTS companies (
    id INT AUTO_INCREMENT PRIMARY KEY,
    employer_id INT NOT NULL,
    company_name VARCHAR(150) NOT NULL,
    description TEXT NULL,
    industry VARCHAR(100) NULL,
    location VARCHAR(150) NULL,
    website VARCHAR(200) NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_company_employer FOREIGN KEY (employer_id) REFERENCES users(id) ON DELETE CASCADE,
    UNIQUE KEY uq_company_employer (employer_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Jobs table
CREATE TABLE IF NOT EXISTS jobs (
    id INT AUTO_INCREMENT PRIMARY KEY,
    company_id INT NOT NULL,
    job_title VARCHAR(150) NOT NULL,
    job_description TEXT NOT NULL,
    required_skills TEXT NOT NULL,
    location VARCHAR(150) NOT NULL,
    salary VARCHAR(100) NULL,
    qualification VARCHAR(150) NULL,
    employment_type ENUM('Full Time', 'Part Time', 'Internship') NOT NULL DEFAULT 'Full Time',
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    posted_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_job_company FOREIGN KEY (company_id) REFERENCES companies(id) ON DELETE CASCADE,
    INDEX idx_job_title (job_title),
    INDEX idx_job_location (location),
    INDEX idx_job_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Applications table (with unique constraint on job_id and jobseeker_id)
CREATE TABLE IF NOT EXISTS applications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    job_id INT NOT NULL,
    jobseeker_id INT NOT NULL,
    resume_path VARCHAR(255) NULL,
    status ENUM('Pending', 'Shortlisted', 'Rejected', 'Selected') NOT NULL DEFAULT 'Pending',
    applied_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_app_job FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE,
    CONSTRAINT fk_app_jobseeker FOREIGN KEY (jobseeker_id) REFERENCES users(id) ON DELETE CASCADE,
    CONSTRAINT uq_job_jobseeker UNIQUE (job_id, jobseeker_id),
    INDEX idx_app_status (status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. External public job listings (kept separate from employer-created jobs)
CREATE TABLE IF NOT EXISTS external_jobs (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    source VARCHAR(30) NOT NULL,
    external_id VARCHAR(160) NOT NULL,
    job_title VARCHAR(150) NOT NULL,
    company_name VARCHAR(150) NOT NULL,
    job_description LONGTEXT NULL,
    required_skills TEXT NULL,
    location VARCHAR(255) NOT NULL DEFAULT 'Remote',
    remote_details VARCHAR(255) NULL,
    salary VARCHAR(100) NULL,
    qualification VARCHAR(150) NULL,
    employment_type VARCHAR(50) NOT NULL DEFAULT 'Remote',
    original_url VARCHAR(500) NOT NULL,
    posted_date DATETIME NULL,
    expires_at DATETIME NULL,
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    last_seen_at DATETIME NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_external_source_job (source, external_id),
    INDEX idx_external_active_posted (is_active, posted_date),
    INDEX idx_external_location (location)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 7. Shared hourly refresh lease and last successful sync timestamp
CREATE TABLE IF NOT EXISTS external_job_sync (
    provider VARCHAR(30) PRIMARY KEY,
    last_attempt DATETIME NULL,
    last_success DATETIME NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
