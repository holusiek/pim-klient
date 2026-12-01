from __future__ import annotations

import json
from datetime import datetime
from flask import Blueprint, abort, jsonify, render_template, request, redirect, url_for, flash, Response
from .db import get_db, now_iso
from .integrations import cards, PROVIDERS
from .connectors.live import connector, ConnectorError
from .jobs import submit

from .service import (
    get_channels,
    get_dashboard,
    get_product,
    get_matching_settings,
    check_offer_presence,
    MATCH_OPTIONS,
    import_from_allegro,
    list_products,
    relative_time,
    sync_products,
)


bp = Blueprint("main", __name__)


@bp.app_template_filter("relative_time")
def relative_time_filter(value: str) -> str:
    return relative_time(value)


@bp.app_template_filter("money")
def money_filter(value: float) -> str:
    return f"{value:,.2f}".replace(",", " ").replace(".", ",") + " zł"


@bp.get("/")
def dashboard():
    return render_template(
        "dashboard.html",
        page="dashboard",
        stats=get_dashboard(),
        products=list_products()[:5],
        channels=get_channels(),
        demo_mode=False,
    )


@bp.app_template_filter('parameter')
def parameter_filter(value):
    return ', '.join(str(v) for v in value) if isinstance(value,list) else value


@bp.get("/products")
def products():
    search = request.args.get("q", "").strip()
    status = request.args.get("status", "all")
    channel = request.args.get("channel", "all")
    publication = request.args.get('publication','all')
    if publication not in ('all','published','missing','unknown','attention'):
        publication='all'
    return render_template(
        "products.html",
        page="products",
        products=list_products(search, status, channel, publication),
        channels=get_channels(),
        filters={"q": search, "status": status, "channel": channel,"publication":publication},
    )


@bp.get("/products/<int:product_id>")
def product_detail(product_id: int):
    product = get_product(product_id)
    if product is None:
        abort(404)
    return render_template("product_detail.html", page="products", product=product)


@bp.get('/products/<int:product_id>/description')
def description_preview(product_id):
    product = get_product(product_id)
    if product is None:
        abort(404)
    response = Response('<!doctype html><html lang="pl"><meta charset="utf-8"><style>body{font:16px/1.6 system-ui;color:#263d32;padding:12px}img{max-width:100%;height:auto}</style><body>'+product['description']+'</body></html>',mimetype='text/html')
    response.headers['Content-Security-Policy'] = "sandbox; default-src 'none'; img-src https:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    return response


@bp.get("/sync")
def sync_center():
    return render_template(
        "sync.html", page="sync", products=list_products(), channels=get_channels(), stats=get_dashboard()
    )


@bp.get("/integrations")
def integrations():
    return render_template("integrations.html", page="integrations", connections=cards())


@bp.route('/settings',methods=['GET','POST'])
def settings():
    if request.method=='POST':
        slug=request.form.get('slug','')
        match_key=request.form.get('match_key','')
        allowed={key for key,_label in MATCH_OPTIONS.get(slug,())}
        if slug not in MATCH_OPTIONS or match_key not in allowed:
            abort(400)
        db=get_db()
        db.execute('''INSERT INTO channel_settings(slug,match_key,updated_at) VALUES (?,?,?)
            ON CONFLICT(slug) DO UPDATE SET match_key=excluded.match_key,updated_at=excluded.updated_at''',
            (slug,match_key,now_iso()))
        db.commit()
        flash('Zapisano identyfikator dopasowania dla '+PROVIDERS[slug]['name']+'.','success')
        return redirect(url_for('main.settings'))
    return render_template('settings.html',page='settings',matching=get_matching_settings())


@bp.get("/healthz")
def healthz():
    return jsonify({"status": "ok", "service": "pim", "version": "1.0.0"})


@bp.post("/api/import/allegro")
def api_import_allegro():
    job_id, created = submit('import',import_from_allegro)
    return jsonify(ok=True,job_id=job_id,created=created),202


