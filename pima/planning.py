"""Two-step publication: inspect without writes, then explicitly confirm a short-lived plan."""
import hashlib
import json
import time
import uuid

from .db import get_db
from .service import get_product,get_mapping,sync_products
from .connectors.live import connector,ConnectorError


def fingerprint(product_id,slug):
    db=get_db()
    product=get_product(product_id)
    if not product:
        return ''
    credentials=db.execute('SELECT secret FROM connections WHERE slug=?',(slug,)).fetchone()
    mapped=get_mapping(slug,str(product['raw_source'].get('category',{}).get('id','')))
    linked=db.execute('SELECT status,remote_id FROM product_channels WHERE product_id=? AND channel_slug=?',(product_id,slug)).fetchone()
    settings=db.execute('SELECT match_key,updated_at FROM channel_settings WHERE slug=?',(slug,)).fetchone()
    state=[product['source_hash'],mapped,list(linked) if linked else None,list(settings) if settings else None]
    material=json.dumps(state,sort_keys=True).encode()+(credentials['secret'] if credentials else b'')
    return hashlib.sha256(material).hexdigest()


def prepare_plan(ids,slugs,mode):
    results=[]
    eligible=[]
    db=get_db()
    for product_id in ids:
        product=get_product(product_id)
        for slug in slugs:
            row={'product_id':product_id,'channel':slug,'title':product['title'],'ok':False}
            try:
                linked=db.execute('SELECT * FROM product_channels WHERE product_id=? AND channel_slug=?',(product_id,slug)).fetchone()
                if linked and linked['status'] in ('sending','uncertain'):
                    raise ConnectorError('Sprawdź wynik poprzedniego zapisu i potwierdź powiązanie oferty.')
                mapping=get_mapping(slug,str(product['raw_source'].get('category',{}).get('id','')))
                preview=connector(slug).sync(product,mode,mapping,linked['remote_id'] if linked else None,validate_only=True)
                row.update(ok=True,message=preview.get('warning') or 'Sprawdzenie zakończone. Nie wysłano zmian.',preview=preview)
                eligible.append(dict(product_id=product_id,channel=slug,fingerprint=fingerprint(product_id,slug)))
            except ConnectorError as exc:
                row['message']=str(exc)
            results.append(row)
    plan_id=str(uuid.uuid4())
    db.execute('INSERT INTO plans(id,mode,operations_json,expires_at) VALUES (?,?,?,?)',
        (plan_id,mode,json.dumps(eligible),time.time()+900))
    db.commit()
    return dict(ok=True,plan_id=plan_id,results=results,eligible=len(eligible),processed=len(results))


def execute_plan(plan_id):
    db=get_db()
    # A confirmation cannot be replayed, even after a worker/server failure.
    row=db.execute('SELECT * FROM plans WHERE id=?',(plan_id,)).fetchone()
    if not row or row['consumed'] or row['expires_at']<time.time():
        raise ConnectorError('Plan wygasł albo został już użyty. Uruchom ponownie sprawdzenie ofert.')
    cursor=db.execute('UPDATE plans SET consumed=1 WHERE id=? AND consumed=0',(plan_id,))
    db.commit()
    if cursor.rowcount!=1:
        raise ConnectorError('Ten plan został już uruchomiony.')
    results=[]
    for op in json.loads(row['operations_json']):
        product_id,slug=op['product_id'],op['channel']
        if fingerprint(product_id,slug)!=op['fingerprint']:
            results.append(dict(product_id=product_id,channel=slug,ok=False,status='blocked',message='Dane, połączenie lub mapowanie zmieniły się od sprawdzenia. Nie wysłano zmian.'))
            continue
        result=sync_products([product_id],[slug],row['mode'])
        results.extend(result['results'])
    succeeded=sum(r['ok'] for r in results)
    return dict(ok=succeeded==len(results),succeeded=succeeded,processed=len(results),results=results)
