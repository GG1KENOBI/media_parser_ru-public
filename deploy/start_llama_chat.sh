#!/usr/bin/env bash
# Чат-инстанс ik_llama.cpp для Open WebUI (порт 8084).
# Отдельно от прод-классификатора на 8082: чат на NUMA node 0, прод на node 1.
# -tb 16 вместо 36 — меньше барьерного overhead при параллельной работе.
set -uo pipefail
W="$HOME/llama_bench"
SRV="$W/ik_llama.cpp/build/bin/llama-server"
MODEL="/usr/share/ollama/.ollama/models/blobs/sha256-900dde62fb7ebe8a5a25e35d5b7633f403f226a310965fed51d50f5238ba145a"
TPL="$W/scripts/qwen3_no_think.jinja"
PORT="${LLAMA_CHAT_PORT:-8084}"
NUMA_NODE="${LLAMA_CHAT_NUMA_NODE:-0}"
# Чату — только 8 физических ядер node 0 (0-7), чтобы не мешать сводкам.
CPUS="${LLAMA_CHAT_CPUS:-0-7}"
THREADS="${LLAMA_CHAT_THREADS:-8}"
THREADS_BATCH="${LLAMA_CHAT_THREADS_BATCH:-8}"
NO_MMAP="${LLAMA_CHAT_NO_MMAP:-1}"
MEM_MODE="${LLAMA_CHAT_MEM_MODE:-bind}"
RES="$W/results"
PIDF="$RES/llama-chat-$PORT.pid"
LOG="$RES/llama-chat-$PORT.log"
mkdir -p "$RES"

start() {
    if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then
        echo "already running (pid $(cat "$PIDF"), port $PORT)"
        return 0
    fi
    if pgrep -f "llama-server.*--port $PORT" >/dev/null 2>&1; then
        echo "port $PORT is already used by llama-server; stop it first" >&2
        return 1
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
    nohup numactl --physcpubind="$CPUS" "${MEM_BIND[@]}" \
        "$SRV" -m "$MODEL" --alias qwen3.6-fast \
        -t "$THREADS" -tb "$THREADS_BATCH" -c 32768 \
        "${MEM_ARGS[@]}" \
        --chat-template-file "$TPL" \
        --reasoning-format deepseek \
        --host 0.0.0.0 --port "$PORT" >> "$LOG" 2>&1 &
    echo $! > "$PIDF"
    echo "started chat server (pid $(cat "$PIDF"), port $PORT, numa node $NUMA_NODE, cpus $CPUS, mem $MEM_MODE, t $THREADS, tb $THREADS_BATCH, no-mmap $NO_MMAP)"
}

stop() {
    local pid=""
    if [ -f "$PIDF" ]; then
        pid="$(cat "$PIDF")"
        rm -f "$PIDF"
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
    if [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null; then
        echo "running (pid $(cat "$PIDF"), port $PORT)"
    else
        echo "not running (port $PORT)"
    fi
}

case "${1:-start}" in
    start) start ;;
    stop) stop ;;
    restart) stop; sleep 2; start ;;
    status) status ;;
    *) echo "usage: $0 [start|stop|restart|status]"; exit 1 ;;
esac
