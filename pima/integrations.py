from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from cryptography.fernet import Fernet
from flask import Blueprint, current_app, flash, jsonify, redirect, render_template, request, session, url_for

from .db import get_db, now_iso

integration_bp = Blueprint('integration', __name__)


def field(key, label, secret=False, default='', required=True):
    return dict(key=key, label=label, secret=secret, default=default, required=required)


PROVIDERS = {
    'allegro': dict(name='Allegro', kind='Źródło główne', color='#ff5a00', fields=[], oauth=True,
        help='Kliknij Połącz z Allegro i zatwierdź dostęp na swoim koncie sprzedawcy.',
        docs='https://developer.allegro.pl/tutorials/uwierzytelnianie-i-autoryzacja-zlq9e75GdIR',
        capability='Pobieranie pełnych ofert, opisów, zdjęć i parametrów.'),
    'empik': dict(name='Empik', kind='Marketplace', color='#ef3340', fields=[field('api_key','Klucz API',True),field('shop_id','ID sklepu',required=False)],
        help='Panel EmpikPlace → Ustawienia osobiste → Klucz API.',
        docs='https://www.pomoc.empikplace.com/portal/pl/kb/articles/jak-wygenerowa%C4%87-klucz-api',
        capability='Import danych produktu oraz tworzenie/aktualizacja oferty przez Mirakl. Wymaga mapowania szablonu. Empik zatwierdza treści katalogowe — brak gwarancji 1:1.'),
    'erli': dict(name='ERLI', kind='Marketplace', color='#5b46d8', fields=[field('api_key','Klucz API',True)],
        help='Ustawienia sklepu → Metoda integracji → Własna integracja po API.',
        docs='https://erli.pl/svc/shop-api/doc/',
        capability='Tworzenie i aktualizacja produktów wraz z treścią, zdjęciami i parametrami.'),
    'inpost': dict(name='InPost Von Halsky', kind='Marketplace', color='#bd9600', fields=[field('api_url','Adres API przydzielony przez InPost'),field('organization_id','Organization ID'),field('access_token','Token integratora',True)],
        help='Dane konta i adres środowiska otrzymasz od opiekuna integracji InPost Von Halsky. Dostęp wymaga zatwierdzenia integratora.',
        docs='https://inpsa-api-portal.inpost-group.com/',
        capability='Adapter v1: tworzenie i aktualizacja ofert, transfer zdjęć, parametry i kontrola operacji w tle. Wymaga dostępu integratora, GPSR i mapowania. Do odbioru na koncie InPost.'),
    'woocommerce': dict(name='WooCommerce', kind='Sklep', color='#96588a', fields=[field('store_url','Adres sklepu HTTPS'),field('consumer_key','Consumer Key',True),field('consumer_secret','Consumer Secret',True)],
        help='WooCommerce → Ustawienia → Zaawansowane → REST API. Utwórz klucz z dostępem odczyt/zapis.',
        docs='https://developer.woocommerce.com/docs/apis/rest-api/authentication',
        capability='Tworzenie i aktualizacja produktów, zdjęć, opisów i atrybutów. Wykrywanie konfliktów SKU/EAN.'),
    'sellasist': dict(name='Sellasist', kind='System sprzedaży', color='#0f8b8d', fields=[field('store_url','Adres konta https://nazwa.sellasist.pl'),field('api_key','Klucz API',True)],
        help='Wprowadź adres swojego konta i klucz API wygenerowany w panelu Sellasist.',
        docs='https://api.sellasist.pl/',
        capability='Tworzenie i aktualizacja produktów, opisów i zdjęć oraz dopasowanie i tworzenie parametrów po polskiej nazwie.'),
    'tiktok': dict(name='TikTok Shop', kind='Marketplace', color='#111111', fields=[], oauth=True,
        help='Połącz konto sprzedawcy przez autoryzację TikTok Shop. Aplikacja PIM musi mieć zatwierdzone uprawnienia dla Twojego rynku.',
        docs='https://partner.tiktokshop.com/docv2/api-document',
        capability='Autoryzacja sprzedawcy i test dostępu do sklepów. Publikacja wymaga obsługi wymagań rynku i kategorii.'),
}


