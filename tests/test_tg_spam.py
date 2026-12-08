from web.services.tg_spam_service import score_text


def test_scam_post_is_spam():
    result = score_text(
        'Заработок от 500$ в день, удаленно, без опыта. Пиши в лс!'
    )
    assert result['label'] == 'spam'
    assert result['score'] >= 0.75


def test_promo_post_is_at_least_review():
    result = score_text('Подписывайтесь на наш канал, розыгрыш призов!')
    assert result['label'] in ('review', 'spam')
    assert result['score'] >= 0.4


def test_plain_news_is_clean():
    result = score_text('ЦБ сохранил ключевую ставку на уровне 16%')
    assert result['label'] == 'clean'
    assert result['score'] < 0.4


def test_news_about_advertising_is_not_hard_spam():
    result = score_text('ФАС оштрафовала банк за недостоверную рекламу')
    assert result['label'] != 'spam'


def test_only_link_is_spam():
    result = score_text('https://t.me/example/123')
    assert result['label'] == 'spam'


def test_crypto_scam_is_spam():
    result = score_text(
        'Пассивный доход на криптовалюте, инвестиции от 1000$, пишите в личные сообщения'
    )
    assert result['label'] == 'spam'


def test_neutral_personal_post_is_clean():
    result = score_text('Сегодня в Петербурге ожидается снег и сильный ветер')
    assert result['label'] == 'clean'


def test_mojibake_is_review_not_spam():
    result = score_text('斜械褉械胁芯写 褌械泻褋褌邪 斜械蟹 褋屑褘褋谢邪')
    assert result['label'] == 'review'


def test_moderate_post_api(app, auth_client):
    from web.database import TgPost, db

    with app.app_context():
        db.create_all()
        post = TgPost(
            channel_id=1,
            channel_username='moderation_test',
            tg_message_id=999999,
            url='https://t.me/moderation_test/999999',
            text='Проверочный пост',
            title='',
            posted_at='2026-12-05T00:00:00',
        )
        db.session.add(post)
        db.session.commit()
        post_id = post.id

    response = auth_client.post(
        f'/api/tg/posts/{post_id}/spam', json={'label': 'spam'},
    )
    assert response.status_code == 200
    assert response.get_json()['spam_label'] == 'spam'
    assert response.get_json()['spam_score'] == 1.0

    response = auth_client.post(
        f'/api/tg/posts/{post_id}/spam', json={'label': 'clean'},
    )
    assert response.status_code == 200
    assert response.get_json()['spam_label'] == 'clean'

    response = auth_client.post(
        f'/api/tg/posts/{post_id}/spam', json={'label': 'bad'},
    )
    assert response.status_code == 400

    with app.app_context():
        row = db.session.get(TgPost, post_id)
        db.session.delete(row)
        db.session.commit()
