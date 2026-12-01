# PIM — centrum ofert wielokanałowych

PIM jest lokalną aplikacją Python z panelem webowym. Allegro pozostaje źródłem głównym: system pobiera tytuły, opisy, zdjęcia, kategorie, parametry, SKU, EAN, ceny, stany i dane zgodności, a następnie przygotowuje publikację lub aktualizację w kanałach docelowych.

## Pierwsze uruchomienie w Windows

1. Uruchom `install-pim.ps1` w PowerShellu. Skrypt tworzy prywatne środowisko Python i instaluje zależności.
2. Uruchom `start-pim.ps1`.
3. Otwórz `http://localhost:8000`.
4. Przy pierwszym wejściu samodzielnie ustal nazwę użytkownika, e-mail i hasło administratora.

Można też uruchomić system ręcznie:

```powershell
python -m pip install -r requirements.txt
python app.py
```

PIM nie ma konta demonstracyjnego ani domyślnego hasła. Baza danych i zaszyfrowane sekrety powstają w katalogu `instance`.

## Kolejność konfiguracji

1. Skopiuj `.env.example` jako `.env` i wpisz klucze aplikacji Allegro. Dla TikTok Shop wpisz również dane zatwierdzonej aplikacji partnerskiej.
2. W panelu **Integracje** połącz konto Allegro i wykonaj test połączenia.
3. Pobierz oferty z Allegro.
4. Podłącz konta kanałów docelowych i sprawdź każde połączenie.
5. W **Mapowanie** dopasuj kategorię i parametry dla każdej kategorii Allegro.
6. W **Synchronizacja** najpierw wygeneruj podgląd. Dopiero drugi, wyraźnie potwierdzony krok wysyła dane.

## Stan integracji

| Kanał | Obsługa w PIM | Warunek uruchomienia |
|---|---|---|
| Allegro | OAuth, pełny import ofert i słowników, dane GPSR | własna aplikacja Allegro i konto sprzedawcy |
| WooCommerce | tworzenie i aktualizacja, zdjęcia, opis, atrybuty, kontrola SKU/EAN | adres sklepu i klucz REST API odczyt/zapis |
| ERLI | tworzenie i aktualizacja, treść, zdjęcia, parametry, weryfikacja wyniku | klucz własnej integracji ERLI |
| Sellasist | tworzenie i aktualizacja produktów oraz cech | adres konta i klucz API |
| EmpikPlace | import katalogowy Mirakl, oferta, kontrola zadań importu | klucz API, szablon kategorii i odbiór testów na koncie |
| InPost Von Halsky | oferta, parametry, zdjęcia, komendy asynchroniczne i kontrola wyniku | zatwierdzony dostęp integratora, adres API, organizacja i token |
| TikTok Shop | OAuth i test dostępu do sklepów | zatwierdzona aplikacja; publikacja jest celowo zablokowana do czasu wdrożenia logistyki i zgodności dla wybranego rynku |

Empik korzysta ze wspólnego katalogu produktów. PIM wysyła własny tytuł, opis i zdjęcia jako propozycję katalogową, ale decyzja platformy może sprawić, że kupujący zobaczy dane z istniejącej karty produktu. Z tego powodu nie można uczciwie zagwarantować prezentacji 1:1 na Empik. PIM oznacza taki zapis statusem **do weryfikacji**, zamiast pokazywać fałszywy sukces.

## Bezpieczeństwo danych

- Dane dostępowe kont są szyfrowane kluczem `instance/encryption.key` albo `PIM_ENCRYPTION_KEY`.
- Sesje używają osobnego sekretu; mutacje wymagają tokenu CSRF.
- PIM nie zapisuje odpowiedzi błędów, które mogłyby zawierać sekrety.
- Konflikt SKU/EAN, niepełne mapowanie lub niepewny wynik połączenia zatrzymuje automatyczne ponowienie.
- Każda publikacja ma krótko ważny plan podglądu i jednorazowe potwierdzenie.

Kopię zapasową wykonuj przy wyłączonym PIM. Zachowaj razem cały katalog `instance`, szczególnie `pim.db`, `encryption.key` i `session.key`. Utrata klucza szyfrowania oznacza brak możliwości odczytania zapisanych połączeń.

Przy wystawieniu poza komputer lokalny ustaw HTTPS, `PIM_HTTPS=1`, silne wartości `PIM_SECRET_KEY` i `PIM_ENCRYPTION_KEY`, właściwy `PIM_PUBLIC_URL` oraz ogranicz dostęp sieciowy. Domyślne ustawienie nasłuchuje wyłącznie na `127.0.0.1`.

## Testy

```powershell
python -m pytest -q
python -m compileall -q pima app.py
```

Testy nie łączą się z prawdziwymi marketplace'ami. Końcowy odbiór zapisu wymaga kont testowych lub produkcyjnych klienta i nie powinien być wykonywany bez jego danych oraz świadomego zatwierdzenia pierwszej publikacji.

## Wdrożenie na Railway

Kompletna instrukcja uruchomienia, konfiguracji trwałego dysku, domeny, sekretów i callbacków OAuth znajduje się w pliku `RAILWAY.md`. Obraz kontenera uruchamia aplikację na porcie przekazanym automatycznie przez Railway.
