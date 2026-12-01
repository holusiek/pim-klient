"""EmpikPlace/Mirakl seller APIs: P41/P42, PM11 and OF21/OF24/OF02.

Catalog submissions are proposals, not a promise that Empik will replace its
shared product page. Consequently completion always requires catalog review.
"""
import csv
import io
import time
from urllib.parse import quote
from .live import ConnectorError,param_values


def make_payload(product,mapping):
    category=mapping.get('category_id')
    extra=mapping.get('extra',{})
    fields=extra.get('fields',{})
    image_fields=extra.get('image_fields',[])
    if not category or not product['ean']:
        raise ConnectorError('Empik wymaga kategorii docelowej i EAN.')
    if not isinstance(fields,dict) or not all(isinstance(fields.get(k),str) and fields[k] for k in ('sku','ean','title','description','category')):
        raise ConnectorError('Uzupełnij kody kolumn szablonu Empik: fields.sku, ean, title, description, category.')
    if not isinstance(image_fields,list) or len(image_fields)<len(product['images']) or any(not isinstance(x,str) or not x for x in image_fields):
        raise ConnectorError('Zmapuj kolumny zdjęć Empik w image_fields — osobną dla każdego zdjęcia. Nie pomijamy nadmiarowych zdjęć.')
    state=extra.get('state_code')
    if not isinstance(state,str) or not state:
        raise ConnectorError('Podaj state_code (stan produktu) obowiązujący na koncie Empik.')
    if not mapping.get('dispatch_days'):
        raise ConnectorError('Uzupełnij czas wysyłki Empik w mapowaniu kategorii.')
    if product['status']!='active':
        raise ConnectorError('Publikacja Empik wymaga aktywnej oferty źródłowej. Nie zmieniamy jej statusu automatycznie.')
    row={}
    def add(code,value):
        if code in row:
            raise ConnectorError('Kolumna Empik została przypisana dwukrotnie: '+code)
        row[code]=str(value)
    for source in ('sku','ean','title','description'):
        add(fields[source],product[source])
    add(fields['category'],category)
    for code,url in zip(image_fields,product['images']):
        add(code,url)
    for name,value in product['params'].items():
        if name in ('EAN','EAN (GTIN)','GTIN'):
            continue
        target=mapping.get('attributes',{}).get(name)
        if not target:
            raise ConnectorError('Zmapuj parametr Empik: '+name)
        values=param_values(value)
        if len(values)>1 and not extra.get('value_separator'):
            raise ConnectorError('Parametr '+name+' ma kilka wartości. Ustaw separator zgodny z szablonem Empik (value_separator).')
        add(str(target),str(extra.get('value_separator','')).join(values))
    constants=extra.get('constants',{})
    if not isinstance(constants,dict):
        raise ConnectorError('Stałe szablonu Empik muszą być obiektem JSON.')
    for code,value in constants.items():
        if not isinstance(value,(str,int,float,bool)):
            raise ConnectorError('Stałe szablonu Empik muszą być prostymi wartościami.')
        add(code,value)
    offer=dict(shop_sku=product['sku'],product_id=product['ean'],product_id_type='EAN',
        price=product['price'],quantity=product['stock'],state_code=state,
        leadtime_to_ship=mapping['dispatch_days'],update_delete='update')
    if extra.get('logistic_class'):
        offer['logistic_class']=extra['logistic_class']
    return dict(product_columns=row,offer=offer)


def find_offer(api,sku):
    result=api.call('GET','/offers',params={'sku':sku,'max':100})
    offers=result.get('offers') if isinstance(result,dict) else None
    if not isinstance(offers,list):
        raise ConnectorError('Empik nie zwrócił listy ofert.')
    if any(x.get('shop_sku')!=sku for x in offers) or len(offers)>1:
        raise ConnectorError('Empik zwrócił niejednoznaczne powiązanie SKU.')
    return offers[0] if offers else None


