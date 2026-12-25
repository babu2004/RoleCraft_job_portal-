from config import Config
from database import connect_db

def view_data():
    conn = connect_db(Config.DATABASE_PATH, Config.DATABASE_TIMEOUT, Config.DATABASE_BUSY_TIMEOUT_MS)
    cursor = conn.cursor()

    tables = ['users', 'jobseeker_profiles', 'companies', 'jobs', 'applications']
    
    print("=" * 80)
    print("       SMART JOB PORTAL - SQLITE DATABASE RECORDS")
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
