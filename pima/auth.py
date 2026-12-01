from __future__ import annotations

import re
import secrets
import time
from urllib.parse import urlsplit

from flask import Blueprint, abort, current_app, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, now_iso

auth = Blueprint('auth', __name__)


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def context():
    return {'current_user': getattr(g, 'user', None), 'csrf_token': csrf_token}


def protect():
    # Railway odpytuje healthcheck z własnej domeny. Endpoint nie przetwarza
    # danych użytkownika, dlatego może ominąć kontrolę publicznego hosta.
    if request.endpoint == 'main.healthz':
        return
    public_url = urlsplit(current_app.config['PUBLIC_URL'])
    if request.host.split(':')[0].lower() not in ('localhost', '127.0.0.1', public_url.hostname):
        abort(400)
    if request.endpoint == 'static':
        return
    if not current_app.testing and request.method=='GET' and request.host != public_url.netloc:
        return redirect(current_app.config['PUBLIC_URL'].rstrip('/')+request.full_path.rstrip('?'))
    db = get_db()
    user = db.execute('SELECT id,username,email,auth_version FROM users WHERE id=1').fetchone()
    g.user = dict(user) if user and session.get('user_id') == user['id'] and session.get('auth_version') == user['auth_version'] else None
    public = request.endpoint in ('auth.setup', 'auth.login')
    if not g.user and not public:
        if request.path.startswith('/api/'):
            return jsonify(ok=False, message='Zaloguj się do PIM.'), 401
        return redirect(url_for('auth.login' if user else 'auth.setup'))
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        token = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token', '')
        if not token or not secrets.compare_digest(token, session.get('csrf', '')):
            if request.path.startswith('/api/'):
                return jsonify(ok=False, message='Sesja wygasła. Odśwież stronę.'), 400
            abort(400, 'Sesja wygasła. Odśwież stronę formularza.')


@auth.route('/setup', methods=['GET', 'POST'])
def setup():
    db = get_db()
    if db.execute('SELECT 1 FROM users').fetchone():
        return redirect(url_for('auth.login'))
    error = None
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        if not 2 <= len(username) <= 80:
            error = 'Nazwa użytkownika musi mieć od 2 do 80 znaków.'
        elif len(email) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
            error = 'Podaj poprawny adres e-mail.'
        elif not 12 <= len(password) <= 256:
            error = 'Hasło musi mieć od 12 do 256 znaków.'
        elif password != request.form.get('password_confirm'):
            error = 'Hasła muszą być identyczne.'
        else:
            with db:
                cursor = db.execute('INSERT OR IGNORE INTO users(id,username,email,password_hash,created_at) VALUES (1,?,?,?,?)',
                    (username, email, generate_password_hash(password, method='scrypt'), now_iso()))
            if cursor.rowcount != 1:
                return redirect(url_for('auth.login'))
            session.clear()
            session['user_id'] = 1
            session['auth_version'] = 1
            session.permanent = True
            return redirect(url_for('main.integrations'))
    return render_template('auth.html', setup=True, error=error), (400 if error else 200)


@auth.route('/login', methods=['GET', 'POST'])
def login():
    db = get_db()
    if not db.execute('SELECT 1 FROM users').fetchone():
        return redirect(url_for('auth.setup'))
    if g.user:
        return redirect(url_for('main.dashboard'))
    error = None
    status = 200
    if request.method == 'POST':
        address = request.remote_addr or 'local'
        attempt = db.execute('SELECT * FROM login_attempts WHERE address=?', (address,)).fetchone()
        now = time.time()
        if attempt and attempt['failures'] >= 5 and attempt['until'] > now:
            error, status = 'Zbyt wiele prób. Spróbuj ponownie za 15 minut.', 429
        else:
            user = db.execute('SELECT * FROM users WHERE email=?', (request.form.get('email', '').strip().lower(),)).fetchone()
            password = request.form.get('password', '')
            if user and len(password) <= 256 and check_password_hash(user['password_hash'], password):
                db.execute('DELETE FROM login_attempts WHERE address=?', (address,))
                db.commit()
                session.clear()
                session['user_id'] = user['id']
                session['auth_version'] = user['auth_version']
                session.permanent = True
                return redirect(url_for('main.dashboard'))
            failures = attempt['failures'] + 1 if attempt and attempt['until'] > now else 1
            db.execute('INSERT OR REPLACE INTO login_attempts VALUES (?,?,?)', (address, failures, now + 900))
            db.commit()
            error, status = 'Nieprawidłowy e-mail lub hasło.', 401
    return render_template('auth.html', setup=False, error=error), status


@auth.post('/logout')
def logout():
    session.clear()
    return redirect(url_for('auth.login'))
