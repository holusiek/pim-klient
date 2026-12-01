"""InPost vonHalsky v1 contract, based on the vendor's public SDK.

Credentials and the production API base must be issued by InPost. A successful
HTTP submission is not a completed command: all writes are reconciled below.
"""
import re
import time
import uuid
from urllib.parse import quote,urlsplit
import requests

from .live import ConnectorError,param_values,public_url,selected_match_key


def require_uuid(value,label):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError,TypeError,AttributeError) as exc:
        raise ConnectorError(label+' musi być poprawnym UUID z InPost.') from exc


def make_payload(product,mapping):
    category=require_uuid(mapping.get('category_id'),'Kategoria')
    extras=mapping.get('extra',{})
    brand=product['params'].get('Marka') or extras.get('brand')
    if not isinstance(brand,str) or not brand.strip():
        raise ConnectorError('Brak marki produktu. Uzupełnij ją w Allegro lub mapowaniu InPost.')
    tax=extras.get('tax_rate_info')
    if not isinstance(tax,str) or not tax.strip():
        raise ConnectorError('Podaj tax_rate_info zgodne z kontem InPost w danych dodatkowych mapowania. Nie przyjmujemy domyślnej stawki podatku.')
    # GPSR is product-specific legal data. Reusing one JSON blob for an entire
    # Allegro category could assign the wrong manufacturer to another product.
    # Import it from the exact source offer and stop if it cannot be converted.
    gpsr=allegro_gpsr(product)
    if not isinstance(gpsr,dict) or not gpsr:
        raise ConnectorError('Oferta Allegro nie zawiera kompletnych danych GPSR możliwych do przeniesienia do InPost (producent, e-mail i tekst bezpieczeństwa). Uzupełnij ofertę źródłową i pobierz ją ponownie.')
    attributes=[]
    mapped=mapping.get('attributes',{})
    for name,value in product['params'].items():
        # Brand and GTIN already have dedicated fields. No other source field is silently omitted.
        if name in ('Marka','EAN','EAN (GTIN)','GTIN'):
            continue
        if name not in mapped:
            raise ConnectorError('Zmapuj parametr InPost: '+name)
        attributes.append({'id':require_uuid(mapped[name],'Parametr '+name),'values':param_values(value),'lang':'pl'})
    unit=extras.get('stock_unit','UNIT')
    if unit not in ('UNIT','PAIR','SET','OTHER'):
        raise ConnectorError('Nieprawidłowa jednostka stanu InPost.')
    raw=product['raw_source']
    duration=(raw.get('delivery') or {}).get('handlingTime','')
    match=re.fullmatch(r'P(\d+)D',duration)
    days=mapping.get('dispatch_days') or (int(match.group(1)) if match else None)
    if not days or not isinstance(days,int) or not 1<=days<=365:
        raise ConnectorError('Uzupełnij czas wysyłki InPost w mapowaniu kategorii.')
    if product['status']!='active':
        raise ConnectorError('Nie publikujemy w InPost nieaktywnych ofert Allegro. Zamknięcie istniejących ofert wymaga osobnej decyzji.')
    item=dict(name=product['title'],description=product['description'],brand=brand,
        categoryId=category,sku=product['sku'],attributes=attributes)
    if product['ean']:
        item['ean']=product['ean']
    if extras.get('dimension'):
        item['dimension']=extras['dimension']
    return dict(externalId='allegro-'+product['allegro_id'],product=item,
        stock={'quantity':product['stock'],'unit':unit},
        price={'grossPrice':{'amount':product['price'],'currency':'PLN'},'taxRateInfo':tax},
        gpsr=gpsr,shippingTime={'daysToShip':days})


def allegro_gpsr(product):
    raw=product['raw_source']
    item=(raw.get('productSet') or [{}])[0]
    compliance=raw.get('_pimAllegroCompliance') or {}
    producer_ref=item.get('responsibleProducer') or {}
    producer=(compliance.get('responsibleProducers') or {}).get(producer_ref.get('id'))
    safety=item.get('safetyInformation') or {}
    if not producer or safety.get('type')!='TEXT' or not safety.get('description'):
        return None
    data=producer.get('producerData') or {}
    contact=data.get('contact') or {}
    address=data.get('address') or {}
    # InPost requires e-mail; a contact-form-only Allegro record cannot be converted safely.
    if not data.get('tradeName') or not contact.get('email'):
        return None
    manufacturer={'name':data['tradeName'],'email':contact['email']}
    if contact.get('phoneNumber'):
        manufacturer['phone']=contact['phoneNumber']
    address_parts=[address.get('street'),address.get('postalCode'),address.get('city'),address.get('countryCode')]
    if any(address_parts):
        manufacturer['unstructuredAddress']=', '.join(x for x in address_parts if x)
    person_ref=item.get('responsiblePerson') or {}
    person=(compliance.get('responsiblePersons') or {}).get(person_ref.get('id'))
    if person:
        name=(person.get('personalData') or {}).get('name')
        if name:
            manufacturer['responsiblePerson']=name
    return {'manufacturer':manufacturer,'safetyInformation':safety['description']}


