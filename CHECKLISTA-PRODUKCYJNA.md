# PIM — checklista dopuszczenia produkcyjnego

Wydanie wolno oznaczyć jako produkcyjne dopiero po zaznaczeniu wszystkich pozycji
dotyczących kanałów objętych umową z klientem.

## Wdrożenie

- [ ] PIM działa pod docelowym adresem i portem.
- [ ] Przy dostępie sieciowym działa HTTPS, `PIM_HTTPS=1` i poprawny `PIM_PUBLIC_URL`.
- [ ] Ustawiono unikalne `PIM_SECRET_KEY` oraz `PIM_ENCRYPTION_KEY`.
- [ ] Dostęp do serwera jest ograniczony zaporą/VPN do uprawnionych użytkowników.
- [ ] Wykonano i odtworzono testową kopię całego katalogu `instance`.
- [ ] Ustalono osobę odpowiedzialną za aktualizacje, kopie i reagowanie na błędy API.

## Dane źródłowe Allegro

- [ ] Zarejestrowano aplikację właściciela PIM i zgodny Redirect URI.
- [ ] OAuth zakończył się poprawnie, a odświeżanie tokenu zostało sprawdzone.
- [ ] Zaimportowano reprezentatywne oferty proste oraz oferty z wieloma parametrami.
- [ ] Zweryfikowano HTML opisów, wszystkie zdjęcia, EAN, SKU, cenę i stan.
- [ ] Zweryfikowano dane GPSR co najmniej dla produktu wymagającego podmiotu UE.

## Każdy kanał docelowy

- [ ] Test połączenia ma status **Połączono**.
- [ ] Mapowanie obejmuje każdą używaną kategorię Allegro.
- [ ] Zmapowano wszystkie wymagane parametry i wartości słownikowe.
- [ ] Ustalono podatki, walutę, czas wysyłki, magazyn i warunki sprzedaży.
- [ ] Utworzenie pojedynczej oferty zakończyło się poprawnie.
- [ ] Aktualizacja tej oferty zakończyła się poprawnie bez utworzenia duplikatu.
- [ ] Potwierdzono tytuł, opis, zdjęcia, parametry, kategorię, cenę i stan w panelu.
- [ ] Sprawdzono reakcję na zduplikowane SKU oraz EAN.
- [ ] Sprawdzono zachowanie po timeout/błędzie i ręczne powiązanie remote ID.

## Dodatkowe bramki

- [ ] Empik: zaakceptowano ograniczenie wspólnego katalogu i status „Do weryfikacji”.
- [ ] ERLI: sprawdzono pola zamrożone, dostawy i dopasowanie kategorii/atrybutów.
- [ ] InPost: integrator zatwierdził konto, GPSR, zdjęcia i wynik komend.
- [ ] WooCommerce: sklep działa przez HTTPS, a klucz ma tylko wymagane uprawnienia.
- [ ] Sellasist: potwierdzono cechy wielowartościowe i brak duplikacji produktów.
- [ ] TikTok: wdrożono tworzenie/aktualizację, upload zdjęć, magazyn, webhook audytu
      i wykonano odbiór dla docelowego rynku. Obecne wydanie nie spełnia tej bramki.

## Decyzja

- [ ] Wszystkie wymagane bramki są spełnione.
- [ ] Klient zaakceptował wynik testów odbiorowych.
- [ ] Zapisano datę, wersję, osoby testujące i identyfikatory ofert testowych.
