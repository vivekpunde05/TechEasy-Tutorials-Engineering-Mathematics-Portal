import re
import smtplib
from email.message import EmailMessage
from functools import wraps
from flask import render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from routes import auth_bp
from database import query_db, execute_db
from config import Config


def _reset_serializer():
    return URLSafeTimedSerializer(Config.SECRET_KEY, salt='password-reset')


def _send_reset_email(user_email, reset_url, role):
    smtp_host = Config.SMTP_HOST
    smtp_port = Config.SMTP_PORT
    smtp_user = Config.SMTP_USER
    smtp_password = Config.SMTP_PASSWORD

    if not smtp_host or not smtp_user:
        # In production this should be configured. Never include a reset URL in
        # the response: doing so would expose account-reset capability.
        return False

    message = EmailMessage()
    message['Subject'] = 'TechEasy Tutorials password reset'
    message['From'] = Config.SMTP_FROM or smtp_user
    message['To'] = user_email
    message.set_content(
        f"A password reset was requested for your {role} account.\n\n"
        f"Reset your password within 30 minutes:\n{reset_url}\n\n"
        "If you did not request this, ignore this email."
    )

    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as smtp:
        if Config.SMTP_USE_TLS:
            smtp.starttls()
        smtp.login(smtp_user, smtp_password)
        smtp.send_message(message)
    return True

def student_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Admin has super-permission over all student resources
        if session.get('admin_id'):
            return f(*args, **kwargs)
        if not session.get('student_id'):
            session['redirect_after_login'] = request.url
            flash("Please log in to continue.", "info")
            return redirect(url_for('auth.student_login'))
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get('admin_id'):
            flash("Admin access required. Please log in.", "warning")
            return redirect(url_for('auth.admin_login'))
        return f(*args, **kwargs)
    return decorated_function

# ==================== STUDENT AUTH ====================

@auth_bp.route('/login', methods=['GET', 'POST'])
@auth_bp.route('/student/login', methods=['GET', 'POST'])
def student_login():
    if session.get('student_id'):
        return redirect(url_for('student.index'))

    error = None
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')

        if not email or not password:
            error = "Please fill in all fields."
        else:
            user = query_db(
                "SELECT * FROM users WHERE email = ? AND role = 'student'",
                (email,),
                one=True
            )
            if user and check_password_hash(user['password'], password):
                session['student_id'] = user['id']
                session['student_name'] = user['name']
                session['student_email'] = user['email']
                session['student_course_type'] = user.get('course_type', 'Degree')
                flash(f"Welcome back, {user['name']}! ({session['student_course_type']} Stream)", "success")

                redirect_url = session.pop('redirect_after_login', None)
                if redirect_url:
                    return redirect(redirect_url)
                return redirect(url_for('student.index'))
            else:
                error = "Invalid email or password."

    return render_template('auth/login.html', error=error)

@auth_bp.route('/register', methods=['GET', 'POST'])
@auth_bp.route('/student/register', methods=['GET', 'POST'])
def student_register():
    if session.get('student_id'):
        return redirect(url_for('student.index'))

    error = None
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        mobile = request.form.get('mobile', '').strip()
        course_type = request.form.get('course_type', '').strip()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not name or not email or not mobile or not password or not confirm_password or not course_type:
            error = "Please fill in all required fields including course stream (Diploma or Degree)."
        elif course_type not in ['Diploma', 'Degree']:
            error = "Please select a valid stream: Diploma or Degree."
        elif not re.match(r'^[0-9]{10}$', mobile):
            error = "Please enter a valid 10-digit mobile number."
        elif password != confirm_password:
            error = "Passwords do not match."
        elif len(password) < 6:
            error = "Password must be at least 6 characters long."
        else:
            existing_email = query_db("SELECT id FROM users WHERE email = ?", (email,), one=True)
            if existing_email:
                error = "This email is already registered."
            else:
                existing_mobile = query_db("SELECT id FROM users WHERE mobile = ?", (mobile,), one=True)
                if existing_mobile:
                    error = "This mobile number is already registered."
                else:
                    hashed_pw = generate_password_hash(password)
                    user_id, _ = execute_db("""
                        INSERT INTO users (name, email, mobile, password, role, course_type)
                        VALUES (?, ?, ?, ?, 'student', ?)
                    """, (name, email, mobile, hashed_pw, course_type))
                    
                    session['student_id'] = user_id
                    session['student_name'] = name
                    session['student_email'] = email
                    session['student_course_type'] = course_type
                    flash(f"Registration successful! Welcome to TechEasy Tutorials ({course_type} Stream).", "success")
                    return redirect(url_for('student.index'))

    return render_template('auth/register.html', error=error)