def base_path(api):
    organization=require_uuid(api.credentials.get('organization_id'),'Organization ID')
    return '/v1/organizations/'+organization+'/offers'


def pages(api,path):
    for offset in range(0,100000,100):
        result=api.call('GET',path,params={'offset':offset,'limit':100})
        data=result.get('data') if isinstance(result,dict) else None
        if not isinstance(data,list):
            raise ConnectorError('InPost nie zwrócił poprawnej listy zasobów.')
        yield from data
        if len(data)<100:
            return
    raise ConnectorError('Lista InPost przekracza limit bezpiecznej paginacji.')


def wait_command(api,base,response,remote_id):
    command=response.get('commandId')
    if not command:
        raise ConnectorError('InPost nie zwrócił ID operacji. Sprawdź platformę.',uncertain=True,remote_id=remote_id)
    for _ in range(30):
        status=api.call('GET',base+'/commands/'+quote(str(command),safe=''))
        if status.get('status')=='SUCCESS':
            return
        if status.get('status')=='FAILURE':
            raise ConnectorError('InPost odrzucił operację '+str(command)+'. Sprawdź ofertę w panelu.',uncertain=True,remote_id=remote_id)
        if status.get('status')!='PENDING':
            raise ConnectorError('Nieznany status operacji InPost.',uncertain=True,remote_id=remote_id)
        time.sleep(2)
    raise ConnectorError('InPost nadal przetwarza operację '+str(command)+'. Sprawdź wynik przed ponowieniem.',uncertain=True,remote_id=remote_id)


def image_bytes(url):
    # Fetch only public HTTPS images, without cookies, credentials, redirects or environment proxies.
    # Resolve/check every image separately; never reuse provider authorization headers.
    parsed=urlsplit(url)
    if not parsed.hostname or not parsed.hostname.lower().endswith('.allegroimg.com'):
        raise ConnectorError('Zdjęcie nie pochodzi z zaufanego CDN Allegro. Sprawdź dane źródłowe.')
    public_url('https://'+parsed.netloc)
    if parsed.scheme!='https' or parsed.username or parsed.password:
        raise ConnectorError('Zdjęcia muszą mieć publiczne adresy HTTPS.')
    try:
        with requests.Session() as session:
            session.trust_env=False
            with session.get(url,timeout=(10,30),stream=True,allow_redirects=False) as response:
                if response.status_code!=200:
                    raise ConnectorError('Nie można pobrać zdjęcia Allegro. Sprawdź adres źródłowy.')
                mime=response.headers.get('Content-Type','').split(';')[0].lower()
                if mime not in ('image/jpeg','image/png','image/webp'):
                    raise ConnectorError('Obsługiwane zdjęcia to JPEG, PNG i WebP.')
                chunks=[]
                size=0
                for chunk in response.iter_content(65536):
                    size+=len(chunk)
                    if size>10*1024*1024:
                        raise ConnectorError('Zdjęcie przekracza limit transferu PIM 10 MB.')
                    chunks.append(chunk)
                if not size:
                    raise ConnectorError('Puste zdjęcie źródłowe.')
                return b''.join(chunks),mime
    except requests.RequestException as exc:
        raise ConnectorError('Nie udało się pobrać zdjęcia źródłowego.') from exc


def find_offer(api,product,payload=None):
    base=base_path(api)
    match_key=selected_match_key('inpost')
    if match_key=='ean' and not product['ean']:
        raise ConnectorError('Wybrano dopasowanie InPost po EAN, ale oferta Allegro nie ma EAN.')
    external_id=(payload or {}).get('externalId') or 'allegro-'+product['allegro_id']
    offers=[]
    for details in pages(api,base):
        offers.append(details.get('offer',{}))
    def identity(offer):
        item=offer.get('product',{})
        return {'sku':item.get('sku'),'ean':item.get('ean'),'allegro_id':offer.get('externalId')}[match_key]
    wanted={'sku':product['sku'],'ean':product['ean'],'allegro_id':external_id}[match_key]
    matched=[offer for offer in offers if identity(offer)==wanted]
    if len(matched)>1:
        raise ConnectorError('Wybrany identyfikator nie jest unikalny w InPost. Nie wysłano zmian.')
    found=matched[0] if matched else None
    for offer in offers:
        if found and str(offer.get('id'))==str(found.get('id')):
            continue
        item=offer.get('product',{})
        if item.get('sku')==product['sku'] or (product['ean'] and item.get('ean')==product['ean']):
            raise ConnectorError('SKU lub EAN należy w InPost do innej oferty niż wskazuje wybrany klucz dopasowania.')
    return found


