import io
import os


def register(client, token_for, email, name, role):
    token = token_for(client, '/register')
    return client.post('/register', data={
        'name': name, 'email': email, 'role': role,
        'password': 'password123', 'confirm_password': 'password123',
        'csrf_token': token,
    })


def insert_job(connection, company_id, title):
    with connection.cursor() as cursor:
        cursor.execute("""
            INSERT INTO jobs (company_id, job_title, job_description, required_skills, location,
                              salary, qualification, employment_type, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'Full Time', 1)
        """, (company_id, title, 'Test position for regression coverage', 'Python, Flask', 'Remote', '', ''))
        job_id = cursor.lastrowid
    connection.commit()
    return job_id


def test_job_seeker_registration_login_profile_application_and_status(
    client, test_db, unique_email, make_user, login, token_for
):
    employer_id = make_user(test_db, 'Test Employer', 'phase1-test-job-owner@example.test', 'employer')
    with test_db.cursor() as cursor:
        cursor.execute('SELECT id FROM companies WHERE employer_id = ?', (employer_id,))
        company_id = cursor.fetchone()['id']
    job_id = insert_job(test_db, company_id, 'Phase One Seeker Flow Role')

    response = register(client, token_for, unique_email, 'Phase One Seeker', 'job_seeker')
    assert response.status_code == 302
    with test_db.cursor() as cursor:
        cursor.execute('SELECT id FROM users WHERE email = ?', (unique_email,))
        registered_id = cursor.fetchone()['id']
        cursor.execute('SELECT id FROM jobseeker_profiles WHERE user_id = ?', (registered_id,))
        assert cursor.fetchone() is not None
    response = login(client, unique_email)
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/jobseeker/dashboard')

    token = token_for(client, '/jobseeker/profile')
    response = client.post('/jobseeker/profile', data={
        'name': 'Phase One Seeker', 'phone': '555-0100', 'education': 'BSc',
        'skills': 'Python, Flask', 'experience': '2 years',
        'resume': (io.BytesIO(b'%PDF-1.4\nresume\n%%EOF'), 'candidate.pdf'),
        'csrf_token': token,
    }, content_type='multipart/form-data')
    assert response.status_code == 302

    token = token_for(client, f'/job/{job_id}')
    response = client.post(f'/jobseeker/apply/{job_id}', data={'csrf_token': token})
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/jobseeker/applications')
    test_db.commit()
    with test_db.cursor() as cursor:
        cursor.execute(
            'SELECT id, status FROM applications WHERE job_id = ? AND jobseeker_id = ?',
            (job_id, registered_id),
        )
        application = cursor.fetchone()
        assert application['status'] == 'Pending'
        cursor.execute("UPDATE applications SET status = 'Shortlisted' WHERE id = ?", (application['id'],))
    test_db.commit()
    response = client.get('/jobseeker/applications')
    assert response.status_code == 200
    assert b'Shortlisted' in response.data