def cipher():
    key = os.environ.get('PIM_ENCRYPTION_KEY')
    if not key:
        path = Path(current_app.config['DATABASE']).parent / 'encryption.key'
        try:
            with path.open('xb') as handle:
                handle.write(Fernet.generate_key())
        except FileExistsError:
            pass
        key = path.read_bytes()
    return Fernet(key)


def load_credentials(slug):
    row = get_db().execute('SELECT secret FROM connections WHERE slug=?', (slug,)).fetchone()
    return json.loads(cipher().decrypt(row['secret'])) if row else {}


def save_credentials(slug, values):
    db = get_db()
    encrypted = cipher().encrypt(json.dumps(values).encode())
    db.execute('''INSERT INTO connections(slug,secret,state,updated_at) VALUES (?,?,'configured',?)
        ON CONFLICT(slug) DO UPDATE SET secret=excluded.secret,state='configured',message='',checked_at=NULL,updated_at=excluded.updated_at''',
        (slug, encrypted, now_iso()))
    db.execute("UPDATE channels SET state='configured' WHERE slug=?", (slug,))
    db.commit()


def cards():
    db = get_db()
    rows = {r['slug']:dict(r) for r in db.execute('SELECT slug,state,message,checked_at FROM connections')}
    result = []
    for slug, provider in PROVIDERS.items():
        data = dict(provider, slug=slug, state='disconnected', message='', checked_at=None)
        data.update(rows.get(slug, {}))
        data['oauth_ready'] = oauth_ready(slug)
        result.append(data)
    return result


def oauth_ready(slug):
    names = ('ALLEGRO_CLIENT_ID', 'ALLEGRO_CLIENT_SECRET') if slug == 'allegro' else ('TIKTOK_APP_KEY','TIKTOK_APP_SECRET','TIKTOK_SERVICE_ID')
    return all(os.environ.get(name) for name in names)


@integration_bp.route('/integrations/<slug>', methods=['GET','POST'])
def configure(slug):
    if slug not in PROVIDERS:
        return 'Nieznana integracja', 404
    provider = PROVIDERS[slug]
    values = load_credentials(slug)
    error = None
    if request.method == 'POST':
        if provider.get('oauth'):
            return redirect(url_for('integration.configure',slug=slug))
        updated = dict(values)
        for f in provider['fields']:
            value = request.form.get(f['key'], '').strip()
            if value or not f['secret']:
                updated[f['key']] = value
            if f['required'] and not updated.get(f['key']):
                error = 'Uzupełnij pole: ' + f['label']
            if len(value) > 8192:
                error = 'Wartość pola jest zbyt długa.'
        if not error:
            from .connectors.live import validate_config, ConnectorError
            try:
                validate_config(slug, updated)
                save_credentials(slug, updated)
                flash('Zapisano dane połączenia. Teraz sprawdź dostęp do konta.', 'success')
                return redirect(url_for('integration.configure',slug=slug))
            except ConnectorError as exc:
                error = str(exc)
    safe_values = {f['key']: ('' if f['secret'] else values.get(f['key'],f['default'])) for f in provider['fields']}
    saved = {f['key']: bool(values.get(f['key'])) for f in provider['fields']}
    connection = next(c for c in cards() if c['slug']==slug)
    return render_template('connection.html',page='integrations',provider=provider,connection=connection,
        values=safe_values,saved=saved,error=error,slug=slug,
        shops=values.get('shops',[]) if slug=='tiktok' else [],selected_shop=values.get('shop_cipher',''),
        callback=current_app.config['PUBLIC_URL'].rstrip('/')+'/oauth/'+slug+'/callback'), (400 if error else 200)


@integration_bp.post('/integrations/tiktok/shop')
def select_tiktok_shop():
    values=load_credentials('tiktok')
    chosen=request.form.get('shop_cipher','')
    allowed={str(item.get('cipher')) for item in values.get('shops',[]) if isinstance(item,dict)}
    if not chosen or chosen not in allowed:
        flash('Najpierw sprawdź połączenie i wybierz sklep z listy otrzymanej z TikTok.','error')
    else:
        values['shop_cipher']=chosen
        save_credentials('tiktok',values)
        flash('Wybrano sklep TikTok Shop.','success')
    return redirect(url_for('integration.configure',slug='tiktok'))


