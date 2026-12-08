#!/usr/bin/env bash
# Прод-инстанс ik_llama.cpp llama-server для GeNA 2.0.
# Боевая конфигурация: NUMA node 1, -t 16 -tb 16 -c 32768, порт 8082.
# Использование: start_llama_server.sh [start|stop|restart|status]
#
# NUMA: чат-инстанс (8084) живёт на node 0, прод — на node 1.
# Память фиксируется через numactl --membind и --no-mmap, чтобы веса
# не читались через межузловой линк. Это убирает просадку prompt-фазы,
# когда чат и сводки работают одновременно.
set -uo pipefail

BASE_DIR="${LLAMA_BENCH_DIR:-$HOME/llama_bench}"
BIN="$BASE_DIR/ik_llama.cpp/build/bin/llama-server"
MODEL="${LLAMA_GGUF:-/usr/share/ollama/.ollama/models/blobs/sha256-900dde62fb7ebe8a5a25e35d5b7633f403f226a310965fed51d50f5238ba145a}"
PORT="${LLAMA_PORT:-8082}"
HOST="${LLAMA_HOST:-0.0.0.0}"
CTX="${LLAMA_CTX:-32768}"
THREADS="${LLAMA_THREADS:-16}"
THREADS_BATCH="${LLAMA_THREADS_BATCH:-16}"
NUMA_NODE="${LLAMA_NUMA_NODE:-1}"
# Приоритет — сводки: прод получает 28 физических ядер (8-17 на node 0
# и 18-35 на node 1), чат забирает только 0-7. HT-siblings не используем.
CPUS="${LLAMA_CPUS:-8-35}"
NO_MMAP="${LLAMA_NO_MMAP:-0}"
# interleave — страницы в обоих узлах: максимум пропускной способности
# для сводок. Чат при этом сидит на node 0 и делит только его память.
MEM_MODE="${LLAMA_MEM_MODE:-interleave}"
# Шаблон чата. По умолчанию — файл с принудительным enable_thinking=false:
# ik-билд не пробрасывает chat-template-kwargs в шаблон GGUF, а без этого
# модель уходит в thinking (теряет до 1600 токенов и время на размышления).
# Альтернатива: LLAMA_CHAT_TEMPLATE=chatml (как у Ollama).
CHAT_TEMPLATE="${LLAMA_CHAT_TEMPLATE:-}"
CHAT_TEMPLATE_FILE="${LLAMA_CHAT_TEMPLATE_FILE:-$BASE_DIR/scripts/qwen3_no_think.jinja}"
LOG_DIR="${LLAMA_LOG_DIR:-$BASE_DIR/results}"
PID_FILE="$LOG_DIR/llama-server-$PORT.pid"
LOG_FILE="$LOG_DIR/llama-server-$PORT.log"

start() {
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        echo "already running (pid $(cat "$PID_FILE"), port $PORT)"
        return 0
    fi
    if pgrep -f "llama-server.*--port $PORT" >/dev/null 2>&1; then
        echo "port $PORT is already used by llama-server; stop it first" >&2
        return 1
    fi
    mkdir -p "$LOG_DIR"
    local TMPL_ARGS=()
    if [ -n "$CHAT_TEMPLATE_FILE" ] && [ -f "$CHAT_TEMPLATE_FILE" ]; then
        TMPL_ARGS+=(--chat-template-file "$CHAT_TEMPLATE_FILE")
    elif [ -n "$CHAT_TEMPLATE" ]; then
        TMPL_ARGS+=(--chat-template "$CHAT_TEMPLATE")
    fi
    local MEM_ARGS=()
    if [ "$NO_MMAP" = "1" ]; then
        MEM_ARGS+=(--no-mmap)
    fi
    local MEM_BIND=()
    if [ "$MEM_MODE" = "interleave" ]; then
        MEM_BIND+=(--interleave=all)
    elif [ "$MEM_MODE" = "bind" ]; then
        MEM_BIND+=(--membind="$NUMA_NODE")
    fi
    # --numa isolate/numactl не используем: карту CPU и память задаёт
    # внешний numactl, иначе внутренняя логика может переопределить affinity.
    nohup numactl --physcpubind="$CPUS" "${MEM_BIND[@]}" \
        "$BIN" -m "$MODEL" \
        -t "$THREADS" -tb "$THREADS_BATCH" -c "$CTX" \
        "${MEM_ARGS[@]}" \
        "${TMPL_ARGS[@]}" \
        --host "$HOST" --port "$PORT" >> "$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"
    echo "started (pid $(cat "$PID_FILE"), port $PORT, ctx $CTX, numa node $NUMA_NODE, cpus $CPUS, mem $MEM_MODE, tb $THREADS_BATCH, no-mmap $NO_MMAP)"
}

stop() {
    local pid=""
    if [ -f "$PID_FILE" ]; then
        pid="$(cat "$PID_FILE")"
        rm -f "$PID_FILE"
    fi
    if [ -z "$pid" ]; then
        pid="$(pgrep -f "llama-server.*--port $PORT" | head -1 || true)"
    fi
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        kill "$pid" 2>/dev/null || true
        for _ in $(seq 1 30); do
            kill -0 "$pid" 2>/dev/null || break
            sleep 1
        done
        if kill -0 "$pid" 2>/dev/null; then
            kill -9 "$pid" 2>/dev/null || true
        fi
        echo "stopped (pid $pid)"
    else
        echo "not running (port $PORT)"
    fi
}

status() {
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        echo "running (pid $(cat "$PID_FILE"), port $PORT)"
    else
        echo "not running (port $PORT)"
    fi
}

case "${1:-start}" in
    start)   start ;;
    stop)    stop ;;
    restart) stop; sleep 2; start ;;
    status)  status ;;
    *) echo "usage: $0 [start|stop|restart|status]"; exit 1 ;;
esac
