#!/usr/bin/env bash
# Сторож приоритета сводок: пока 8082 обрабатывает запрос, чат 8084 остановлен.
# Когда 8082 простаивает CHAT_WATCHDOG_IDLE_GRACE секунд — чат поднимается.
# Так сводки получают все 28 ядер и полную память, а не делят их с чатом.
set -uo pipefail
W="${LLAMA_BENCH_DIR:-$HOME/llama_bench}"
CHAT="$W/scripts/start_llama_chat.sh"
FLAG="$W/results/chat-paused-by-watchdog"
LOG="$W/results/chat-watchdog.log"
INTERVAL="${CHAT_WATCHDOG_INTERVAL:-2}"
GRACE="${CHAT_WATCHDOG_IDLE_GRACE:-90}"
mkdir -p "$W/results"

log() { echo "$(date '+%F %T') $*" >> "$LOG"; }
chat_running() { pgrep -f "llama-server.*--port 8084" >/dev/null 2>&1; }

log "watchdog started (interval ${INTERVAL}s, idle grace ${GRACE}s)"
while true; do
    H=$(curl -sS -m 3 http://127.0.0.1:8082/health 2>/dev/null || true)
    now=$(date +%s)
    if echo "$H" | grep -q '"slots_processing":[[:space:]]*[1-9]'; then
        # Прод занят: запоминаем время последней активности и гасим чат.
        echo "$now" > "$FLAG"
        if chat_running; then
            log "8082 busy -> stop chat"
            "$CHAT" stop >> "$LOG" 2>&1 || true
            log "chat stopped"
        fi
    elif [ -f "$FLAG" ]; then
        last=$(cat "$FLAG" 2>/dev/null || echo 0)
        if [ $((now - last)) -ge "$GRACE" ]; then
            if chat_running; then
                rm -f "$FLAG"
                log "8082 idle -> chat already running"
            else
                log "8082 idle ${GRACE}s -> start chat"
                "$CHAT" start >> "$LOG" 2>&1 || true
                rm -f "$FLAG"
                log "chat started"
            fi
        fi
    fi
    sleep "$INTERVAL"
done
