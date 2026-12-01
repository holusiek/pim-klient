from __future__ import annotations

import json
import hashlib
import html
from datetime import datetime
from typing import Any

from .connectors.live import connector, ConnectorError
from .db import get_db, now_iso


def row_to_product(row) -> dict[str, Any]:
    product = dict(row)
    for field in ("params_json", "images_json", "issues_json", "raw_source_json"):
        product[field.removesuffix("_json")] = json.loads(product.pop(field))
    product["category_leaf"] = product["category"].split(" / ")[-1]
    product["initials"] = "".join(word[0] for word in product["title"].split()[:2]).upper()
    return product


def list_products(search: str = "", status: str = "all", channel: str = "all", publication: str = "all") -> list[dict[str, Any]]:
    db = get_db()
    query = "SELECT DISTINCT p.* FROM products p"
    args: list[Any] = []
    clauses = []
    if channel != "all":
        query += " LEFT JOIN product_channels pc ON pc.product_id = p.id AND pc.channel_slug = ?"
        query += " LEFT JOIN offer_presence op ON op.product_id = p.id AND op.channel_slug = ?"
        args.extend([channel,channel])
        if publication == 'published':
            clauses.append("op.state='present'")
        elif publication == 'missing':
            clauses.append("op.state='missing'")
        elif publication == 'unknown':
            clauses.append("op.state IS NULL OR op.state='error'")
        elif publication == 'attention':
            clauses.append("pc.status IN ('blocked','uncertain','outdated','review','sending')")
    if search:
        clauses.append("(p.title LIKE ? OR p.sku LIKE ? OR p.ean LIKE ? OR p.allegro_id LIKE ?)")
        token = f"%{search}%"
        args.extend([token, token, token, token])
    if status != "all":
        clauses.append("p.status = ?")
        args.append(status)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY p.updated_at DESC"
    products=[row_to_product(row) for row in db.execute(query, args).fetchall()]
    if products:
        ids=[p['id'] for p in products]
        placeholders=','.join('?' for _ in ids)
        states={product_id:{} for product_id in ids}
        for row in db.execute('SELECT product_id,channel_slug,status,remote_id FROM product_channels WHERE product_id IN ('+placeholders+')',ids):
            states[row['product_id']][row['channel_slug']]={'status':row['status'],'remote_id':row['remote_id']}
        for row in db.execute('SELECT product_id,channel_slug,state,remote_id,message,checked_at FROM offer_presence WHERE product_id IN ('+placeholders+')',ids):
            item=states[row['product_id']].setdefault(row['channel_slug'],{})
            item.update(presence=row['state'],presence_remote_id=row['remote_id'],presence_message=row['message'],presence_checked_at=row['checked_at'])
        for product in products:
            product['channel_statuses']=states[product['id']]
    return products


MATCH_OPTIONS={
    'empik':(('sku','SKU'),),
    'erli':(('allegro_id','ID oferty Allegro'),),
    'inpost':(('sku','SKU'),('ean','EAN'),('allegro_id','ID oferty Allegro')),
    'woocommerce':(('sku','SKU'),('ean','EAN')),
    'sellasist':(('sku','SKU'),('ean','EAN')),
    'tiktok':(('sku','SKU'),),
}


def get_match_key(slug):
    row=get_db().execute('SELECT match_key FROM channel_settings WHERE slug=?',(slug,)).fetchone()
    allowed={key for key,_label in MATCH_OPTIONS.get(slug,())}
    return row['match_key'] if row and row['match_key'] in allowed else next(iter(allowed),'sku')


def get_matching_settings():
    db=get_db()
    channels={row['slug']:dict(row) for row in db.execute("SELECT slug,name,color FROM channels WHERE slug!='allegro'")}
    result=[]
    for slug,options in MATCH_OPTIONS.items():
        item=channels[slug]
        item.update(options=options,match_key=get_match_key(slug))
        result.append(item)
    return result


