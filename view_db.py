import os
import pymysql
from dotenv import load_dotenv

load_dotenv()

def view_data():
    conn = pymysql.connect(
        host=os.getenv('DB_HOST', '127.0.0.1'),
        port=int(os.getenv('DB_PORT', 3307)),
        user=os.getenv('DB_USER', 'root'),
        password=os.getenv('DB_PASSWORD', ''),
        database=os.getenv('DB_NAME', 'smart_job_portal'),
        charset='utf8mb4',
        cursorclass=pymysql.cursors.DictCursor
    )
    cursor = conn.cursor()

    tables = ['users', 'jobseeker_profiles', 'companies', 'jobs', 'applications']
    
    print("=" * 80)
    print("       SMART JOB PORTAL - LIVE DATABASE RECORDS (smart_job_portal)")
    print("=" * 80)

    for table in tables:
        cursor.execute(f"SELECT * FROM {table};")
        rows = cursor.fetchall()
        print(f"\nTABLE: {table.upper()} (Total Records: {len(rows)})")
        print("-" * 80)
        if not rows:
            print("  (Empty table)")
        else:
            for r in rows:
                # Truncate hashed passwords for neat terminal output
                if 'password' in r:
                    r['password'] = r['password'][:25] + '...'
                print(" ", r)

    conn.close()
    print("\n" + "=" * 80)

if __name__ == '__main__':
    view_data()
