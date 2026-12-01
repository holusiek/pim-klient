# PIM — instrukcja podłączenia kanałów

## 1. Pierwsze uruchomienie

1. Rozpakuj paczkę PIM do osobnego katalogu.
2. Uruchom `ZAINSTALUJ-PIM.cmd` i poczekaj na zakończenie instalacji.
3. Uruchom `URUCHOM-PIM.cmd`.
4. W przeglądarce otworzy się `http://localhost:8000`.
5. Ustal nazwę użytkownika, służbowy adres e-mail i mocne hasło administratora.

Nie przenoś katalogu `instance` między różnymi klientami. Zawiera on bazę, konto
administratora, tokeny i klucz szyfrowania. Wykonuj kopię całego katalogu przy
wyłączonym PIM.

## 2. Zalecana kolejność

1. Połącz Allegro.
2. Kliknij **Sprawdź połączenie**.
3. Pobierz oferty z Allegro.
4. Podłącz kanał docelowy i sprawdź połączenie.
5. Otwórz **Mapowanie** i przypisz kategorię oraz parametry.
6. W **Synchronizacja** wybierz jedną ofertę testową.
7. Najpierw wykonaj podgląd, sprawdź payload i dopiero potem potwierdź wysłanie.
8. Zweryfikuj ofertę w panelu kanału, zanim uruchomisz operację zbiorczą.

## 2a. Wspólny identyfikator i sprawdzanie wystawienia

1. Otwórz **Ustawienia**.
2. Dla każdego kanału wybierz identyfikator, po którym PIM ma rozpoznawać tę
   samą ofertę: SKU, EAN albo — jeśli kanał to obsługuje — ID oferty Allegro.
3. Zalecanym ustawieniem jest SKU. EAN wybieraj wyłącznie wtedy, gdy jest unikalny
   i kompletny w Allegro oraz kanale docelowym.
4. W **Oferty** zaznacz produkty i kliknij **Sprawdź wystawienie**.
5. Wybierz kanały. Sprawdzenie wykonuje wyłącznie odczyt i nie publikuje zmian.
6. Kolorowe oznaczenia pokazują ofertę wystawioną, niewystawioną, niesprawdzoną,
   wymagającą aktualizacji albo wynik wymagający ręcznego sprawdzenia.

Zmiana identyfikatora unieważnia przygotowany wcześniej plan synchronizacji.
PIM ponownie sprawdzi marketplace przed kolejnym zapisem.

## 3. Allegro — źródło główne

### Jednorazowo po stronie właściciela PIM