@bp.post('/api/presence')
def api_presence():
    data=request.get_json(silent=True) or {}
    product_ids=data.get('product_ids') or []
    channels=data.get('channels') or []
    allowed={'empik','erli','inpost','woocommerce','sellasist'}
    if (not isinstance(product_ids,list) or not isinstance(channels,list) or not product_ids or not channels
            or len(product_ids)>1000 or any(type(value) is not int or value<1 for value in product_ids)
            or any(value not in allowed for value in channels)):
        return jsonify(ok=False,message='Wybierz prawidłowe oferty i kanały do sprawdzenia.'),400
    ids=list(dict.fromkeys(product_ids))
    if get_db().execute('SELECT COUNT(*) FROM products WHERE id IN ('+','.join('?' for _ in ids)+')',ids).fetchone()[0]!=len(ids):
        return jsonify(ok=False,message='Niektóre wybrane oferty nie istnieją.'),400
    job_id,created=submit('presence',check_offer_presence,ids,list(dict.fromkeys(channels)))
    return jsonify(ok=True,job_id=job_id,created=created),202


@bp.post("/api/sync")
def api_sync():
    from .planning import execute_plan
    data=request.get_json(silent=True)
    if not isinstance(data,dict) or not isinstance(data.get('plan_id'),str):
        return jsonify(ok=False,message='Najpierw sprawdź oferty i zatwierdź plan publikacji.'),400
    row=get_db().execute('SELECT * FROM plans WHERE id=?',(data['plan_id'],)).fetchone()
    import time
    if not row or row['consumed'] or row['expires_at']<time.time():
        return jsonify(ok=False,message='Plan nie istnieje, wygasł lub został już wykorzystany.'),400
    job_id,created=submit('sync',execute_plan,data['plan_id'])
    return jsonify(ok=True,job_id=job_id,created=created),202


@bp.post('/api/preview')
def api_preview():
    from .planning import prepare_plan
    data = request.get_json(silent=True) or {}
    if not isinstance(data,dict):
        return jsonify(ok=False,message='Nieprawidłowe dane.'),400
    product_ids = data.get("product_ids") or []
    channels = data.get("channels") or []
    mode = data.get("mode", "update")
    if mode not in {"publish", "update"}:
        return jsonify({"ok": False, "message": "Nieprawidłowy tryb synchronizacji."}), 400
    if not product_ids or not channels:
        return jsonify({"ok": False, "message": "Wybierz produkty i kanały."}), 400
    if not isinstance(product_ids,list) or not isinstance(channels,list) or len(product_ids)>1000 or any(type(x) is not int or x<1 for x in product_ids) or any(not isinstance(x,str) or x not in PROVIDERS or x=='allegro' for x in channels):
        return jsonify(ok=False,message='Nieprawidłowy wybór ofert lub kanałów.'),400
    ids = list(dict.fromkeys(product_ids))
    if get_db().execute('SELECT COUNT(*) FROM products WHERE id IN ('+','.join('?' for _ in ids)+')',ids).fetchone()[0]!=len(ids):
        return jsonify(ok=False,message='Niektóre wybrane oferty nie istnieją.'),400
    job_id, created = submit('preview',prepare_plan,ids,list(dict.fromkeys(channels)),mode)
    return jsonify(ok=True,job_id=job_id,created=created),202


@bp.app_context_processor
def navigation_data():
    db = get_db()
    last = db.execute("SELECT created_at FROM activities WHERE action='import' AND status='success' ORDER BY id DESC LIMIT 1").fetchone()
    return dict(product_count=db.execute('SELECT COUNT(*) FROM products').fetchone()[0],
        last_import=last['created_at'] if last else None, today=datetime.now().astimezone().strftime('%d.%m.%Y'),
        state_labels={'connected':'Połączono','disconnected':'Niepodłączono','configured':'Do sprawdzenia','attention':'Wymaga uwagi','planned':'Niepodłączono'})


@bp.get('/api/jobs/<job_id>')
def job_status(job_id):
    row = get_db().execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    if not row:
        abort(404)
    result = dict(row)
    result['result'] = json.loads(result.pop('result_json') or 'null')
    return jsonify(result)


