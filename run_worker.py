"""Запуск RQ-worker без консольного окна (pythonw)."""

import os
import runpy
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)

secondary = '--no-scheduler' in sys.argv
priority = '--priority' in sys.argv
if secondary:
    os.environ['WORKER_SCHEDULER'] = '0'
if priority:
    os.environ['WORKER_SCHEDULER'] = '0'
    os.environ['WORKER_PRIORITY_ONLY'] = '1'

LOG_DIR = os.path.join(BASE_DIR, 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
log_path = os.path.join(
    LOG_DIR,
    'report_worker.log' if priority else ('worker2.log' if secondary else 'worker.log'),
)

if os.path.exists(log_path) and os.path.getsize(log_path) > 10 * 1024 * 1024:
    try:
        os.replace(log_path, log_path + '.prev')
    except OSError:
        pass

log = open(log_path, 'a', encoding='utf-8', buffering=1)
sys.stdout = log
sys.stderr = log

sys.argv = ['web.worker']
runpy.run_module('web.worker', run_name='__main__')
