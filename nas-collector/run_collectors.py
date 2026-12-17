#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
컨테이너용 수집 스케줄러 (DSM 작업 스케줄러 대체). 표준 라이브러리만 사용.

- price_collector.py : 매일 PRICE_RUN_AT(기본 01:00, 컨테이너 TZ 기준) 1회
- basecc_collector.py --loop : 상시 구동(간격은 config.json의 basecc_interval_minutes)

각 스크립트는 기존 그대로 서브프로세스로 실행한다. basecc가 죽으면 재시작한다.
"""

import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PRICE_RUN_AT = os.environ.get("PRICE_RUN_AT", "01:00")  # HH:MM


def log(message):
    print(f"[{datetime.now().isoformat(timespec='seconds')}] {message}", flush=True)


def run_script(*args):
    return subprocess.run([sys.executable, "-I", *args], cwd=str(SCRIPT_DIR)).returncode


def basecc_forever():
    while True:
        code = run_script("basecc_collector.py", "--loop")
        log(f"basecc_collector 종료(code={code}) - 30초 뒤 재시작")
        time.sleep(30)


def next_run(hh, mm):
    now = datetime.now()
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target


def main():
    hh, mm = (int(x) for x in PRICE_RUN_AT.split(":"))
    threading.Thread(target=basecc_forever, daemon=True).start()
    log(f"스케줄러 시작: price_collector 매일 {PRICE_RUN_AT}, basecc 상시")
    while True:
        target = next_run(hh, mm)
        log(f"다음 가격 수집: {target.isoformat(timespec='minutes')}")
        while (remaining := (target - datetime.now()).total_seconds()) > 0:
            time.sleep(min(remaining, 60))
        code = run_script("price_collector.py")
        log(f"price_collector 종료(code={code})")


if __name__ == "__main__":
    main()