@bp.get('/history')
def history():
    db = get_db()
    return render_template('history.html',page='history',jobs=db.execute('SELECT * FROM jobs ORDER BY created_at DESC LIMIT 100').fetchall(),
        activities=db.execute('SELECT * FROM activities ORDER BY id DESC LIMIT 200').fetchall())


@bp.route('/mappings',methods=['GET','POST'])
def mappings():
    db = get_db()
    if request.method=='POST':
        slug = request.form.get('slug','')
        category = request.form.get('category','')
        if slug not in PROVIDERS or slug=='allegro' or not category:
            abort(400)
        config = {'category_id':request.form.get('category_id','').strip()}
        days = request.form.get('dispatch_days','').strip()
        if days:
            if not days.isdigit() or not 1<=int(days)<=365:
                abort(400)
            config['dispatch_days']=int(days)
        try:
            attributes=json.loads(request.form.get('attributes_json','{}') or '{}')
            if not isinstance(attributes,dict):
                raise ValueError()
            if any(not isinstance(name,str) or not isinstance(value,(str,int)) or not str(value).strip() for name,value in attributes.items()):
                raise ValueError()
            if slug in ('woocommerce','sellasist') and any(not str(value).isdigit() or int(value)<1 for value in attributes.values()):
                raise ValueError()
            config['attributes']=attributes
            extra=json.loads(request.form.get('extra_json','{}') or '{}')
            if not isinstance(extra,dict):
                raise ValueError()
            config['extra']=extra
        except ValueError:
            flash('Sprawdź format JSON mapowania i danych dodatkowych. WooCommerce i Sellasist wymagają dodatnich liczbowych ID.','error')
        else:
            db.execute('INSERT OR REPLACE INTO mappings VALUES (?,?,?)',(slug,category,json.dumps(config,ensure_ascii=False)))
            db.commit()
            flash('Mapowanie zapisane.','success')
        return redirect(url_for('main.mappings',channel=slug))
    slug = request.args.get('channel','woocommerce')
    if slug not in PROVIDERS or slug=='allegro':
        slug='woocommerce'
    categories={}
    category_products={}
    for p in list_products():
        category_id=str(p['raw_source'].get('category',{}).get('id',''))
        if category_id:
            categories[category_id]=p['category']
            category_products.setdefault(category_id,[]).append(p)
    saved={r['category']:json.loads(r['config_json']) for r in db.execute('SELECT * FROM mappings WHERE slug=?',(slug,))}
    requirements={category:mapping_requirements(slug,products,saved.get(category,{})) for category,products in category_products.items()}
    return render_template('mappings.html',page='mappings',providers=PROVIDERS,slug=slug,categories=categories,saved=saved,requirements=requirements)


def mapping_requirements(slug,products,mapping):
    checks=[]
    def add(label,ok,detail):
        checks.append({'label':label,'ok':bool(ok),'detail':detail})
    if slug!='erli':
        add('Kategoria docelowa',mapping.get('category_id'),'Wybierz ID kategorii w kanale.')
    if slug in ('erli','empik','inpost'):
        add('Czas wysyłki',mapping.get('dispatch_days'),'Podaj liczbę dni od 1 do 365.')
    source_params=sorted({name for product in products for name in product['params'] if name not in ('EAN','EAN (GTIN)','GTIN')})
    mapped=mapping.get('attributes',{})
    if slug in ('empik','inpost'):
        missing=[name for name in source_params if not mapped.get(name)]
        add('Wszystkie parametry',not missing,'Brakuje: '+', '.join(missing[:8]) if missing else 'Każdy parametr ma przypisane pole kanału.')
    elif slug in ('woocommerce','sellasist'):
        add('Parametry produktu',True,'Pola bez ID zostaną przekazane lub dopasowane po nazwie.')
    extra=mapping.get('extra',{})
    if slug=='empik':
        fields=extra.get('fields',{})
        add('Kolumny podstawowe szablonu',all(fields.get(k) for k in ('sku','ean','title','description','category')),'Wymagane: SKU, EAN, tytuł, opis i kategoria.')
        max_images=max((len(product['images']) for product in products),default=0)
        add('Kolumny zdjęć',len(extra.get('image_fields',[]))>=max_images,f'Potrzeba co najmniej {max_images} kolumn zdjęć.')
        add('Stan produktu Empik',extra.get('state_code'),'Podaj state_code zgodny z kontem.')
    if slug=='inpost':
        add('Stawka podatku',extra.get('tax_rate_info'),'Podaj tax_rate_info zgodne z kontem InPost.')
        from .connectors.inpost import allegro_gpsr
        missing_gpsr=[product['sku'] for product in products if not allegro_gpsr(product)]
        add('Dane GPSR w ofertach Allegro',not missing_gpsr,'Brak kompletu dla: '+', '.join(missing_gpsr[:6]) if missing_gpsr else 'Dane producenta i bezpieczeństwa są kompletne.')
    if slug=='tiktok':
        add('Publikacja TikTok',False,'Ten kanał nie ma jeszcze aktywnej publikacji produktów.')
    return checks


