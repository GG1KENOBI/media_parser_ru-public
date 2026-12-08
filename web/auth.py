"""
Blueprint аутентификации: логин, логаут, регистрация, управление пользователями.
"""

from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from .database import db, User

auth_bp = Blueprint('auth', __name__)
login_manager = LoginManager()
login_manager.login_view = 'auth.login'
login_manager.login_message = 'Войдите в систему для доступа'
login_manager.login_message_category = 'warning'


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# ─── Страницы ──────────────────────────────────────────────────
@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password) and user.is_active:
            login_user(user, remember=True)
            next_page = request.args.get('next', url_for('index'))
            return redirect(next_page)
        flash('Неверный логин или пароль', 'error')

    return render_template('login.html')


@auth_bp.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('auth.login'))


# ─── API: текущий пользователь ──────────────────────────────────
@auth_bp.route('/api/me')
@login_required
def api_me():
    return jsonify(current_user.to_dict())


# ─── API: управление пользователями (только admin) ──────────────
@auth_bp.route('/api/users', methods=['GET'])
@login_required
def api_users_list():
    if not current_user.is_admin:
        return jsonify({"error": "Доступ запрещён"}), 403
    users = User.query.order_by(User.created_at.desc()).all()
    return jsonify({"users": [u.to_dict() for u in users]})


@auth_bp.route('/api/users', methods=['POST'])
@login_required
def api_users_create():
    if not current_user.is_admin:
        return jsonify({"error": "Доступ запрещён"}), 403

    data = request.json
    username = (data.get('username') or '').strip()
    password = data.get('password', '')
    full_name = (data.get('full_name') or '').strip()
    role = data.get('role', 'user')

    if not username or not password:
        return jsonify({"error": "Логин и пароль обязательны"}), 400

    if User.query.filter_by(username=username).first():
        return jsonify({"error": "Пользователь с таким логином уже существует"}), 400

    user = User(username=username, full_name=full_name or username, role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return jsonify({"ok": True, "user": user.to_dict()})


@auth_bp.route('/api/users/<int:user_id>', methods=['PUT'])
@login_required
def api_users_update(user_id):
    if not current_user.is_admin:
        return jsonify({"error": "Доступ запрещён"}), 403

    user = db.session.get(User, user_id)
    if not user:
        return jsonify({"error": "Пользователь не найден"}), 404

    data = request.json
    if 'full_name' in data:
        user.full_name = data['full_name']
    if 'role' in data:
        user.role = data['role']
    if 'password' in data and data['password']:
        user.set_password(data['password'])
    if 'is_active' in data:
        user.is_active_flag = data['is_active']

    db.session.commit()
    return jsonify({"ok": True, "user": user.to_dict()})


@auth_bp.route('/api/users/<int:user_id>', methods=['DELETE'])
@login_required
def api_users_delete(user_id):
    if not current_user.is_admin:
        return jsonify({"error": "Доступ запрещён"}), 403
    if user_id == current_user.id:
        return jsonify({"error": "Нельзя удалить самого себя"}), 400

    user = db.session.get(User, user_id)
    if user:
        db.session.delete(user)
        db.session.commit()
    return jsonify({"ok": True})


def init_login(app):
    """Инициализация Flask-Login."""
    login_manager.init_app(app)
    app.register_blueprint(auth_bp)
