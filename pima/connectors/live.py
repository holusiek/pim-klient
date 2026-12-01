from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import socket
import time
from decimal import Decimal
from urllib.parse import quote, urlsplit

import requests
from flask import has_app_context

from ..db import get_db
from ..integrations import load_credentials, save_credentials


class ConnectorError(Exception):
    def __init__(self, message, status=None, uncertain=False, remote_id=None):
        super().__init__(message)
        self.status = status
        self.uncertain = uncertain
        self.remote_id = remote_id


def selected_match_key(slug):
    defaults={'empik':'sku','erli':'allegro_id','inpost':'sku','woocommerce':'sku','sellasist':'sku','tiktok':'sku'}
    allowed={'empik':{'sku'},'erli':{'allegro_id'},'inpost':{'sku','ean','allegro_id'},
        'woocommerce':{'sku','ean'},'sellasist':{'sku','ean'},'tiktok':{'sku'}}
    row=get_db().execute('SELECT match_key FROM channel_settings WHERE slug=?',(slug,)).fetchone() if has_app_context() else None
    value=row['match_key'] if row else defaults.get(slug,'sku')
    return value if value in allowed.get(slug,{'sku'}) else defaults.get(slug,'sku')


def public_url(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ConnectorError('Nieprawidłowy adres API.') from exc
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or port not in (None,443):
        raise ConnectorError('Podaj pełny adres HTTPS bez loginu, hasła, parametrów i niestandardowego portu.')
    try:
        addresses = socket.getaddrinfo(parsed.hostname,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise ConnectorError('Adres API musi wskazywać publiczny serwer HTTPS.')
    except (socket.gaierror, ValueError) as exc:
        raise ConnectorError('Nie można rozpoznać adresu serwera.') from exc
    return url.rstrip('/')


def validate_config(slug, config):
    if slug in ('woocommerce','sellasist','inpost'):
        key = 'api_url' if slug == 'inpost' else 'store_url'
        config[key] = public_url(config.get(key,''))
        host = urlsplit(config[key]).hostname
        if slug == 'sellasist' and not host.endswith('.sellasist.pl'):
            raise ConnectorError('Adres Sellasist musi kończyć się na .sellasist.pl.')
        if slug == 'inpost' and not host.endswith('.inpost-group.com'):
            raise ConnectorError('Wprowadź adres API w domenie inpost-group.com przydzielony przez InPost.')


def request_json(method, url, **kwargs):
    headers = {'Accept':'application/json','User-Agent':'PIM/1.0'}
    headers.update(kwargs.pop('headers',{}))
    try:
        response = requests.request(method, url, headers=headers, timeout=(10,45), allow_redirects=False, **kwargs)
    except requests.RequestException as exc:
        raise ConnectorError('Brak odpowiedzi API. Sprawdź połączenie. Wynik wysłanej operacji może wymagać sprawdzenia w panelu platformy.', uncertain=method!='GET') from exc
    if not 200 <= response.status_code < 300:
        descriptions = {401:'Nieprawidłowy lub wygasły klucz/token.',403:'Brak uprawnień do zasobu.',404:'Zasób nie istnieje.',429:'Limit zapytań API. Spróbuj później.'}
        # Never echo provider bodies: some services include request headers or secrets in errors.
        raise ConnectorError(f'API HTTP {response.status_code}: '+descriptions.get(response.status_code,'Platforma odrzuciła żądanie. Sprawdź wymagania i konfigurację.'),
            status=response.status_code, uncertain=response.status_code>=500 and method!='GET')
    if response.status_code == 204:
        return {}
    try:
        payload = response.json()
    except ValueError as exc:
        raise ConnectorError('API zwróciło nieprawidłową odpowiedź zamiast JSON.', uncertain=method!='GET') from exc
    if isinstance(payload,dict) and payload.get('errors'):
        raise ConnectorError('API zgłosiło błędy danych. Sprawdź mapowanie i wymagania kategorii.', uncertain=method!='GET')
    if isinstance(payload,dict) and payload.get('status') == 'error':
        raise ConnectorError('API zgłosiło błąd operacji.',uncertain=method!='GET')
    return payload


class Connector:
    def __init__(self, slug):
        self.slug = slug
        self.credentials = load_credentials(slug)
        if not self.credentials:
            raise ConnectorError('Najpierw podłącz konto w Integracjach.')
        validate_config(slug,self.credentials)

    def token(self):
        c = self.credentials
        if c.get('expires_at', time.time()+600) < time.time()+120:
            if not c.get('refresh_token'):
                raise ConnectorError('Token wygasł. Połącz konto ponownie.')
            if self.slug == 'allegro':
                result = request_json('POST','https://allegro.pl/auth/oauth/token',
                    auth=(os.environ.get('ALLEGRO_CLIENT_ID',''),os.environ.get('ALLEGRO_CLIENT_SECRET','')),
                    data=dict(grant_type='refresh_token',refresh_token=c['refresh_token']))
            elif self.slug == 'tiktok':
                response = request_json('GET','https://auth.tiktok-shops.com/api/v2/token/refresh',params=dict(
                    app_key=os.environ.get('TIKTOK_APP_KEY',''),app_secret=os.environ.get('TIKTOK_APP_SECRET',''),
                    refresh_token=c['refresh_token'],grant_type='refresh_token'))
                if response.get('code') != 0:
                    raise ConnectorError('Nie udało się odnowić tokenu TikTok. Połącz konto ponownie.')
                result = response['data']
            else:
                raise ConnectorError('Token wygasł. Uzupełnij nowy token w Integracjach.')
            c.update(result)
            c['expires_at'] = result.get('access_token_expire_in') or time.time()+result.get('expires_in',3600)
            save_credentials(self.slug,c)
        return c.get('access_token','')

    def call(self, method, path, **kwargs):
        c = self.credentials
        headers = kwargs.pop('headers',{})
        if self.slug == 'allegro':
            base = 'https://api.allegro.pl'
            headers.update(Authorization='Bearer '+self.token(), Accept='application/vnd.allegro.public.v1+json')
        elif self.slug == 'erli':
            base = 'https://erli.pl/svc/shop-api'
            headers['Authorization'] = 'Bearer '+c['api_key']
        elif self.slug == 'empik':
            base = 'https://marketplace.empik.com/api'
            headers['Authorization'] = c['api_key']
            if c.get('shop_id'):
                kwargs.setdefault('params',{})['shop_id'] = c['shop_id']
        elif self.slug == 'woocommerce':
            base = c['store_url']+'/wp-json/wc/v3'
            kwargs['auth'] = (c['consumer_key'],c['consumer_secret'])
        elif self.slug == 'sellasist':
            base = c['store_url']+'/api/v1'
            headers['apiKey'] = c['api_key']
        elif self.slug == 'inpost':
            base = c['api_url']
            headers.update(Authorization='Bearer '+self.token(), **{'Accept-Language':'pl'})
        else:
            base = 'https://open-api.tiktokglobalshop.com'
            token = self.token()
            params = kwargs.setdefault('params',{})
            if path.startswith('/product/'):
                shop_cipher = c.get('shop_cipher')
                if not shop_cipher:
                    raise ConnectorError('Wybierz sklep TikTok Shop w konfiguracji połączenia.')
                params.setdefault('shop_cipher',shop_cipher)
            params.update(app_key=os.environ.get('TIKTOK_APP_KEY',''),timestamp=int(time.time()))
            secret = os.environ.get('TIKTOK_APP_SECRET','')
            if not params['app_key'] or not secret:
                raise ConnectorError('Brak konfiguracji aplikacji TikTok Shop po stronie serwera.')
            material = path+''.join(str(k)+str(params[k]) for k in sorted(params) if k not in ('sign','access_token'))
            if 'json' in kwargs:
                body = json.dumps(kwargs.pop('json'),separators=(',',':'),ensure_ascii=False)
                kwargs['data'] = body.encode()
                material += body
            params['sign'] = hmac.new(secret.encode(),(secret+material+secret).encode(),hashlib.sha256).hexdigest()
            headers.update({'x-tts-access-token':token,'Content-Type':'application/json'})
        result = request_json(method,base+path,headers=headers,**kwargs)
        if self.slug == 'tiktok' and (not isinstance(result,dict) or result.get('code') != 0):
            raise ConnectorError('TikTok odrzucił żądanie. Sprawdź uprawnienia aplikacji i token.',uncertain=method!='GET')
        return result

    def test(self):
        path, params = {
            'allegro':('/me',{}), 'erli':('/me',{}), 'empik':('/account',{}),
            'woocommerce':('/products',{'per_page':1}), 'sellasist':('/products',{'limit':1}),
            'inpost':('/v1/organizations/'+quote(self.credentials.get('organization_id',''),safe='')+'/offers',{'limit':1}),
            'tiktok':('/authorization/202309/shops',{}),
        }[self.slug]
        data = self.call('GET',path,params=params)
        if self.slug in ('allegro','erli','empik') and not isinstance(data,dict):
            raise ConnectorError('Nieprawidłowy format danych konta.')
        if self.slug in ('woocommerce','sellasist') and not isinstance(data,list):
            raise ConnectorError('API nie zwróciło listy produktów.')
        if self.slug == 'tiktok':
            c = self.credentials
            shops = data.get('data',{}).get('shops',[])
            if not shops:
                raise ConnectorError('Autoryzacja nie udostępniła żadnego sklepu.')
            normalized=[]
            for shop in shops:
                cipher=shop.get('cipher')
                if cipher:
                    normalized.append({'cipher':str(cipher),'name':str(shop.get('name') or shop.get('id') or 'Sklep TikTok')[:200]})
            if not normalized:
                raise ConnectorError('TikTok nie zwrócił identyfikatora żadnego sklepu.')
            c['shops']=normalized
            if len(normalized)==1:
                c['shop_cipher']=normalized[0]['cipher']
            elif c.get('shop_cipher') not in {item['cipher'] for item in normalized}:
                c.pop('shop_cipher',None)
            save_credentials(self.slug,c)
            if not c.get('shop_cipher'):
                return 'Potwierdzono konto. Wybierz konkretny sklep TikTok w konfiguracji połączenia.'
        return 'Potwierdzono dostęp do konta przez API. Uprawnienia zapisu zostaną sprawdzone podczas publikacji.'

    def categories(self):
        paths = {'allegro':'/sale/categories','woocommerce':'/products/categories','empik':'/hierarchies',
            'sellasist':'/categories','inpost':'/v1/categories','tiktok':'/product/202309/categories'}
        if self.slug not in paths:
            raise ConnectorError('ERLI przyjmuje kategorie źródłowe Allegro. Dopasowanie sprawdzisz w panelu ERLI.')
        return self.call('GET',paths[self.slug])

    def payload(self, product, mapping):
        p = product
        raw = p['raw_source']
        price = raw.get('sellingMode',{}).get('price') or {}
        if price.get('currency','PLN') != 'PLN':
            raise ConnectorError('Obsługiwana jest waluta PLN. Ustaw regułę przeliczenia przed publikacją.')
        if len(raw.get('productSet',[])) > 1:
            raise ConnectorError('Zestaw wielu produktów wymaga osobnego mapowania. Nie wysłano oferty.')
        category = mapping.get('category_id')
        if not p['sku'] or not p['title'] or not p['images']:
            raise ConnectorError('Uzupełnij SKU, tytuł i zdjęcia w Allegro, następnie ponów import.')
        if p['price'] <= 0 or p['stock'] < 0 or not p['description']:
            raise ConnectorError('Oferta wymaga dodatniej ceny, opisu oraz prawidłowego stanu magazynowego.')
        if any('parametr' in issue.lower() for issue in p.get('issues',[])):
            raise ConnectorError('Nie wszystkie parametry Allegro zostały rozpoznane. Sprawdź dane źródłowe przed publikacją.')
        if self.slug=='inpost':
            from .inpost import make_payload
            return make_payload(product,mapping)
        if self.slug=='empik':
            from .empik import make_payload
            return make_payload(product,mapping)
        if self.slug == 'woocommerce':
            if not category or not str(category).isdigit():
                raise ConnectorError('Zmapuj kategorię Allegro na kategorię WooCommerce.')
            return dict(name=p['title'],type='simple',description=p['description'],sku=p['sku'],
                regular_price=str(Decimal(str(p['price'])).quantize(Decimal('0.01'))),manage_stock=True,
                stock_quantity=p['stock'],status='publish' if p['status']=='active' else 'draft',
                global_unique_id=p['ean'],categories=[{'id':int(category)}],
                images=[{'src':url} for url in p['images']],
                attributes=[dict({'id':int(mapping['attributes'][name])} if mapping.get('attributes',{}).get(name) else {'name':name},
                    visible=True,variation=False,options=param_values(value)) for name,value in p['params'].items()])
        if self.slug == 'erli':
            duration = (raw.get('delivery') or {}).get('handlingTime','')
            if not mapping.get('dispatch_days') and not duration:
                raise ConnectorError('Ustaw czas wysyłki w mapowaniu kategorii ERLI.')
            import re
            match = re.fullmatch(r'P(\d+)D',duration)
            days = int(mapping.get('dispatch_days') or (match.group(1) if match else 0))
            if days <= 0:
                raise ConnectorError('Ustaw czas wysyłki w dniach w mapowaniu ERLI.')
            payload = dict(name=p['title'],description=raw.get('description') or p['description'],
                sku=p['sku'],ean=p['ean'],price=int(Decimal(str(p['price']))*100),stock=p['stock'],
                status='active' if p['status']=='active' else 'inactive',dispatchTime={'period':days},
                images=[{'url':url} for url in p['images']],externalReferences=[{'id':p['allegro_id'],'kind':'allegro'}],
                externalAttributes=[{'id':name,'name':name,'source':'shop','type':'string','values':param_values(value)} for name,value in p['params'].items()],
                externalCategories=[{'source':'allegro','breadcrumb':[{'id':str(raw['category']['id']),'name':p['category']}]}])
            if len(p['title'])>150:
                raise ConnectorError('Tytuł przekracza limit ERLI. Wymaga świadomej zmiany; nie zostanie skrócony automatycznie.')
            return payload
        if self.slug == 'sellasist':
            if not str(category or '').isdigit():
                raise ConnectorError('Zmapuj kategorię Allegro na kategorię Sellasist.')
            return dict(title=p['title'],symbol=p['sku'],ean=p['ean'],price=p['price'],quantity=p['stock'],
                currency='pln',description=p['description'],images=p['images'],category_id=int(category),
                status=1 if p['status']=='active' else 0)
        details = {
            'tiktok':'Publikacja TikTok wymaga danych logistycznych, kategorii, wariantów i wysyłania zdjęć zgodnie z rynkiem. Dostępne są autoryzacja i test API.',
        }
        raise ConnectorError(details.get(self.slug,'Ten kanał jest źródłem danych.'))

    def catalog_matches(self,product):
        """Read-only lookup by the configured shared identifier."""
        match_key=selected_match_key(self.slug)
        if match_key=='ean' and not product['ean']:
            raise ConnectorError('Wybrano dopasowanie po EAN, ale oferta Allegro nie ma EAN.')
        if match_key=='sku':
            query={'sku':product['sku'],'per_page':100} if self.slug=='woocommerce' else {'symbol':product['sku'],'limit':100}
            matches=self.call('GET','/products',params=query)
        elif self.slug=='sellasist':
            matches=self.call('GET','/products',params={'ean':product['ean'],'limit':100})
        else:
            matches=[]
            for page in range(1,1001):
                batch=self.call('GET','/products',params={'per_page':100,'page':page})
                if not isinstance(batch,list):
                    raise ConnectorError('Nie można sprawdzić EAN w WooCommerce.')
                matches.extend(x for x in batch if x.get('global_unique_id')==product['ean'])
                if len(batch)<100:
                    break
            else:
                raise ConnectorError('Katalog WooCommerce przekracza limit bezpiecznego sprawdzania EAN.')
        if not isinstance(matches,list) or len(matches)>1:
            raise ConnectorError('Identyfikator '+match_key.upper()+' nie jest unikalny na platformie. Powiąż właściwą ofertę.')
        return matches

    def lookup(self,product):
        """Return the remote offer id, or None when a read confirms it is absent."""
        if self.slug in ('woocommerce','sellasist'):
            matches=self.catalog_matches(product)
            return str(matches[0]['id']) if matches else None
        if self.slug=='empik':
            from .empik import find_offer
            found=find_offer(self,product['sku'])
            return str(found['offer_id']) if found else None
        if self.slug=='inpost':
            from .inpost import find_offer
            found=find_offer(self,product)
            return str(found['id']) if found else None
        if self.slug=='erli':
            external='allegro-'+product['allegro_id']
            try:
                self.call('GET','/products/'+quote(external,safe=''))
                return external
            except ConnectorError as exc:
                if exc.status==404:
                    return None
                raise
        raise ConnectorError('Sprawdzanie wystawienia nie jest dostępne dla tego kanału.')

    def sync(self, product, mode, mapping, remote_id=None, validate_only=False):
        payload = self.payload(product,mapping)
        if self.slug=='inpost':
            from .inpost import sync_offer
            return sync_offer(self,product,mode,mapping,remote_id,validate_only)
        if self.slug=='empik':
            from .empik import sync_offer
            return sync_offer(self,product,mode,mapping,remote_id,validate_only)
        sku = product['sku']
        if self.slug in ('woocommerce','sellasist'):
            match_key=selected_match_key(self.slug)
            matches=self.catalog_matches(product)
            found = str(matches[0]['id']) if matches else None
            if remote_id and found and found!=str(remote_id):
                raise ConnectorError('Wybrany identyfikator wskazuje inny produkt niż zapisane powiązanie. Nie nadpisano danych.')
            remote_id = remote_id or found
            if match_key=='ean':
                other=self.call('GET','/products',params=({'sku':sku,'per_page':100} if self.slug=='woocommerce' else {'symbol':sku,'limit':100}))
                if any(str(item.get('id'))!=str(remote_id) for item in other):
                    raise ConnectorError('Docelowe SKU należy już do innego produktu.')
            if match_key=='sku' and not remote_id and product['ean'] and self.slug=='sellasist':
                eans = self.call('GET','/products',params={'ean':product['ean'],'limit':100})
                if eans:
                    raise ConnectorError('EAN już istnieje z innym SKU. Uzgodnij SKU przed publikacją.')
            if match_key=='sku' and not remote_id and product['ean'] and self.slug=='woocommerce':
                # The API may not support GTIN filters on older installations. Scan safely instead of assuming uniqueness.
                for page in range(1,1001):
                    existing = self.call('GET','/products',params={'per_page':100,'page':page})
                    if not isinstance(existing,list):
                        raise ConnectorError('Nie można sprawdzić unikalności EAN.')
                    if any(x.get('global_unique_id')==product['ean'] for x in existing):
                        raise ConnectorError('EAN już istnieje w WooCommerce z innym SKU. Wymagane powiązanie produktu.')
                    if len(existing)<100:
                        break
                else:
                    raise ConnectorError('Katalog zbyt duży do sprawdzenia EAN w tej operacji.')
            if not remote_id and mode=='update':
                raise ConnectorError('Brak istniejącej oferty. Wybierz tryb wystawiania nowych ofert.')
            if remote_id and mode=='publish':
                raise ConnectorError('Oferta już istnieje. Wybierz aktualizację; nie utworzono duplikatu.')
            if remote_id:
                current = self.call('GET','/products/'+quote(str(remote_id),safe=''))
                remote_sku = current.get('sku') if self.slug=='woocommerce' else current.get('symbol')
                remote_ean = current.get('global_unique_id') if self.slug=='woocommerce' else current.get('ean')
                if match_key=='sku' and remote_sku!=sku:
                    raise ConnectorError('Powiązana oferta ma inne SKU niż wybrany klucz dopasowania.')
                if match_key=='ean' and str(remote_ean or '')!=product['ean']:
                    raise ConnectorError('Powiązana oferta ma inny EAN niż wybrany klucz dopasowania.')
            if validate_only:
                return dict(remote_id=remote_id,operation=mode,payload=payload)
            result = self.call('PUT' if remote_id else 'POST','/products'+('/'+quote(str(remote_id),safe='') if remote_id else ''),json=payload)
            if not isinstance(result,dict) or not result.get('id'):
                raise ConnectorError('API nie potwierdziło identyfikatora produktu. Sprawdź platformę przed ponowieniem.',uncertain=True)
            remote_id = str(result['id'])
            if self.slug=='sellasist':
                try:
                    self.sync_qualities(remote_id,product['params'],mapping.get('attributes',{}))
                except ConnectorError as exc:
                    raise ConnectorError('Produkt został zapisany, ale synchronizacja parametrów wymaga sprawdzenia. '+str(exc),uncertain=True,remote_id=remote_id) from exc
            return remote_id
        if self.slug == 'erli':
            external = remote_id or 'allegro-'+product['allegro_id']
            path = '/products/'+quote(external,safe='')
            try:
                existing = self.call('GET',path)
            except ConnectorError as exc:
                if exc.status!=404:
                    raise
                existing = None
            if mode=='publish' and existing:
                raise ConnectorError('Oferta już istnieje w ERLI. Wybierz aktualizację.')
            if mode=='update' and not existing:
                raise ConnectorError('Nie znaleziono oferty ERLI. Najpierw ją wystaw lub ustaw powiązanie.')
            if existing and any(existing.get('frozen',{}).get(key) for key in payload):
                raise ConnectorError('ERLI blokuje edycję części pól. Odblokuj je świadomie w panelu ERLI.')
            if validate_only:
                return dict(remote_id=external,operation=mode,payload=payload)
            self.call('PATCH' if existing else 'POST',path,json=payload)
            check = self.call('GET',path)
            for field in ('name','price','stock','sku'):
                if check.get(field)!=payload[field]:
                    raise ConnectorError('ERLI nie potwierdziło zgodności zapisanych danych. Sprawdź ofertę.',uncertain=True)
            return external
        raise ConnectorError('Publikacja dla tego kanału nie jest dostępna.')

    def all_items(self,path,**filters):
        result=[]
        for offset in range(0,100000,100):
            page=self.call('GET',path,params=dict(limit=100,offset=offset,**filters))
            if not isinstance(page,list):
                raise ConnectorError('Nieprawidłowa lista słownika parametrów.')
            result.extend(page)
            if len(page)<100:
                return result
        raise ConnectorError('Słownik przekracza limit bezpiecznej paginacji.')

    def sync_qualities(self,product_id,params,mapped=None):
        def polish_name(item):
            name=item.get('name','')
            return name.get('2','') if isinstance(name,dict) else name
        qualities=self.all_items('/qualities')
        current=self.call('GET','/products/'+product_id)
        assigned=current.get('qualities',[])
        if not isinstance(assigned,list):
            raise ConnectorError('Nieprawidłowa lista przypisanych parametrów produktu.')
        desired={}
        for name,value in params.items():
            explicit=(mapped or {}).get(name)
            matches=[x for x in qualities if str(x['id'])==str(explicit)] if explicit else [x for x in qualities if polish_name(x)==name]
            if explicit and not matches:
                raise ConnectorError('Nie istnieje zmapowana cecha Sellasist: '+name)
            if len(matches)>1:
                raise ConnectorError('Niejednoznaczna nazwa cechy w Sellasist: '+name)
            quality=matches[0] if matches else self.call('POST','/qualities',json={'name':name,'language_id':2})
            if not quality.get('id'):
                raise ConnectorError('Nie potwierdzono utworzenia cechy.')
            values=self.all_items('/qualitiesproperties',quality_id=quality['id'])
            ids=[]
            for text in param_values(value):
                matches=[x for x in values if polish_name(x)==text]
                if len(matches)>1:
                    raise ConnectorError('Niejednoznaczna wartość cechy w Sellasist: '+name)
                prop=matches[0] if matches else self.call('POST','/qualitiesproperties',json={'quality_id':quality['id'],'name':text,'language_id':2})
                if not prop.get('id'):
                    raise ConnectorError('Nie potwierdzono utworzenia wartości cechy.')
                ids.append(int(prop['id']))
            if not ids:
                raise ConnectorError('Pusta wartość parametru: '+name)
            desired[int(quality['id'])]=ids
        # Build all dictionaries first. Only then replace product-specific assignments.
        for old in assigned:
            quality_id=old.get('id') or old.get('quality_id')
            if not quality_id:
                raise ConnectorError('Brak identyfikatora przypisanej cechy.')
            self.call('DELETE','/products_qualities/'+product_id,json={'quality_id':int(quality_id)})
        for quality_id,ids in desired.items():
            result=self.call('POST','/products_qualities/'+product_id,json={'quality_id':quality_id,'properties_id':ids})
            if set(ids)!=set(result.get('assigned_properties',[])):
                raise ConnectorError('Nie potwierdzono przypisania wartości cechy.')


def connector(slug):
    return Connector(slug)


def param_values(value):
    return [str(x) for x in value] if isinstance(value,list) else [str(value)]