@bp.get('/api/integrations/<slug>/categories')
def api_categories(slug):
    if slug not in PROVIDERS:
        abort(404)
    try:
        return jsonify(ok=True,data=connector(slug).categories())
    except ConnectorError as exc:
        return jsonify(ok=False,message=str(exc)),422


@bp.get('/api/integrations/<slug>/attributes')
def api_attributes(slug):
    if slug not in PROVIDERS:
        abort(404)
    from urllib.parse import quote
    category=request.args.get('category','').strip()
    if len(category)>200:
        abort(400)
    try:
        api=connector(slug)
        if slug=='empik':
            data=api.call('GET','/products/attributes',params={'hierarchy':category,'with_roles':'true','all_operator_attributes':'true'})
        elif slug=='inpost':
            from .connectors.inpost import require_uuid
            data=api.call('GET','/v1/categories/'+require_uuid(category,'Kategoria')+'/attributes')
        elif slug=='sellasist':
            data=api.all_items('/qualities')
        elif slug=='woocommerce':
            data=api.call('GET','/products/attributes',params={'per_page':100})
        else:
            raise ConnectorError('Słownik parametrów tego kanału nie jest dostępny w tym widoku.')
        return jsonify(ok=True,data=data)
    except ConnectorError as exc:
        return jsonify(ok=False,message=str(exc)),422


@bp.get('/products/<int:product_id>/source')
def source_download(product_id):
    p=get_product(product_id)
    if not p:
        abort(404)
    return Response(json.dumps(p['raw_source'],ensure_ascii=False,indent=2),mimetype='application/json',headers={
        'Content-Disposition':f'attachment; filename="allegro-{p["allegro_id"]}.json"'})


@bp.post('/products/<int:product_id>/link')
def link_product(product_id):
    if not get_product(product_id):
        abort(404)
    slug=request.form.get('slug','')
    remote_id=request.form.get('remote_id','').strip()
    if slug not in PROVIDERS or slug=='allegro' or not remote_id or len(remote_id)>200:
        abort(400)
    db=get_db()
    db.execute('''INSERT INTO product_channels VALUES (?,?,'outdated',?,?) ON CONFLICT(product_id,channel_slug)
        DO UPDATE SET remote_id=excluded.remote_id,status='outdated',updated_at=excluded.updated_at''',(product_id,slug,remote_id,now_iso()))
    db.execute('''INSERT INTO offer_presence(product_id,channel_slug,state,remote_id,message,checked_at)
        VALUES (?,?,'present',?,'Powiązanie ustawione ręcznie.',?) ON CONFLICT(product_id,channel_slug)
        DO UPDATE SET state='present',remote_id=excluded.remote_id,message=excluded.message,checked_at=excluded.checked_at''',
        (product_id,slug,remote_id,now_iso()))
    db.commit()
    flash('Zapisano powiązanie. Sprawdź zgodność SKU/EAN przed aktualizacją.','success')
    return redirect(url_for('main.product_detail',product_id=product_id))


@bp.get("/api/products/<int:product_id>")
def api_product(product_id: int):
    product = get_product(product_id)
    if product is None:
        return jsonify({"ok": False, "message": "Nie znaleziono produktu."}), 404
    return jsonify(product)
