"""
Установка пароля администратора GeNA.

По умолчанию берёт ADMIN_USERNAME/ADMIN_PASSWORD из .env.
Если ADMIN_PASSWORD не задан — генерирует случайный и записывает его в .env.

Использование:
    python scripts/set_admin_password.py
    python scripts/set_admin_password.py --generate
"""

import argparse
import os
import secrets
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

ENV_PATH = Path(__file__).resolve().parent.parent / '.env'


def set_env_value(name, value):
    if not ENV_PATH.exists():
        ENV_PATH.write_text(f'{name}={value}\n', encoding='utf-8')
        return
    lines = ENV_PATH.read_text(encoding='utf-8').splitlines()
    prefix = name + '='
    replaced = False
    for index, line in enumerate(lines):
        if line.strip().startswith(prefix) or line.strip() == f'# {name}=':
            lines[index] = f'{name}={value}'
            replaced = True
            break
    if not replaced:
        lines.append(f'{name}={value}')
    ENV_PATH.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--generate', action='store_true', help='сгенерировать новый пароль')
    args = parser.parse_args()

    os.environ.setdefault('SECRET_KEY', 'local-password-change-only')
    os.environ.setdefault('GENA_DB_PASS', 'local')
    os.environ.setdefault('REPORT_SHARE_PASS', 'local')

    load_dotenv(ENV_PATH)
    password = os.environ.get('ADMIN_PASSWORD', '')
    if args.generate or not password:
        password = secrets.token_urlsafe(12)
        set_env_value('ADMIN_PASSWORD', password)
        os.environ['ADMIN_PASSWORD'] = password
        print('Сгенерирован новый пароль, записан в .env → ADMIN_PASSWORD')

    from flask import Flask
    from web.config import SQLALCHEMY_DATABASE_URI
    from web.database import db, User

    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = SQLALCHEMY_DATABASE_URI
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)

    username = os.environ.get('ADMIN_USERNAME', 'admin')
    with app.app_context():
        db.create_all()
        user = User.query.filter_by(username=username).first()
        if user is None:
            user = User(username=username, full_name='Администратор', role='admin')
            db.session.add(user)
        user.set_password(password)
        user.role = 'admin'
        user.is_active_flag = True
        db.session.commit()
        print(f'Пароль администратора «{username}» обновлён.')
        print('Значение хранится в .env → ADMIN_PASSWORD')


if __name__ == '__main__':
    main()