def await_import(api,kind,import_id):
    if not import_id:
        raise ConnectorError('Empik nie potwierdził ID importu.',uncertain=True)
    path='/'+kind+'/imports/'+quote(str(import_id),safe='')
    for _ in range(60):
        result=api.call('GET',path)
        status=result.get('import_status') if kind=='products' else result.get('status')
        if status=='FAILED':
            raise ConnectorError('Empik odrzucił import '+str(import_id)+'. Sprawdź raport importu w panelu Empik.',uncertain=True)
        if status=='COMPLETE':
            errors=result.get('has_error_report') or result.get('has_transformation_error_report') or result.get('transform_lines_in_error',0) or result.get('lines_in_error',0)
            detail=result.get('integration_details') or {}
            errors=errors or any(detail.get(k,0) for k in ('invalid_products','rejected_products','products_with_wrong_identifiers','products_with_synchronization_issues','products_not_synchronized_in_time','products_not_accepted_in_time'))
            if errors or result.get('lines_in_pending',0):
                raise ConnectorError('Import Empik '+str(import_id)+' zakończono z błędami lub oczekującymi pozycjami. Sprawdź raport platformy.',uncertain=True)
            return result
        time.sleep(2)
    raise ConnectorError('Empik nadal przetwarza import '+str(import_id)+'. Sprawdź jego wynik przed ponowieniem.',uncertain=True)


def sync_offer(api,product,mode,mapping,remote_id=None,validate_only=False):
    payload=make_payload(product,mapping)
    current=find_offer(api,product['sku'])
    if current and remote_id and str(current.get('offer_id'))!=str(remote_id):
        raise ConnectorError('SKU w Empik wskazuje inną ofertę niż zapisane powiązanie.')
    if mode=='publish' and current:
        raise ConnectorError('Oferta Empik już istnieje. Wybierz aktualizację.')
    if mode=='update' and not current:
        raise ConnectorError('Nie znaleziono oferty Empik po SKU. Nie utworzono jej w trybie aktualizacji.')
    if current:
        references=current.get('product_references',[])
        eans=[str(x.get('reference')) for x in references if x.get('reference_type')=='EAN']
        if eans and product['ean'] not in eans:
            raise ConnectorError('Istniejąca oferta Empik jest przypisana do innego EAN.')
        remote_id=str(current['offer_id'])
    schema=api.call('GET','/products/attributes',params={'hierarchy':mapping['category_id'],'with_roles':'true','all_operator_attributes':'true'})
    attributes=schema.get('attributes') if isinstance(schema,dict) else None
    if not isinstance(attributes,list) or not attributes:
        raise ConnectorError('Empik nie udostępnił szablonu atrybutów kategorii.')
    codes={a['code'] for a in attributes}
    columns=payload['product_columns']
    for code in columns:
        if code not in codes:
            raise ConnectorError('Kolumna nie istnieje w szablonie Empik: '+code)
    for attr in attributes:
        if (attr.get('required') or attr.get('requirement_level')=='REQUIRED') and not columns.get(attr['code']):
            raise ConnectorError('Brak obowiązkowego pola Empik: '+str(attr.get('label',attr['code'])))
    warning='Empik może zachować treści wspólnego katalogu mimo przyjęcia propozycji. Zapis API nie potwierdza odwzorowania strony produktu 1:1.'
    if validate_only:
        return dict(remote_id=remote_id,operation=mode,payload=payload,warning=warning)
    output=io.StringIO(newline='')
    writer=csv.DictWriter(output,fieldnames=list(columns),delimiter=';',lineterminator='\r\n')
    writer.writeheader()
    writer.writerow(columns)
    written=False
    try:
        result=api.call('POST','/products/imports',files={'file':('pim-products.csv',output.getvalue().encode('utf-8-sig'),'text/csv')})
        written=True
        product_import=result.get('import_id')
        await_import(api,'products',product_import)
        result=api.call('POST','/offers',json={'offers':[payload['offer']]})
        offer_import=result.get('import_id')
        await_import(api,'offers',offer_import)
        actual=find_offer(api,product['sku'])
        if not actual or float(actual.get('price',-1))!=product['price'] or actual.get('quantity')!=product['stock']:
            raise ConnectorError('Empik nie potwierdził ceny/stanu oferty po imporcie.',uncertain=True)
        remote_id=str(actual['offer_id'])
        return dict(remote_id=remote_id,status='review',message=f'Empik przyjął import produktu {product_import} i oferty {offer_import}. Sprawdź tytuł, opis, zdjęcia i parametry na stronie produktu — operator zarządza katalogiem.')
    except ConnectorError as exc:
        if written or exc.uncertain:
            raise ConnectorError(str(exc),uncertain=True,remote_id=remote_id) from exc
        raise