Właściciel PIM rejestruje aplikację w
[Allegro Developer](https://apps.developer.allegro.pl/) jako aplikację z dostępem
do przeglądarki. Redirect URI musi być identyczny z adresem pokazanym w PIM,
domyślnie:

`http://localhost:8000/oauth/allegro/callback`

Client ID i Client Secret właściciel wpisuje do lokalnego pliku `.env` jako:

```text
ALLEGRO_CLIENT_ID=...
ALLEGRO_CLIENT_SECRET=...
```

Po zmianie pliku należy ponownie uruchomić PIM. Klient końcowy nie powinien
przekazywać własnego Client ID ani Client Secret.

### Podłączenie konta przez użytkownika

1. Wejdź w **Integracje → Allegro**.
2. Kliknij **Połącz z Allegro**.
3. Zaloguj się na konto sprzedawcy i zatwierdź dostęp.
4. Po powrocie do PIM kliknij **Sprawdź połączenie**.
5. Przejdź do pulpitu i kliknij **Pobierz oferty**.

PIM pobiera ofertę, opis, zdjęcia, kategorię, parametry, cenę, stan, SKU, EAN oraz
dostępne dane GPSR. Allegro pozostaje źródłem danych — PIM nie zmienia ofert
Allegro podczas wysyłki do innych kanałów.

## 4. EmpikPlace

1. Zaloguj się do [Panelu Sprzedawcy EmpikPlace](https://marketplace.empik.com/).
2. Kliknij nazwę lub ikonę użytkownika w prawym górnym rogu.
3. Otwórz **Ustawienia osobiste / Klucz API**.
4. Wygeneruj lub skopiuj aktywny klucz API.
5. W PIM wejdź w **Integracje → Empik**.
6. Wklej klucz API; ID sklepu wpisz, jeśli konto go wymaga.
7. Zapisz i kliknij **Sprawdź połączenie**.
8. W **Mapowanie → Empik** pobierz słownik kategorii i parametrów.
9. Dla kategorii Allegro ustaw hierarchię Empik, kody pól szablonu, kolumny
   zdjęć, stan produktu i wymagane stałe.
10. Wyślij jedną ofertę i sprawdź zadanie importu w EmpikPlace.

Empik wykorzystuje wspólny katalog. PIM przekazuje tytuł, opis i zdjęcia jako
propozycję produktową, lecz Empik może pokazać treść istniejącej karty. Status
**Do weryfikacji** oznacza, że API przyjęło dane, ale prezentację należy sprawdzić.

## 5. ERLI

1. Zaloguj się do panelu sklepu ERLI.
2. Otwórz **Metoda integracji → Własna integracja po API**.
3. Skopiuj klucz API.
4. W PIM wejdź w **Integracje → ERLI**, wklej klucz i zapisz.
5. Kliknij **Sprawdź połączenie**.
6. W **Mapowanie → ERLI** ustaw czas wysyłki dla każdej kategorii Allegro.
7. Wykonaj podgląd pojedynczej oferty i ją opublikuj.
8. W ERLI sprawdź dopasowanie kategorii, atrybutów, dostawy i warunków sprzedaży.

Jeżeli ERLI oznaczy pole jako zamrożone, PIM nie nadpisze go automatycznie.
Najpierw świadomie odblokuj pole w panelu ERLI, a potem wykonaj aktualizację.

## 6. InPost Von Halsky

Tego kanału nie podłącza się samym kluczem wygenerowanym w zwykłym panelu.
Konto musi otrzymać dostęp integratora od InPost Von Halsky.

1. Poproś opiekuna InPost o produkcyjny adres API, Organization ID oraz token.
2. W PIM wejdź w **Integracje → InPost Von Halsky**.
3. Wpisz przydzielony adres HTTPS, Organization ID i token integratora.
4. Zapisz i kliknij **Sprawdź połączenie**.
5. Upewnij się, że źródłowa oferta Allegro ma producenta, e-mail producenta,
   podmiot odpowiedzialny (jeśli wymagany) i tekst bezpieczeństwa GPSR.
6. W **Mapowanie → InPost** wybierz UUID kategorii i zmapuj każdy parametr na UUID.
7. Ustaw `tax_rate_info`, jednostkę stanu oraz czas wysyłki.
8. Opublikuj jedną ofertę i sprawdź wynik komendy oraz zdjęcia w InPost.

PIM blokuje publikację, jeśli nie może bezpiecznie przenieść danych GPSR z
konkretnej oferty Allegro. Nie wpisuj wspólnego producenta dla całej kategorii.

## 7. WooCommerce

1. Sklep powinien działać przez HTTPS i mieć włączone przyjazne bezpośrednie odnośniki.
2. W WordPressie przejdź do **WooCommerce → Ustawienia → Zaawansowane → REST API**.
3. Kliknij **Dodaj klucz**.
4. Wybierz użytkownika technicznego i uprawnienia **Odczyt/Zapis**.
5. Wygeneruj klucz i od razu zachowaj Consumer Key oraz Consumer Secret.
6. W PIM otwórz **Integracje → WooCommerce**.
7. Wpisz główny adres HTTPS sklepu, Consumer Key i Consumer Secret.
8. Zapisz i kliknij **Sprawdź połączenie**.
9. W **Mapowanie → WooCommerce** przypisz ID kategorii i opcjonalnie ID atrybutów.
10. Przetestuj aktualizację produktu o unikalnych SKU i EAN.

PIM sprawdza istniejące SKU i EAN przed utworzeniem produktu. Konflikt zatrzymuje
zapis — nie należy usuwać produktu ani zmieniać identyfikatora bez sprawdzenia.

## 8. Sellasist

1. Zaloguj się do Sellasist.
2. Przejdź do **Integracje → Klucze API**.
3. Wygeneruj klucz dla PIM.
4. W PIM otwórz **Integracje → Sellasist**.
5. Wpisz adres konta, np. `https://nazwa.sellasist.pl`, oraz klucz API.
6. Zapisz i kliknij **Sprawdź połączenie**.
7. W **Mapowanie → Sellasist** przypisz ID kategorii. Cechy można przypisać po ID;
   PIM potrafi również dopasować lub utworzyć je według polskiej nazwy.
8. Najpierw zaktualizuj jeden istniejący produkt, potem przetestuj utworzenie nowego.

W przypadku konfliktu EAN lub SKU uzgodnij identyfikatory przed ponowieniem. PIM
nie tworzy automatycznie duplikatu.

## 9. TikTok Shop

TikTok wymaga zatwierdzonej aplikacji Partner Center, zakresu
`seller.product.write`, wyboru sklepu, magazynu, kategorii, logistyki, danych
zgodności oraz przesłania zdjęć do TikTok. Produkt po utworzeniu przechodzi audyt.

W aktualnym wydaniu PIM dostępne są OAuth, odczyt sklepów i wybór sklepu. Publikacja
produktów TikTok jest zablokowana. Nie traktuj tego kanału jako produkcyjnego do
czasu wdrożenia publikacji dla rynku klienta i testu audytu produktu.

## 10. Bezpieczna pierwsza synchronizacja

1. Wybierz jeden aktywny produkt z kompletnym EAN, SKU, opisem i zdjęciami.
2. Wybierz tylko jeden kanał.
3. Użyj trybu **Wystaw**, jeśli oferta nie istnieje, albo **Aktualizuj**, jeśli została
   wcześniej powiązana.
4. Przeczytaj podgląd wszystkich pól.
5. Potwierdź wysłanie.
6. Otwórz panel marketplace i sprawdź tytuł, opis, zdjęcia, parametry, kategorię,
   cenę, stan i status publikacji.
7. Dopiero po akceptacji uruchom kolejne produkty.

Jeśli wynik zapisu ma status **Sprawdź wynik**, nie ponawiaj operacji w ciemno.
Najpierw sprawdź platformę i zapisz poprawne ID oferty w szczegółach produktu.

## Oficjalne źródła

- [Allegro OAuth](https://developer.allegro.pl/tutorials/uwierzytelnianie-i-autoryzacja-zlq9e75GdIR)
- [EmpikPlace — klucz API](https://www.pomoc.empikplace.com/portal/pl/kb/articles/jak-wygenerowa%C4%87-klucz-api)
- [ERLI Shop API](https://erli.pl/svc/shop-api/doc/)
- [InPost Von Halsky SDK](https://github.com/InPost-VonHalsky/InPost-vonHalsky-api-sdk-php)
- [WooCommerce REST API authentication](https://developer.woocommerce.com/docs/apis/rest-api/authentication/)
- [Sellasist REST API](https://api.sellasist.pl/)
- [TikTok Shop Partner Center](https://partner.tiktokshop.com/docv2/page/tts-developer-types)
