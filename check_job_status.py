import json
import os
import sys

sys.path.insert(0, r'C:\GeNA2')
os.chdir(r'C:\GeNA2')

from web.database import Job, db
from web.worker import get_worker_app

app = get_worker_app()
with app.app_context():
    job = db.session.get(Job, sys.argv[1]) if len(sys.argv) > 1 else None
    if job is None:
        print(json.dumps({'error': 'not_found'}))
    else:
        print(json.dumps({
            'id': job.id,
            'status': job.status,
            'progress': job.progress,
            'message': (job.message or '')[:300],
            'error': job.error,
        }, ensure_ascii=True))
