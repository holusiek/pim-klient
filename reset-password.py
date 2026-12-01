"""Local, interactive administrator password recovery for PIM."""
from __future__ import annotations

import getpass
import sqlite3
from pathlib import Path

from werkzeug.security import generate_password_hash


def main() -> int:
    database=Path(__file__).resolve().parent/'instance'/'pim.db'
    if not database.exists():
        print('Nie znaleziono bazy PIM. Uruchom skrypt w katalogu aplikacji.')
        return 1
    first=getpass.getpass('Nowe haslo administratora (minimum 12 znakow): ')
    second=getpass.getpass('Powtorz nowe haslo: ')
    if not 12 <= len(first) <= 256:
        print('Haslo musi miec od 12 do 256 znakow.')
        return 1
    if first != second:
        print('Hasla nie sa identyczne.')
        return 1
    connection=sqlite3.connect(database)
    try:
        columns={row[1] for row in connection.execute('PRAGMA table_info(users)')}
        if 'auth_version' not in columns:
            connection.execute('ALTER TABLE users ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 1')
        cursor=connection.execute(
            'UPDATE users SET password_hash=?, auth_version=auth_version+1 WHERE id=1',
            (generate_password_hash(first,method='scrypt'),))
        if cursor.rowcount != 1:
            connection.rollback()
            print('Nie znaleziono konta administratora.')
            return 1
        connection.commit()
    finally:
        connection.close()
    print('Haslo zostalo zmienione. Wszystkie poprzednie sesje zostaly uniewaznione.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