def check_offer_presence(product_ids,channel_slugs):
    db=get_db()
    results=[]
    for product_id in product_ids:
        product=get_product(product_id)
        if not product:
            continue
        for slug in channel_slugs:
            timestamp=now_iso()
            try:
                remote_id=connector(slug).lookup(product)
                state='present' if remote_id else 'missing'
                message='Oferta została znaleziona.' if remote_id else 'Nie znaleziono oferty po ustawionym identyfikatorze.'
                if remote_id:
                    linked=db.execute('SELECT remote_id,status FROM product_channels WHERE product_id=? AND channel_slug=?',(product_id,slug)).fetchone()
                    if linked and linked['remote_id'] and str(linked['remote_id'])!=str(remote_id):
                        raise ConnectorError('Znalezione ID różni się od zapisanego powiązania. Sprawdź ofertę ręcznie.')
                    db.execute('''INSERT INTO product_channels(product_id,channel_slug,status,remote_id,updated_at)
                        VALUES (?,?,'outdated',?,?) ON CONFLICT(product_id,channel_slug) DO UPDATE SET
                        remote_id=COALESCE(product_channels.remote_id,excluded.remote_id),updated_at=excluded.updated_at''',
                        (product_id,slug,str(remote_id),timestamp))
            except ConnectorError as exc:
                remote_id=None
                state='error'
                message=str(exc)
            db.execute('''INSERT INTO offer_presence(product_id,channel_slug,state,remote_id,message,checked_at)
                VALUES (?,?,?,?,?,?) ON CONFLICT(product_id,channel_slug) DO UPDATE SET
                state=excluded.state,remote_id=excluded.remote_id,message=excluded.message,checked_at=excluded.checked_at''',
                (product_id,slug,state,str(remote_id) if remote_id else None,message,timestamp))
            db.commit()
            results.append({'product_id':product_id,'channel':slug,'state':state,'remote_id':remote_id,'message':message,'ok':state!='error'})
    return {'ok':all(item['ok'] for item in results),'processed':len(results),'results':results,
        'message':f'Sprawdzono {len(results)} powiązań ofert.'}


def get_product(product_id: int) -> dict[str, Any] | None:
    db = get_db()
    row = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        return None
    product = row_to_product(row)
    product["channels"] = [dict(item) for item in db.execute(
        """
        SELECT c.slug, c.name, c.color, c.state, pc.status, pc.remote_id, pc.updated_at
        FROM channels c LEFT JOIN product_channels pc
          ON pc.channel_slug = c.slug AND pc.product_id = ?
        WHERE c.slug != 'allegro' ORDER BY c.rowid
        """, (product_id,)
    ).fetchall()]
    return product


def get_channels() -> list[dict[str, Any]]:
    db = get_db()
    channels = []
    for row in db.execute("SELECT * FROM channels ORDER BY rowid"):
        channel = dict(row)
        channel["product_count"] = db.execute(
            "SELECT COUNT(*) FROM product_channels WHERE channel_slug = ?", (channel["slug"],)
        ).fetchone()[0]
        channel["issue_count"] = db.execute(
            "SELECT COUNT(*) FROM product_channels WHERE channel_slug = ? AND status IN ('blocked', 'outdated', 'uncertain', 'review')",
            (channel["slug"],),
        ).fetchone()[0]
        count = db.execute("SELECT COUNT(*) FROM product_channels WHERE channel_slug=? AND status='synced'",(channel['slug'],)).fetchone()[0]
        channel['coverage'] = round(100*count/channel['product_count']) if channel['product_count'] else 0
        channels.append(channel)
    return channels


def get_dashboard() -> dict[str, Any]:
    db = get_db()
    total = db.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    active = db.execute("SELECT COUNT(*) FROM products WHERE status = 'active'").fetchone()[0]
    issues = db.execute("SELECT COUNT(*) FROM products WHERE quality < 90 OR status = 'attention'").fetchone()[0]
    synced = db.execute("SELECT COUNT(*) FROM product_channels WHERE status = 'synced'").fetchone()[0]
    possible = db.execute("SELECT COUNT(*) FROM product_channels").fetchone()[0]
    activities = [dict(row) for row in db.execute(
        """
        SELECT a.*, p.title, p.sku, c.name AS channel_name
        FROM activities a
        LEFT JOIN products p ON p.id = a.product_id
        LEFT JOIN channels c ON c.slug = a.channel_slug
        ORDER BY a.created_at DESC LIMIT 6
        """
    ).fetchall()]
    return {
        "total": total,
        "active": active,
        "issues": issues,
        "synced_percent": round((synced / possible) * 100) if possible else 0,
        "activities": activities,
    }


def import_from_allegro() -> dict[str, Any]:
    db = get_db()
    api = connector('allegro')
    imported = changed = offset = 0
    categories = {}
    definitions = {}
    compliance = {'producers':{},'persons':{}}
    while True:
        page = api.call('GET','/sale/offers',params={'limit':100,'offset':offset})
        offers = page.get('offers')
        if not isinstance(offers,list):
            raise ConnectorError('Allegro nie zwróciło listy ofert.')
        for offer in offers:
            raw = api.call('GET','/sale/product-offers/'+str(offer['id']))
            if not raw.get('id') or not raw.get('name'):
                raise ConnectorError('Brak wymaganych danych oferty Allegro.')
            category_id = str((raw.get('category') or {}).get('id',''))
            if category_id and category_id not in categories:
                cat = api.call('GET','/sale/categories/'+category_id)
                categories[category_id] = cat.get('name',category_id)
                definitions[category_id] = api.call('GET','/sale/categories/'+category_id+'/parameters').get('parameters',[])
            enrich_compliance(api,raw,compliance)
            changed += upsert_allegro(raw,categories.get(category_id,category_id),definitions.get(category_id,[]))
            imported += 1
        offset += len(offers)
        if len(offers)<100:
            break
        if offset>=100000:
            raise ConnectorError('Osiągnięto limit paginacji Allegro. Import wymaga podziału na zakresy.')
    message = f'Pobrano {imported} ofert z Allegro. Nowych lub zmienionych: {changed}.'
    db.execute("INSERT INTO activities(action,channel_slug,status,message,created_at) VALUES ('import','allegro','success',?,?)",(message,now_iso()))
    db.commit()
    return {'ok':True,'imported':imported,'changed':changed,'message':message}


