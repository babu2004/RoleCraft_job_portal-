import os
import pymysql
from werkzeug.security import generate_password_hash
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

DB_HOST = os.getenv('DB_HOST', '127.0.0.1')
DB_PORT = int(os.getenv('DB_PORT', 3306))
DB_USER = os.getenv('DB_USER', 'root')
DB_PASSWORD = os.getenv('DB_PASSWORD', '')
DB_NAME = os.getenv('DB_NAME', 'smart_job_portal')

def create_admin():
    """
    Setup script to create or reset the administrator account.
    Admin registration is not publicly accessible via the web UI.
    """
    print("=" * 60)
    print(" Smart Job Search and Recruitment Portal - Admin Setup")
    print("=" * 60)
    
    admin_name = input("Enter Admin Full Name [System Administrator]: ").strip() or "System Administrator"
    admin_email = input("Enter Admin Email [admin@smartjob.com]: ").strip() or "admin@smartjob.com"
    admin_password = input("Enter Admin Password [admin123]: ").strip() or "admin123"
    
    hashed_password = generate_password_hash(admin_password)
    
    try:
        conn = pymysql.connect(
            host=DB_HOST,
            port=DB_PORT,
            user=DB_USER,
            password=DB_PASSWORD,
            database=DB_NAME,
            charset='utf8mb4'
        )
        with conn.cursor() as cursor:
            # Check if admin email already exists
            cursor.execute("SELECT id, role FROM users WHERE email = %s;", (admin_email,))
            existing = cursor.fetchone()
            
            if existing:
                cursor.execute(
                    "UPDATE users SET name = %s, password = %s, role = 'admin', is_active = 1 WHERE email = %s;",
                    (admin_name, hashed_password, admin_email)
                )
                print(f"[OK] Admin account for '{admin_email}' updated successfully.")
            else:
                cursor.execute(
                    "INSERT INTO users (name, email, password, role, is_active) VALUES (%s, %s, %s, 'admin', 1);",
                    (admin_name, admin_email, hashed_password)
                )
                print(f"[OK] Admin account '{admin_email}' created successfully.")
            
            conn.commit()
        conn.close()
        print("Setup completed successfully! You can now log in with these credentials.")
        print("=" * 60)
    except Exception as e:
        print(f"[ERROR] Failed to create admin: {e}")

if __name__ == "__main__":
    create_admin()
