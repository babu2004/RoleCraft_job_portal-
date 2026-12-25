import os
import pymysql
from werkzeug.security import generate_password_hash
from dotenv import load_dotenv

load_dotenv()

DB_HOST = os.getenv('DB_HOST', '127.0.0.1')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'smart_job_portal')

def seed_demo_data():
    conn = pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        charset='utf8mb4',
        autocommit=False
    )
    cursor = conn.cursor()

    try:
        pw_hash = generate_password_hash('password123')

        # 1. Seed Employers
        employers = [
            ('Apex Software Innovations', 'hr@apexsoftware.com', 'Apex Software Innovations', 
             'Apex is a next-generation software development company specializing in scalable enterprise cloud applications.', 
             'Information Technology', 'Bangalore, India', 'https://apexsoftware.example.com'),
            ('BioHealth Informatics', 'careers@biohealth.org', 'BioHealth Informatics', 
             'Pioneering digital healthcare systems, medical analytics, and patient portal engineering.', 
             'Healthcare & Biotech', 'Hyderabad, India', 'https://biohealth.example.org'),
            ('FinVantage Financial', 'talent@finvantage.com', 'FinVantage Financial Solutions', 
             'Leading fintech innovator creating next-generation automated banking and credit risk analytics solutions.', 
             'Banking & Financial Services', 'Mumbai, India', 'https://finvantage.example.com')
        ]

        employer_company_map = {}
        for name, email, cname, desc, ind, loc, web in employers:
            cursor.execute("SELECT id FROM users WHERE email = %s;", (email,))
            u = cursor.fetchone()
            if not u:
                cursor.execute(
                    "INSERT INTO users (name, email, password, role, is_active) VALUES (%s, %s, %s, 'employer', 1);",
                    (name, email, pw_hash)
                )
                uid = cursor.lastrowid
                cursor.execute(
                    "INSERT INTO companies (employer_id, company_name, description, industry, location, website) VALUES (%s, %s, %s, %s, %s, %s);",
                    (uid, cname, desc, ind, loc, web)
                )
                cid = cursor.lastrowid
                employer_company_map[cname] = cid
            else:
                cursor.execute("SELECT id FROM companies WHERE employer_id = %s;", (u[0],))
                cid = cursor.fetchone()[0]
                employer_company_map[cname] = cid

        # 2. Seed Jobs
        jobs_data = [
            ('Apex Software Innovations', 'Full Stack Python Developer', 
             'We are seeking an enthusiastic Full Stack Developer skilled in Python, Flask, and relational databases. You will develop modern web interfaces, integrate RESTful APIs, and contribute to database schema optimizations.',
             'Python, Flask, MySQL, JavaScript, HTML5, Bootstrap', 'Bangalore / Hybrid', '₹8,00,000 - ₹12,00,000 PA', 'B.E. / B.Tech in CSE / IT', 'Full Time'),
            ('Apex Software Innovations', 'Cloud Infrastructure Intern', 
             'An exciting 6-month internship for pre-final and final year computer science students to work with Docker containers, Linux servers, and CI/CD pipelines.',
             'Linux, Docker, Python scripting, Git, Networking', 'Bangalore / Onsite', '₹25,000 / month Stipend', 'Final Year Student (B.Tech / MCA)', 'Internship'),
            ('BioHealth Informatics', 'Database Administrator & SQL Analyst', 
             'Responsible for maintaining data integrity, tuning complex SQL queries, and designing relational schemas for patient record management systems.',
             'MySQL, Database Normalization, Query Optimization, Python', 'Hyderabad / Hybrid', '₹6,50,000 - ₹9,50,000 PA', 'Bachelor’s Degree in Science or Engineering', 'Full Time'),
            ('FinVantage Financial', 'Frontend Web Designer & UI/UX Specialist', 
             'Join our client-facing products team to design intuitive responsive layouts, dashboards, and design systems with modern CSS and vanilla JavaScript.',
             'HTML5, CSS3, Bootstrap 5, JavaScript, Figma', 'Mumbai / Remote', '₹7,00,000 - ₹10,00,000 PA', 'Any Graduate with UI Portfolio', 'Full Time')
        ]

        for cname, title, desc, skills, loc, sal, qual, emp_type in jobs_data:
            cid = employer_company_map.get(cname)
            if cid:
                cursor.execute("SELECT id FROM jobs WHERE company_id = %s AND job_title = %s;", (cid, title))
                if not cursor.fetchone():
                    cursor.execute("""
                        INSERT INTO jobs (company_id, job_title, job_description, required_skills, location, salary, qualification, employment_type, is_active)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1);
                    """, (cid, title, desc, skills, loc, sal, qual, emp_type))

        conn.commit()
        print("[OK] Demo seed data initialized successfully!")
    except Exception as e:
        conn.rollback()
        print(f"[ERROR] Seeding failed: {e}")
    finally:
        conn.close()

if __name__ == '__main__':
    seed_demo_data()