def test_employer_registration_post_applicant_status_and_resume_access(
    client, test_db, unique_email, make_user, login, token_for
):
    response = register(client, token_for, unique_email, 'Phase One Employer', 'employer')
    assert response.status_code == 302
    assert login(client, unique_email).status_code == 302

    token = token_for(client, '/employer/jobs/post')
    response = client.post('/employer/jobs/post', data={
        'job_title': 'Phase One Employer Flow Role', 'employment_type': 'Full Time',
        'location': 'Remote', 'salary': 'Competitive', 'qualification': 'Any',
        'required_skills': 'Python, Flask', 'job_description': 'Regression test role',
        'csrf_token': token,
    })
    assert response.status_code == 302

    with test_db.cursor() as cursor:
        cursor.execute('SELECT id FROM users WHERE email = ?', (unique_email,))
        employer_id = cursor.fetchone()['id']
        cursor.execute('SELECT id FROM companies WHERE employer_id = ?', (employer_id,))
        company_id = cursor.fetchone()['id']
        cursor.execute('SELECT id FROM jobs WHERE company_id = ? AND job_title = ?',
                       (company_id, 'Phase One Employer Flow Role'))
        job_id = cursor.fetchone()['id']

    seeker_email = 'phase1-test-employer-flow-seeker@example.test'
    seeker_id = make_user(test_db, 'Applicant Candidate', seeker_email, 'job_seeker')
    resume_name = f'phase1-{seeker_id}.pdf'
    resume_path = os.path.join(client.application.config['UPLOAD_FOLDER'], resume_name)
    with open(resume_path, 'wb') as resume:
        resume.write(b'%PDF-1.4\napplicant resume\n%%EOF')
    with test_db.cursor() as cursor:
        cursor.execute('UPDATE jobseeker_profiles SET resume_path = ? WHERE user_id = ?', (resume_name, seeker_id))
        cursor.execute("INSERT INTO applications (job_id, jobseeker_id, resume_path, status) VALUES (?, ?, ?, 'Pending')",
                       (job_id, seeker_id, resume_name))
        application_id = cursor.lastrowid
    test_db.commit()

    applicants_path = f'/employer/jobs/{job_id}/applicants'
    response = client.get(applicants_path)
    assert response.status_code == 200
    assert b'Applicant Candidate' in response.data
    token = token_for(client, applicants_path)
    response = client.post(f'/employer/application/{application_id}/status',
                           data={'status': 'Shortlisted', 'csrf_token': token})
    assert response.status_code == 302
    download = client.get(f'/download/resume/{resume_name}')
    assert download.status_code == 200
    assert b'%PDF-1.4' in download.data


def test_admin_dashboard_user_suspend_and_records_are_preserved(
    client, test_db, unique_email, make_user, login, token_for
):
    admin_id = make_user(test_db, 'Phase One Admin', unique_email, 'admin')
    target_id = make_user(test_db, 'Managed Candidate', 'phase1-test-managed@example.test', 'job_seeker')
    employer_id = make_user(test_db, 'Managed Employer', 'phase1-test-admin-employer@example.test', 'employer')
    with test_db.cursor() as cursor:
        cursor.execute('SELECT id FROM companies WHERE employer_id = ?', (employer_id,))
        company_id = cursor.fetchone()['id']
    job_id = insert_job(test_db, company_id, 'Phase One Admin Delete Role')

    assert login(client, unique_email).status_code == 302
    assert client.get('/admin/dashboard').status_code == 200
    users_response = client.get('/admin/users')
    assert users_response.status_code == 200
    assert b'Managed Candidate' in users_response.data

    token = token_for(client, '/admin/users')
    response = client.post(f'/admin/user/{target_id}/toggle', data={'csrf_token': token})
    assert response.status_code == 302
    with test_db.cursor() as cursor:
        cursor.execute('SELECT is_active FROM users WHERE id = ?', (target_id,))
        assert cursor.fetchone()['is_active'] == 0
    test_db.commit()

    token = token_for(client, '/admin/jobs')
    response = client.post(f'/admin/jobs/delete/{job_id}', data={'csrf_token': token})
    assert response.status_code == 302
    with test_db.cursor() as cursor:
        cursor.execute('SELECT id, is_active FROM jobs WHERE id = ?', (job_id,))
        job = cursor.fetchone()
        assert job is not None
        assert job['is_active'] == 1

    token = token_for(client, '/admin/users')
    response = client.post(f'/admin/user/{target_id}/delete', data={'csrf_token': token})
    assert response.status_code == 302
    with test_db.cursor() as cursor:
        cursor.execute('SELECT id, is_active FROM users WHERE id = ?', (target_id,))
        user = cursor.fetchone()
        assert user is not None
        assert user['is_active'] == 0


def test_role_based_access_denial(client, test_db, make_user, login):
    email = 'phase1-test-role-denial@example.test'
    make_user(test_db, 'Role Denial Seeker', email, 'job_seeker')
    assert login(client, email).status_code == 302
    assert client.get('/admin/dashboard').status_code == 403
    assert client.get('/employer/jobs').status_code == 403
