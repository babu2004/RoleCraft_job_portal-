from config import Config
from database import connect_db
from werkzeug.security import generate_password_hash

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
        conn = connect_db(Config.DATABASE_PATH, Config.DATABASE_TIMEOUT, Config.DATABASE_BUSY_TIMEOUT_MS)
        with conn.cursor() as cursor:
            # Check if admin email already exists
            cursor.execute("SELECT id, role FROM users WHERE email = ?;", (admin_email,))
            existing = cursor.fetchone()
            
            if existing:
                cursor.execute(
                    "UPDATE users SET name = ?, password = ?, role = 'admin', is_active = 1 WHERE email = ?;",
                    (admin_name, hashed_password, admin_email)
                )
                print(f"[OK] Admin account for '{admin_email}' updated successfully.")
            else:
                cursor.execute(
                    "INSERT INTO users (name, email, password, role, is_active) VALUES (?, ?, ?, 'admin', 1);",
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
