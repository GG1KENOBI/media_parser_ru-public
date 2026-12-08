"""Запуск GeNA без консольного окна (pythonw).

Консольное окно нельзя случайно закрыть, а stdout/stderr пишутся в
logs/stdout.log с ротацией при старте.
"""

import os
import runpy
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)

LOG_DIR = os.path.join(BASE_DIR, 'logs')
os.makedirs(LOG_DIR, exist_ok=True)
log_path = os.path.join(LOG_DIR, 'stdout.log')

if os.path.exists(log_path) and os.path.getsize(log_path) > 10 * 1024 * 1024:
    try:
        os.replace(log_path, os.path.join(LOG_DIR, 'stdout.prev.log'))
    except OSError:
        pass

log = open(log_path, 'a', encoding='utf-8', buffering=1)
sys.stdout = log
sys.stderr = log

sys.argv = ['web.app']
runpy.run_module('web.app', run_name='__main__')