@auth_bp.route('/forgot-password', methods=['GET', 'POST'])
@auth_bp.route('/student/forgot-password', methods=['GET', 'POST'])
def student_forgot_password():
    error = None
    success = None

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        if not email:
            error = "Please enter your registered email."
        else:
            user = query_db(
                "SELECT id, email, role FROM users WHERE email = ? AND role = 'student'",
                (email,),
                one=True
            )
            # Do not reveal whether an account exists.
            if user:
                token = _reset_serializer().dumps({
                    'user_id': user['id'],
                    'email': user['email'],
                    'role': 'student'
                })
                reset_url = url_for('auth.reset_password', token=token, _external=True)
                try:
                    _send_reset_email(user['email'], reset_url, 'student')
                except Exception:
                    # Do not expose SMTP or account information to the browser.
                    pass

            success = "If an account matches this email, reset instructions will be sent shortly."

    return render_template(
        'auth/forgot_password.html',
        error=error,
        success=success,
        role='student'
    )


@auth_bp.route('/admin/forgot-password', methods=['GET', 'POST'])
def admin_forgot_password():
    error = None
    success = None

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        if not email:
            error = "Please enter your registered admin email."
        else:
            user = query_db(
                "SELECT id, email, role FROM users WHERE email = ? AND role = 'admin'",
                (email,),
                one=True
            )
            if user:
                token = _reset_serializer().dumps({
                    'user_id': user['id'],
                    'email': user['email'],
                    'role': 'admin'
                })
                reset_url = url_for('auth.reset_password', token=token, _external=True)
                try:
                    _send_reset_email(user['email'], reset_url, 'admin')
                except Exception:
                    pass

            success = "If an admin account matches this email, reset instructions will be sent shortly."

    return render_template(
        'auth/forgot_password.html',
        error=error,
        success=success,
        role='admin'
    )


@auth_bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    error = None
    try:
        payload = _reset_serializer().loads(token, max_age=30 * 60)
        user_id = payload.get('user_id')
        email = payload.get('email')
        role = payload.get('role')
        if role not in ('student', 'admin'):
            raise BadSignature('Invalid role')

        user = query_db(
            "SELECT id, email, role FROM users WHERE id = ? AND email = ? AND role = ?",
            (user_id, email, role),
            one=True
        )
        if not user:
            raise BadSignature('Account no longer exists')
    except SignatureExpired:
        flash("This password reset link has expired. Please request a new one.", "warning")
        return redirect(url_for('auth.student_forgot_password'))
    except BadSignature:
        flash("This password reset link is invalid or has already been replaced.", "danger")
        return redirect(url_for('auth.student_login'))

    if request.method == 'POST':
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        if len(new_password) < 6:
            error = "Password must be at least 6 characters long."
        elif new_password != confirm_password:
            error = "Passwords do not match."
        else:
            hashed_pw = generate_password_hash(new_password)
            execute_db("UPDATE users SET password = ? WHERE id = ?", (hashed_pw, user_id))
            flash("Password has been successfully reset! You can now log in.", "success")
            if role == 'admin':
                return redirect(url_for('auth.admin_login'))
            return redirect(url_for('auth.student_login'))

    return render_template(
        'auth/forgot_password.html',
        error=error,
        success=None,
        verified=True,
        role=role
    )


@auth_bp.route('/forgot-email', methods=['GET', 'POST'])
@auth_bp.route('/student/forgot-email', methods=['GET', 'POST'])
def forgot_email():
    error = None
    success = None

    if request.method == 'POST':
        mobile = request.form.get('mobile', '').strip()
        if not re.match(r'^[0-9]{10}$', mobile):
            error = "Please enter a valid 10-digit mobile number."
        else:
            user = query_db(
                "SELECT email FROM users WHERE mobile = ? AND role = 'student'",
                (mobile,),
                one=True
            )
            if user:
                email = user['email']
                local, domain = email.rsplit('@', 1)
                visible = local[:2] if len(local) > 2 else local[:1]
                masked = f"{visible}{'*' * max(3, len(local) - len(visible))}@{domain}"
                success = f"Your registered email is: {masked}"
            else:
                success = "If a student account matches this mobile number, its masked email will be shown."

    return render_template(
        'auth/forgot_password.html',
        error=error,
        success=success,
        recover_email=True,
        role='student'
    )

