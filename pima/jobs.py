import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

from flask import current_app
from .db import get_db, now_iso
from .connectors.live import ConnectorError

executor = ThreadPoolExecutor(max_workers=1,thread_name_prefix='pim-jobs')
lock = threading.Lock()


def recover_interrupted():
    db = get_db()
    result = json.dumps({'ok':False,'message':'Serwer został ponownie uruchomiony. Sprawdź wynik na platformie przed ponowieniem zapisu.'},ensure_ascii=False)
    db.execute("UPDATE jobs SET state='interrupted',result_json=?,finished_at=? WHERE state IN ('queued','running')",(result,now_iso()))
    db.execute("UPDATE product_channels SET status='uncertain' WHERE status='sending'")
    db.commit()


def submit(kind, fn, *args):
    app = current_app._get_current_object()
    db = get_db()
    with lock:
        existing = db.execute("SELECT id FROM jobs WHERE state IN ('queued','running') LIMIT 1").fetchone()
        if existing:
            return existing['id'], False
        job_id = str(uuid.uuid4())
        db.execute('INSERT INTO jobs(id,kind,state,created_at) VALUES (?,?,?,?)',(job_id,kind,'queued',now_iso()))
        db.commit()
    def run():
        with app.app_context():
            conn = get_db()
            conn.execute("UPDATE jobs SET state='running' WHERE id=?",(job_id,))
            conn.commit()
            try:
                result = fn(*args)
                state = 'done'
            except ConnectorError as exc:
                result, state = {'ok':False,'message':str(exc)}, 'failed'
            except Exception:
                # Do not put exception strings into UI/logs: transport exceptions can contain credentials.
                result, state = {'ok':False,'message':'Operacja przerwana przez błąd systemu. Sprawdź historię oraz dane na platformie przed ponowieniem.'}, 'failed'
            conn.rollback()
            conn.execute('UPDATE jobs SET state=?,result_json=?,finished_at=? WHERE id=?',(state,json.dumps(result,ensure_ascii=False),now_iso(),job_id))
            conn.commit()
    executor.submit(run)
    return job_id, True