def sync_offer(api,product,mode,mapping,remote_id=None,validate_only=False):
    payload=make_payload(product,mapping)
    base=base_path(api)
    match_key=selected_match_key('inpost')
    wanted={'sku':product['sku'],'ean':product['ean'],'allegro_id':payload['externalId']}[match_key]
    matched=find_offer(api,product,payload)
    found=matched.get('id') if matched else None
    if remote_id and found and str(remote_id)!=str(found):
        raise ConnectorError('Zapisane powiązanie InPost wskazuje inny produkt niż wybrany identyfikator.')
    remote_id=remote_id or found
    if mode=='publish' and remote_id:
        raise ConnectorError('Oferta już istnieje w InPost. Wybierz aktualizację.')
    if mode=='update' and not remote_id:
        raise ConnectorError('Nie znaleziono oferty InPost. Najpierw wystaw nową lub zapisz powiązanie.')
    if remote_id:
        current=api.call('GET',base+'/'+quote(remote_id,safe='')).get('offer',{})
        item=current.get('product',{})
        current_identity={'sku':item.get('sku'),'ean':item.get('ean'),'allegro_id':current.get('externalId')}[match_key]
        if current_identity!=wanted:
            raise ConnectorError('Powiązana oferta InPost ma inny wybrany identyfikator.')
        if current.get('externalId') and current['externalId']!=payload['externalId']:
            payload.pop('externalId')  # InPost externalId is immutable once assigned.
    api.call('GET','/v1/categories/'+payload['product']['categoryId']+'/attributes')
    if validate_only:
        return dict(remote_id=remote_id,operation=mode,payload=payload,images=product['images'])
    # All image downloads finish before the first marketplace write.
    if len(product['images'])>30:
        raise ConnectorError('Oferta ma więcej niż 30 zdjęć. Wymaga osobnej weryfikacji limitów InPost.')
    images=[image_bytes(url) for url in product['images']]
    written=False
    try:
        old=list(pages(api,base+'/'+quote(remote_id,safe='')+'/attachments')) if remote_id else []
        result=api.call('PATCH' if remote_id else 'POST',base+('/'+quote(remote_id,safe='') if remote_id else ''),json=payload)
        written=True
        remote_id=remote_id or result.get('offerId')
        if not remote_id:
            raise ConnectorError('InPost nie potwierdził ID oferty.',uncertain=True)
        wait_command(api,base,result,remote_id)
        path=base+'/'+quote(remote_id,safe='')+'/attachments'
        for index,(content,mime) in enumerate(images,1):
            extension={'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}[mime]
            result=api.call('POST',path,params={'attachmentType':'IMAGE'},files={'file':(f'allegro-{index}.{extension}',content,mime)})
            wait_command(api,base,result,remote_id)
        # Remove only previously-read image attachments; keep manuals, certificates and other files.
        for attachment in old:
            if attachment.get('attachmentType')=='IMAGE':
                api.call('DELETE',path+'/'+quote(attachment['id'],safe=''))
        actual=api.call('GET',base+'/'+quote(remote_id,safe='')).get('offer',{})
        for key in ('name','description','sku','categoryId','brand'):
            if actual.get('product',{}).get(key)!=payload['product'][key]:
                raise ConnectorError('InPost nie potwierdził zgodności pola '+key+'.',uncertain=True)
        if actual.get('stock')!=payload['stock'] or actual.get('price',{}).get('grossPrice')!=payload['price']['grossPrice']:
            raise ConnectorError('InPost nie potwierdził ceny lub stanu.',uncertain=True)
        if actual.get('status')=='REJECTED':
            raise ConnectorError('InPost odrzucił ofertę po przetworzeniu.',uncertain=True)
        return remote_id
    except ConnectorError as exc:
        if written or exc.uncertain:
            raise ConnectorError(str(exc),uncertain=True,remote_id=remote_id) from exc
        raise