def enrich_compliance(api,raw,cache):
    """Resolve offer-level Allegro GPSR references without inventing legal data."""
    enrichment={'responsibleProducers':{},'responsiblePersons':{}}
    for item in raw.get('productSet') or []:
        for source,key,path in (
            ('responsibleProducer','responsibleProducers','/sale/responsible-producers/'),
            ('responsiblePerson','responsiblePersons','/sale/responsible-persons/')):
            reference=item.get(source) or {}
            identifier=reference.get('id') if isinstance(reference,dict) else None
            if not identifier:
                continue
            cache_key='producers' if source=='responsibleProducer' else 'persons'
            if identifier not in cache[cache_key]:
                cache[cache_key][identifier]=api.call('GET',path+str(identifier))
            enrichment[key][identifier]=cache[cache_key][identifier]
    if enrichment['responsibleProducers'] or enrichment['responsiblePersons']:
        raw['_pimAllegroCompliance']=enrichment


def upsert_allegro(raw, category, definitions=None):
    db = get_db()
    digest = hashlib.sha256(json.dumps(raw,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    old = db.execute('SELECT id,source_hash FROM products WHERE allegro_id=?',(str(raw['id']),)).fetchone()
    if old and old['source_hash']==digest:
        return 0
    all_params = list(raw.get('parameters') or [])
    for item in raw.get('productSet') or []:
        all_params += (item.get('product') or {}).get('parameters') or []
    params = {}
    unresolved = []
    definitions = {str(d['id']):d for d in definitions or []}
    ean = ''
    for item in all_params:
        definition = definitions.get(str(item.get('id')), {})
        name = item.get('name') or definition.get('name') or str(item.get('id',''))
        values = item.get('values') or item.get('valuesLabels') or []
        if not values and item.get('valuesIds'):
            dictionary = {str(d['id']):d['value'] for d in definition.get('dictionary',[])}
            values = [dictionary[str(v)] for v in item['valuesIds'] if str(v) in dictionary]
            if len(values)!=len(item['valuesIds']):
                unresolved.append('Nierozpoznane wartości parametru: '+name)
        if isinstance(values,dict):
            values = list(values.values())
        value = [str(v) for v in values] if len(values)>1 else str(values[0]) if values else ''
        if item.get('rangeValue'):
            value = ' – '.join(str(v) for v in item['rangeValue'].values())
        if value:
            params[name] = value
        elif not item.get('valuesIds'):
            unresolved.append('Brak wartości parametru: '+name)
        if str(item.get('id'))=='225693' or name.lower() in ('ean','ean (gtin)','gtin'):
            ean = str(values[0]) if values else ''
    images = [item if isinstance(item,str) else item.get('url','') for item in raw.get('images') or []]
    images = [url for url in images if urlsplit_safe(url)]
    description = []
    for section in (raw.get('description') or {}).get('sections',[]):
        for item in section.get('items',[]):
            if item.get('type')=='TEXT':
                description.append(item.get('content',''))
            elif item.get('type')=='IMAGE' and urlsplit_safe(item.get('url','')):
                description.append('<img src="'+html.escape(item['url'],quote=True)+'" alt="">')
    sku = str((raw.get('external') or {}).get('id') or '')
    price = (raw.get('sellingMode') or {}).get('price') or {}
    issues = unresolved
    for ok, message in [(sku,'Brak SKU w Allegro'),(ean,'Brak EAN'),(images,'Brak zdjęć'),(description,'Brak opisu'),(price.get('amount'),'Brak ceny kup teraz')]:
        if not ok:
            issues.append(message)
    status = 'active' if (raw.get('publication') or {}).get('status')=='ACTIVE' else 'paused'
    values = dict(allegro_id=str(raw['id']),sku=sku,ean=ean,title=raw['name'],category=category,
        price=float(price.get('amount') or 0),stock=int((raw.get('stock') or {}).get('available') or 0),
        status=status,quality=max(0,100-20*len(issues)),description='\n'.join(description),
        params_json=json.dumps(params,ensure_ascii=False),images_json=json.dumps(images),
        issues_json=json.dumps(issues,ensure_ascii=False),source_hash=digest,
        raw_source_json=json.dumps(raw,ensure_ascii=False),updated_at=now_iso())
    keys = list(values)
    db.execute('INSERT INTO products ('+','.join(keys)+') VALUES ('+','.join('?' for _ in keys)+') ON CONFLICT(allegro_id) DO UPDATE SET '+','.join(k+'=excluded.'+k for k in keys if k!='allegro_id'),list(values.values()))
    if old:
        db.execute("UPDATE product_channels SET status='outdated' WHERE product_id=? AND status='synced'",(old['id'],))
    db.commit()
    return 1


def urlsplit_safe(url):
    from urllib.parse import urlsplit
    return isinstance(url,str) and urlsplit(url).scheme in ('https','http') and bool(urlsplit(url).hostname)


def get_mapping(slug, category):
    row = get_db().execute('SELECT config_json FROM mappings WHERE slug=? AND category=?',(slug,category)).fetchone()
    return json.loads(row['config_json']) if row else {}


def sync_products(product_ids: list[int], channel_slugs: list[str], mode: str) -> dict[str, Any]:
    db = get_db()
    results = []
    valid_channels = {
        row["slug"]: row["name"] for row in db.execute(
            "SELECT slug, name FROM channels WHERE active = 1 AND slug != 'allegro'"
        )
    }
    for product_id in product_ids:
        product = get_product(product_id)
        if product is None:
            continue
        for slug in channel_slugs:
            if slug not in valid_channels:
                continue
            ok, remote_id, status = False, None, 'blocked'
            previous = db.execute('SELECT * FROM product_channels WHERE product_id=? AND channel_slug=?',(product_id,slug)).fetchone()
            try:
                if previous and previous['status'] in ('uncertain','sending'):
                    raise ConnectorError('Wynik poprzedniego zapisu jest niepewny. Sprawdź platformę i potwierdź powiązanie w szczegółach oferty.',uncertain=True)
                mapping = get_mapping(slug,str(product['raw_source'].get('category',{}).get('id','')))
                api = connector(slug)
                api.payload(product,mapping)
                db.execute("""INSERT INTO product_channels VALUES (?,?,'sending',?,?)
                    ON CONFLICT(product_id,channel_slug) DO UPDATE SET status='sending',updated_at=excluded.updated_at""",
                    (product_id,slug,previous['remote_id'] if previous else None,now_iso()))
                db.commit()
                remote_id = api.sync(product,mode,mapping,previous['remote_id'] if previous else None)
                ok, status, message = True, 'synced', valid_channels[slug]+': API potwierdziło zapis oferty.'
                if isinstance(remote_id,dict):
                    outcome=remote_id
                    remote_id=outcome.get('remote_id')
                    status=outcome['status']
                    message=outcome['message']
                    ok=status in ('synced','review')
            except ConnectorError as exc:
                status = 'uncertain' if exc.uncertain else 'blocked'
                remote_id = exc.remote_id or remote_id
                message = str(exc)
            timestamp = now_iso()
            db.execute(
                """
                INSERT INTO product_channels (product_id, channel_slug, status, remote_id, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(product_id, channel_slug) DO UPDATE SET
                    status = excluded.status,
                    remote_id = COALESCE(excluded.remote_id, product_channels.remote_id),
                    updated_at = excluded.updated_at
                """,
                (product_id, slug, status, remote_id, timestamp),
            )
            if ok and remote_id:
                db.execute('''INSERT INTO offer_presence(product_id,channel_slug,state,remote_id,message,checked_at)
                    VALUES (?,?,'present',?,'API potwierdziło zapis oferty.',?) ON CONFLICT(product_id,channel_slug)
                    DO UPDATE SET state='present',remote_id=excluded.remote_id,message=excluded.message,checked_at=excluded.checked_at''',
                    (product_id,slug,str(remote_id),timestamp))
            db.execute(
                "INSERT INTO activities (action, channel_slug, product_id, status, message, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (mode, slug, product_id, "success" if ok else "error", message, timestamp),
            )
            db.commit()
            results.append({"product_id": product_id, "channel": slug, "ok": ok, "message": message,'status':status})
    db.commit()
    succeeded = sum(1 for item in results if item["ok"])
    return {"ok": succeeded == len(results), "processed": len(results), "succeeded": succeeded, "results": results}


def relative_time(value: str) -> str:
    moment = datetime.fromisoformat(value)
    delta = datetime.now().astimezone() - moment
    seconds = int(delta.total_seconds())
    if seconds < 60:
        return "przed chwilą"
    if seconds < 3600:
        return f"{seconds // 60} min temu"
    if seconds < 86400:
        return f"{seconds // 3600} godz. temu"
    return f"{seconds // 86400} dni temu"
