# PIM na Railway — instrukcja wdrożenia dla klienta

Ta instrukcja prowadzi od pustego projektu do działającego PIM pod adresem HTTPS.
Wdrożenie używa kontenera Docker, pojedynczej instancji aplikacji i trwałego
dysku Railway Volume na bazę SQLite.

## 1. Przygotuj repozytorium

1. Rozpakuj paczkę `PIM-1.0.0-kandydat-produkcyjny.zip`.
2. Utwórz **prywatne** repozytorium w GitHub.
3. Wgraj do niego zawartość rozpakowanego katalogu, tak aby plik `Dockerfile`
   znajdował się w katalogu głównym repozytorium.
4. Nie wgrywaj pliku `.env`, katalogu `instance`, bazy `pim.db` ani kluczy API.
   Plik `.dockerignore` dodatkowo wyklucza je z obrazu.

## 2. Utwórz usługę Railway

1. Zaloguj się do [Railway](https://railway.com/).
2. Wybierz **New Project → Deploy from GitHub repo**.
3. Połącz GitHub, wskaż prywatne repozytorium PIM i zatwierdź wdrożenie.
4. Railway wykryje `Dockerfile`. Nie ustawiaj własnego Start Command — kontener
   uruchamia `python app.py` i automatycznie korzysta ze zmiennej `PORT`.

Pierwsze wdrożenie może jeszcze nie działać poprawnie, dopóki nie dodasz Volume,
zmiennych i publicznej domeny w kolejnych krokach.

## 3. Dodaj trwały dysk

1. Otwórz usługę PIM w projekcie Railway.
2. Dodaj **Volume** i podłącz go do tej usługi.
3. Ustaw **Mount Path** dokładnie na:

   ```text
   /data
   ```

4. Pozostaw jedną replikę aplikacji. Ta wersja PIM korzysta z SQLite i jednego
   Volume, dlatego nie wolno skalować jej poziomo do kilku replik.

Bez Volume baza, konto administratora i zapisane integracje zniknęłyby po
odtworzeniu kontenera.

## 4. Wygeneruj dwa sekrety

Uruchom lokalnie w PowerShellu, w katalogu PIM:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Pierwszy wynik będzie wartością `PIM_SECRET_KEY`, a drugi
`PIM_ENCRYPTION_KEY`. Zapisz je w menedżerze haseł. Nie wysyłaj ich e-mailem,
nie wpisuj do GitHub i nie zmieniaj po podłączeniu kanałów. Utrata
`PIM_ENCRYPTION_KEY` uniemożliwia odszyfrowanie zapisanych danych integracji.

## 5. Dodaj zmienne Railway

W usłudze PIM otwórz zakładkę **Variables** i dodaj:

| Zmienna | Wartość |
|---|---|
| `PIM_HOST` | `0.0.0.0` |
| `PIM_DATABASE` | `/data/pim.db` |
| `PIM_HTTPS` | `1` |
| `PIM_SECRET_KEY` | pierwszy wygenerowany sekret |
| `PIM_ENCRYPTION_KEY` | drugi wygenerowany sekret |
| `PIM_PUBLIC_URL` | tymczasowo `https://adres-do-uzupelnienia.invalid` |

Nie dodawaj `PORT`. Railway przekazuje tę zmienną automatycznie.

Jeśli aplikacja Allegro jest już zarejestrowana, dodaj również:

| Zmienna | Wartość |
|---|---|
| `ALLEGRO_CLIENT_ID` | Client ID aplikacji Allegro |
| `ALLEGRO_CLIENT_SECRET` | Client Secret aplikacji Allegro |

Dla zatwierdzonej aplikacji TikTok Shop można dodatkowo ustawić:

| Zmienna | Wartość |
|---|---|
| `TIKTOK_APP_KEY` | App Key |
| `TIKTOK_APP_SECRET` | App Secret |
| `TIKTOK_SERVICE_ID` | Service ID, jeżeli jest wymagane |
| `TIKTOK_REGION` | `eu` |

Klucze ERLI, Empik, InPost, WooCommerce i Sellasist użytkownik wpisuje później
w panelu PIM; nie trzeba ich umieszczać w Variables.

## 6. Ustaw domenę i publiczny adres

1. Otwórz **Settings → Networking / Public Networking** usługi.
2. Kliknij **Generate Domain**.
3. Skopiuj pełny adres HTTPS, np. `https://pim-production-1234.up.railway.app`.
4. Wróć do **Variables** i ustaw `PIM_PUBLIC_URL` na ten adres — bez ukośnika na
   końcu.
5. Zapisz zmianę i poczekaj na ponowne wdrożenie.

Można później podłączyć własną domenę. Po każdej zmianie domeny należy zmienić
`PIM_PUBLIC_URL` oraz adresy callback w aplikacjach Allegro i TikTok.

## 7. Skonfiguruj healthcheck

W ustawieniach wdrożenia usługi ustaw **Healthcheck Path**:

```text
/healthz
```

Po udanym wdrożeniu wejście na `https://TWOJA-DOMENA/healthz` powinno zwrócić
status `ok`. W logach aplikacji powinien być widoczny start PIM na porcie
przekazanym przez Railway.

## 8. Zarejestruj callback Allegro

W konfiguracji aplikacji w Allegro Developer ustaw dokładnie:

```text
https://TWOJA-DOMENA/oauth/allegro/callback
```

Przykład:

```text
https://pim-production-1234.up.railway.app/oauth/allegro/callback
```

Adres musi być identyczny znak w znak. Po zapisaniu danych upewnij się, że
`ALLEGRO_CLIENT_ID` i `ALLEGRO_CLIENT_SECRET` są w Variables, a następnie wykonaj
redeploy. Dla TikTok Shop analogiczny adres to:

```text
https://TWOJA-DOMENA/oauth/tiktok/callback
```

## 9. Utwórz konto administratora

1. Otwórz publiczną domenę PIM.
2. Przy pierwszym wejściu aplikacja pokaże formularz konfiguracji.
3. Ustal nazwę użytkownika, służbowy e-mail i unikalne hasło mające minimum
   12 znaków.
4. PIM nie ma domyślnego konta ani hasła. Formularz pierwszej konfiguracji
   zamknie się po utworzeniu administratora.

## 10. Podłącz kanały w bezpiecznej kolejności

1. **Allegro:** Integracje → Allegro → Połącz z Allegro → zaakceptuj dostęp →
   Sprawdź połączenie.
2. Pobierz oferty z Allegro.
3. Podłącz po jednym kanale docelowym: WooCommerce, ERLI, Empik, InPost Von
   Halsky oraz Sellasist. Po każdym podłączeniu użyj **Sprawdź połączenie**.
4. W **Ustawieniach** wybierz wspólny identyfikator. Zalecane jest SKU; EAN
   wybierz tylko wtedy, gdy jest unikalny i kompletny po obu stronach.
5. W **Mapowaniu** uzupełnij kategorię i wymagane parametry kanału.
6. W **Ofertach** użyj **Sprawdź wystawienie**, aby PIM rozpoznał istniejące
   oferty i nie utworzył duplikatów.
7. W **Synchronizacji** przygotuj podgląd dla jednej oferty testowej. Sprawdź
   dane, zatwierdź wysłanie i zweryfikuj wynik bezpośrednio w marketplace.
8. Dopiero po odbiorze pojedynczej oferty uruchamiaj większe partie.

Szczegółowe kroki i pola każdego kanału opisuje `INSTRUKCJA-PODLACZENIA.md`.

## 11. Aktualizacje i kopie zapasowe

- Każdy push do podłączonej gałęzi GitHub może uruchomić nowe wdrożenie.
- Nie usuwaj ani nie odłączaj Volume podczas aktualizacji.
- Zachowuj kopię bazy `/data/pim.db` i wartości `PIM_ENCRYPTION_KEY` razem.
- W zakładce **Backups** usługi ustaw harmonogram kopii Volume i przed większą
  aktualizacją uruchom także backup ręczny. Sam rollback kodu nie cofa zmian
  w bazie.
- Ze względu na Volume wdrożenie może mieć krótką przerwę: stary i nowy
  kontener nie mogą jednocześnie używać tego samego dysku.

## 12. Kontrola przed przekazaniem klientowi

- domena działa przez HTTPS;
- `/healthz` zwraca `ok`;
- usługa ma jedną replikę i Volume zamontowany w `/data`;
- `PIM_DATABASE` wskazuje `/data/pim.db`;
- `PIM_PUBLIC_URL` jest dokładnie publiczną domeną HTTPS;
- sekrety są tylko w Railway Variables i menedżerze haseł;
- callback Allegro wskazuje domenę Railway;
- restart/redeploy nie usuwa użytkownika ani konfiguracji;
- jedna oferta testowa została poprawnie sprawdzona, zmapowana i wysłana.

## Ważne ograniczenia produkcyjne

Wdrożenie na Railway daje trwały, zabezpieczony serwer PIM, ale nie zastępuje
odbioru integracji na kontach klienta. Każdy marketplace może zmieniać wymagane
parametry i kategorie. Empik może pokazać dane z własnej produktyzacji zamiast
treści 1:1. Publikacja TikTok Shop pozostaje zablokowana do czasu zatwierdzenia
aplikacji, logistyki i zgodności dla rynku klienta. Te elementy należy odebrać
na jednej ofercie przed synchronizacją zbiorczą.

## Oficjalna dokumentacja Railway

- [Wdrażanie z GitHub](https://docs.railway.com/quick-start)
- [Zmienne środowiskowe](https://docs.railway.com/variables)
- [Publiczna domena](https://docs.railway.com/networking/domains/working-with-domains)
- [Volumes](https://docs.railway.com/volumes)
- [Kopie zapasowe Volume](https://docs.railway.com/volumes/backups)
- [Healthchecks](https://docs.railway.com/deployments/healthchecks)
- [Port i nasłuch aplikacji](https://docs.railway.com/networking/troubleshooting/application-failed-to-respond)
