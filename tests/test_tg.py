import json
from pathlib import Path


def test_tg_stats(auth_client):
    response = auth_client.get('/api/tg/stats')
    assert response.status_code == 200
    data = response.get_json()
    assert 'total' in data
    assert 'posts' in data
    assert 'by_type' in data


def test_tg_filters_have_full_taxonomy(auth_client):
    response = auth_client.get('/api/tg/filters')
    assert response.status_code == 200
    data = response.get_json()
    assert len(data['groups']) == 19
    assert len(data['topics']) == 68
    assert any(topic['id'] == 'v11_general_news' for topic in data['topics'])


def test_tg_channel_list(auth_client):
    response = auth_client.get('/api/tg/channels?per_page=10')
    assert response.status_code == 200
    data = response.get_json()
    assert 'channels' in data
    assert 'total' in data


def test_tg_map_modes(auth_client):
    for mode in ('topics', 'regions', 'semantic'):
        response = auth_client.get(f'/api/tg/map?mode={mode}')
        assert response.status_code == 200
        data = response.get_json()
        assert data['mode'] == mode
        assert len(data['nodes']) > 0


def test_taxonomy_file():
    path = Path(__file__).resolve().parent.parent / 'web' / 'data' / 'tg_taxonomy.json'
    taxonomy = json.loads(path.read_text(encoding='utf-8'))
    assert taxonomy['version'] == '11v2'
    assert len(taxonomy['groups']) == 19
    assert len(taxonomy['topics']) == 68
