"""Скачать ONNX-модель детектора AI-текста в data/ai_detector.

Модель: toiletsandpaper/russian-ai-text-detector-modernbert (int8, CPU).
Запуск: python scripts/download_ai_detector.py [--force]
"""

from __future__ import annotations

import argparse
import os
import sys
import urllib.request
from pathlib import Path

MODEL_ID = 'toiletsandpaper/russian-ai-text-detector-modernbert'
BASE_URL = f'https://huggingface.co/{MODEL_ID}/resolve/main'
FILES = (
    'model_int8.onnx',
    'tokenizer.json',
    'config.json',
    'inference.json',
)
ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / 'data' / 'ai_detector'


def download(name: str, force: bool) -> None:
    path = TARGET / name
    if path.exists() and path.stat().st_size > 0 and not force:
        print(f'skip {name} ({path.stat().st_size} bytes)')
        return
    TARGET.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.part')
    print(f'download {name} -> {path}')
    req = urllib.request.Request(
        f'{BASE_URL}/{name}',
        headers={'User-Agent': 'gena-ai-detector-download'},
    )
    with urllib.request.urlopen(req, timeout=300) as src, open(tmp, 'wb') as dst:
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            dst.write(chunk)
    os.replace(tmp, path)
    print(f'done {name} ({path.stat().st_size} bytes)')


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--force', action='store_true')
    args = parser.parse_args()
    for name in FILES:
        download(name, args.force)
    print(f'AI detector ready: {TARGET}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
