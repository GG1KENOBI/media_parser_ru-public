def test_login_page(client):
    response = client.get('/login')
    assert response.status_code == 200


def test_protected_page_redirects(client):
    response = client.get('/app')
    assert response.status_code == 302
    assert '/login' in response.headers['Location']


def test_wrong_password(client):
    response = client.post(
        '/login',
        data={'username': 'testadmin', 'password': 'wrong'},
        follow_redirects=True,
    )
    assert response.status_code == 200
    assert 'Неверный логин или пароль' in response.get_data(as_text=True)


def test_login_and_me(auth_client):
    response = auth_client.get('/api/me')
    assert response.status_code == 200
    data = response.get_json()
    assert data['username'] == 'testadmin'
    assert data['role'] == 'admin'