@integration_bp.post('/api/integrations/<slug>/test')
def test_connection(slug):
    if slug not in PROVIDERS:
        return jsonify(ok=False,message='Nieznana integracja.'),404
    from .connectors.live import connector, ConnectorError
    try:
        message = connector(slug).test()
        ok = True
    except ConnectorError as exc:
        message, ok = str(exc), False
    db = get_db()
    state = 'connected' if ok else 'attention'
    db.execute('UPDATE connections SET state=?,message=?,checked_at=? WHERE slug=?',(state,message,now_iso(),slug))
    db.execute('UPDATE channels SET state=? WHERE slug=?',(state,slug))
    db.commit()
    return jsonify(ok=ok,message=message), (200 if ok else 422)


@integration_bp.post('/integrations/<slug>/disconnect')
def disconnect(slug):
    db = get_db()
    db.execute('DELETE FROM connections WHERE slug=?',(slug,))
    db.execute("UPDATE channels SET state='disconnected' WHERE slug=?",(slug,))
    db.commit()
    flash('Dane połączenia usunięte z PIM. Dostęp aplikacji możesz też cofnąć w panelu platformy.', 'success')
    return redirect(url_for('main.integrations'))


@integration_bp.post('/oauth/<slug>/start')
def oauth_start(slug):
    if slug not in ('allegro','tiktok') or not oauth_ready(slug):
        flash('Administrator wdrożenia musi skonfigurować klucze aplikacji oraz adres powrotu.', 'error')
        return redirect(url_for('main.integrations'))
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    session['oauth'] = dict(slug=slug,state=state,verifier=verifier,created=time.time())
    callback = current_app.config['PUBLIC_URL'].rstrip('/') + '/oauth/'+slug+'/callback'
    if slug == 'allegro':
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        return redirect('https://allegro.pl/auth/oauth/authorize?' + urlencode(dict(
            response_type='code',client_id=os.environ['ALLEGRO_CLIENT_ID'],redirect_uri=callback,state=state,
            code_challenge=challenge,code_challenge_method='S256')))
    region = os.environ.get('TIKTOK_REGION','eu')
    if region not in ('eu','uk','us'):
        region = 'eu'
    return redirect(f'https://services.{region}.tiktokshop.com/open/authorize?' + urlencode(dict(service_id=os.environ['TIKTOK_SERVICE_ID'],state=state)))


@integration_bp.get('/oauth/<slug>/callback')
def oauth_callback(slug):
    flow = session.pop('oauth',{})
    state = request.args.get('state','')
    if flow.get('slug') != slug or not state or not secrets.compare_digest(flow.get('state',''),state) or time.time()-flow.get('created',0)>600:
        return 'Nieprawidłowa lub wygasła autoryzacja. Rozpocznij ponownie z panelu Integracje.',400
    code = request.args.get('code','')
    if not code:
        flash('Nie przyznano dostępu do konta.', 'error')
        return redirect(url_for('main.integrations'))
    from .connectors.live import request_json, ConnectorError
    try:
        if slug == 'allegro':
            tokens = request_json('POST','https://allegro.pl/auth/oauth/token',
                auth=(os.environ['ALLEGRO_CLIENT_ID'],os.environ['ALLEGRO_CLIENT_SECRET']),
                data=dict(grant_type='authorization_code',code=code,code_verifier=flow['verifier'],
                    redirect_uri=current_app.config['PUBLIC_URL'].rstrip('/')+'/oauth/allegro/callback'))
        else:
            result = request_json('GET','https://auth.tiktok-shops.com/api/v2/token/get', params=dict(
                app_key=os.environ['TIKTOK_APP_KEY'],app_secret=os.environ['TIKTOK_APP_SECRET'],auth_code=code,grant_type='authorized_code'))
            if result.get('code') != 0 or result.get('data',{}).get('user_type') != 0:
                raise ConnectorError('TikTok nie przyznał tokenu sprzedawcy.')
            tokens = result['data']
        if not tokens.get('access_token'):
            raise ConnectorError('Brak tokenu dostępu w odpowiedzi platformy.')
        tokens['expires_at'] = tokens.get('access_token_expire_in') or time.time()+tokens.get('expires_in',3600)
        save_credentials(slug,tokens)
        flash('Autoryzacja zakończona. Sprawdź połączenie z kontem.', 'success')
    except ConnectorError as exc:
        flash(str(exc),'error')
    return redirect(url_for('integration.configure',slug=slug))