# ==================== ADMIN AUTH ====================

@auth_bp.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if session.get('admin_id'):
        return redirect(url_for('admin.dashboard'))

    error = None
    if request.method == 'POST':
        email = request.form.get('email', '').strip()
        password = request.form.get('password', '')

        if not email or not password:
            error = "Please fill in all fields."
        else:
            user = query_db("SELECT * FROM users WHERE email = ?", (email,), one=True)
            if not user:
                error = "Account not found."
            elif user['role'] != 'admin':
                error = "This account does not have administrator privileges."
            elif check_password_hash(user['password'], password):
                session['admin_id'] = user['id']
                session['admin_name'] = user['name']
                session['admin_email'] = user['email']
                flash(f"Welcome to Admin Panel, {user['name']}!", "success")
                return redirect(url_for('admin.dashboard'))
            else:
                error = "Incorrect password."

    return render_template('auth/admin_login.html', error=error)

# ==================== LOGOUT ====================

@auth_bp.route('/logout')
def student_logout():
    session.pop('student_id', None)
    session.pop('student_name', None)
    session.pop('student_email', None)
    session.pop('student_course_type', None)
    flash("You have been successfully logged out.", "info")
    return redirect(url_for('student.index'))

@auth_bp.route('/admin/logout')
def admin_logout():
    session.pop('admin_id', None)
    session.pop('admin_name', None)
    session.pop('admin_email', None)
    flash("Admin logged out.", "info")
    return redirect(url_for('auth.admin_login'))


@auth_bp.route('/student/change-password', methods=['GET', 'POST'])
@student_required
def student_change_password():
    if not session.get('student_id'):
        flash("Student access required.", "warning")
        return redirect(url_for('auth.student_login'))

    error = None
    if request.method == 'POST':
        old_password = request.form.get('old_password', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        user = query_db(
            "SELECT id, password FROM users WHERE id = ? AND role = 'student'",
            (session['student_id'],),
            one=True
        )
        if not user:
            flash("Your account could not be found.", "danger")
            return redirect(url_for('auth.student_logout'))
        if not old_password:
            error = "Please enter your current password."
        elif not check_password_hash(user['password'], old_password):
            error = "The current password is incorrect."
        elif len(new_password) < 6:
            error = "New password must be at least 6 characters long."
        elif new_password != confirm_password:
            error = "New passwords do not match."
        elif check_password_hash(user['password'], new_password):
            error = "The new password must be different from the current password."
        else:
            execute_db(
                "UPDATE users SET password = ? WHERE id = ?",
                (generate_password_hash(new_password), user['id'])
            )
            flash("Your password has been changed successfully.", "success")
            return redirect(url_for('student.index'))

    return render_template(
        'auth/change_password.html',
        role='student',
        error=error
    )


@auth_bp.route('/admin/change-password', methods=['GET', 'POST'])
@admin_required
def admin_change_password():
    error = None
    if request.method == 'POST':
        old_password = request.form.get('old_password', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')

        user = query_db(
            "SELECT id, password FROM users WHERE id = ? AND role = 'admin'",
            (session['admin_id'],),
            one=True
        )
        if not user:
            flash("Your admin account could not be found.", "danger")
            return redirect(url_for('auth.admin_logout'))
        if not old_password:
            error = "Please enter your current password."
        elif not check_password_hash(user['password'], old_password):
            error = "The current password is incorrect."
        elif len(new_password) < 6:
            error = "New password must be at least 6 characters long."
        elif new_password != confirm_password:
            error = "New passwords do not match."
        elif check_password_hash(user['password'], new_password):
            error = "The new password must be different from the current password."
        else:
            execute_db(
                "UPDATE users SET password = ? WHERE id = ?",
                (generate_password_hash(new_password), user['id'])
            )
            flash("The admin password has been changed successfully.", "success")
            return redirect(url_for('admin.dashboard'))

    return render_template(
        'auth/change_password.html',
        role='admin',
        error=error
    )
