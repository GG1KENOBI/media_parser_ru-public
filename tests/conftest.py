import os
import tempfile
from pathlib import Path

import pytest

# Конфигурация должна быть выставлена до импорта web.config/web.app.
TMP_DIR = Path(tempfile.mkdtemp(prefix='gena-tests-'))
os.environ['SECRET_KEY'] = 'test-secret-key'
os.environ['GENA_DB_PASS'] = 'test-db-pass'
os.environ['REPORT_SHARE_PASS'] = 'test-share-pass'
os.environ['GENA_LOCAL_DB'] = 'sqlite:///' + (TMP_DIR / 'test.db').as_posix()
os.environ['ADMIN_USERNAME'] = 'testadmin'
os.environ['ADMIN_PASSWORD'] = 'test-password-123'
os.environ['FLASK_DEBUG'] = '0'
os.environ['SESSION_COOKIE_SECURE'] = '0'

from web.app import create_app
from web.database import db


@pytest.fixture(scope='session')
def app():
    application = create_app({'TESTING': True, 'WTF_CSRF_ENABLED': False})
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def auth_client(client):
    response = client.post(
        '/login',
        data={'username': 'testadmin', 'password': 'test-password-123'},
        follow_redirects=False,
    )
    assert response.status_code == 302
    return client
