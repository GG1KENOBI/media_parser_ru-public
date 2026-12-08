#!/usr/bin/env bash
# Бенчмарк Qwen4 на боевом стеке GeNA: ik_llama.cpp llama-server.
#
# Почему не Ollama: в проде LLM-этапы идут через ik_llama.cpp (порт 8082),
# Ollama остаётся фолбэком и источником эмбеддингов. Этот скрипт:
#   1) собирает свежий ik_llama.cpp с поддержкой Qwen4 (qwen4exp, коммит 5f8a9f89+);
#   2) качает Qwen4-35B-A3B Q4_K_M GGUF с Hugging Face (не Ollama-манифест);
#   3) снимает baseline с текущей прод-модели qwen3.6 на 8082;
#   4) поднимает Qwen4 на 8083 с теми же NUMA/потоками/шаблоном, что и прод;
#   5) гоняет одинаковые промпты через OpenAI-совместимый API и сравнивает
#      latency, prompt processing (pp) и generation (tg).
#
# Прод-сервер 8082 не останавливается: Qwen4 живёт на 8083.
# Запускать на 113 ВНЕ окна автосводок (скрипт сам ждёт, пока 8082 освободится).
#
# Использование:
#   bash bench_qwen4_llamacpp_113.sh
# Переменные:
#   WORK=$HOME/llama_bench
#   PORT=8083
#   MODEL_FILE=$WORK/models/Qwen4-35B-A3B-Q4_K_M.gguf
#   MODEL_URL=... (bartowski Q4_K_M, ~37 ГБ)
#   CHAT_TEMPLATE_FILE=$WORK/scripts/qwen3_no_think.jinja
#   RUNS=2, WARMUP=1, MIN_FREE_RAM_GB=50, MIN_FREE_DISK_GB=45
#   FORCE=1 — не ждать простоя прод-сервера
#   SKIP_BUILD=1 — использовать уже собранный llama-server
#   SKIP_DOWNLOAD=1 — не качать модель
set -uo pipefail

WORK="${WORK:-$HOME/llama_bench}"
SRC="${IK_SRC:-$WORK/ik_llama_qwen4}"
BIN="${LLAMA_SERVER_BIN:-$SRC/build/bin/llama-server}"
MODEL_DIR="${MODEL_DIR:-$WORK/models}"
MODEL_FILE="${MODEL_FILE:-$MODEL_DIR/Qwen4-35B-A3B-Q4_K_M.gguf}"
MODEL_URL="${MODEL_URL:-https://huggingface.co/bartowski/Qwen4-35B-A3B-GGUF/resolve/main/Qwen4-35B-A3B-Q4_K_M.gguf}"
PORT="${PORT:-8083}"
CTX="${CTX:-32768}"
THREADS="${THREADS:-16}"
THREADS_BATCH="${THREADS_BATCH:-16}"
CPUS="${CPUS:-8-35}"
MEM_MODE="${MEM_MODE:-interleave}"
CHAT_TEMPLATE_FILE="${CHAT_TEMPLATE_FILE:-$WORK/scripts/qwen3_no_think.jinja}"
RUNS="${RUNS:-2}"
WARMUP="${WARMUP:-1}"
MIN_FREE_RAM_GB="${MIN_FREE_RAM_GB:-50}"
MIN_FREE_DISK_GB="${MIN_FREE_DISK_GB:-45}"
FORCE="${FORCE:-0}"
SKIP_BUILD="${SKIP_BUILD:-0}"
SKIP_DOWNLOAD="${SKIP_DOWNLOAD:-0}"
CMAKE="${CMAKE:-}"

STAMP="$(date +%Y%m%d_%H%M%S)"
RES="${RES:-$WORK/results}"
LOG="$RES/qwen4_llamacpp_$STAMP.log"
BASE_OUT="$RES/qwen4_baseline_$STAMP.json"
TARGET_OUT="$RES/qwen4_target_$STAMP.json"
SERVER_LOG="$RES/qwen4-server-$STAMP.log"
mkdir -p "$WORK" "$RES" "$MODEL_DIR"

SERVER_PID=""

log() { printf '%s %s\n' "$(date '+%H:%M:%S')" "$*" | tee -a "$LOG"; }
section() { printf '\n=== %s ===\n' "$1" | tee -a "$LOG"; }
die() { log "ОШИБКА: $*"; exit 1; }

cleanup() {
    if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
        log "останавливаю тестовый llama-server (pid $SERVER_PID)"
        kill "$SERVER_PID" 2>/dev/null || true
        for _ in $(seq 1 30); do
            kill -0 "$SERVER_PID" 2>/dev/null || break
            sleep 1
        done
        kill -9 "$SERVER_PID" 2>/dev/null || true
    fi
    SERVER_PID=""
}
trap cleanup EXIT INT TERM

# Единый бенчмарк для baseline и Qwen4: одинаковые промпты, одинаковый API.
# Аргументы: url model label out reasoning_effort
run_bench() {
    local url="$1" model="$2" label="$3" out_path="$4" reasoning_effort="${5:-}"
    python3 - "$url" "$model" "$label" "$out_path" "$RUNS" "$WARMUP" "$reasoning_effort" <<'PY'
import json, statistics, sys, time, urllib.request

url, model, label, out_path, runs, warmup, reasoning_effort = sys.argv[1:8]
runs, warmup = int(runs), int(warmup)

frag = (
    "Банк России повысил ключевую ставку до 21 процента годовых. Регулятор объясняет решение "
    "высоким инфляционным давлением и ростом кредитования. Аналитики отмечают, что стоимость "
    "заимствований для бизнеса вырастет, а спрос на кредиты снизится. Дефицит федерального "
    "бюджета за десять месяцев составил 5,234 триллиона рублей. "
)
PROMPTS = {
    "classify": {
        "prompt": (
            "Ты аналитик медиамониторинга. Оцени новость для сводки «Происшествия». "
            "Верни ТОЛЬКО JSON вида {\"decision\":\"ДА\" или \"НЕТ\",\"reason\":\"кратко\"}. "
            "Новость: В Липецкой области в ДТП с грузовиком погибли подросток и двое взрослых."
        ),
        "max_tokens": 128,
    },
    "summary": {
        "prompt": (
            "Сделай краткую сводку из трёх новостей, 3 пункта, без выдумок. "
            "1) ЦБ сохранил ключевую ставку. 2) В Петербурге восстановили электроснабжение. "
            "3) Минцифры предложило повысить плату за радиочастоты."
        ),
        "max_tokens": 512,
    },
    "dedup": {
        "prompt": (
            "Верни ТОЛЬКО JSON {\"same_event\":true/false,\"reason\":\"кратко\"}. "
            "Заголовок 1: «В Петербурге восстановили электроснабжение после аварии». "
            "Заголовок 2: «Свет вернулся в дома Красносельского района после аварии»."
        ),
        "max_tokens": 128,
    },
    "clean": {
        "prompt": (
            "Очисти новостной текст: убери навигацию, рекламу, подписи к фото и повторы. "
            "Верни только очищенный текст без комментариев.\n\n"
            "Главная / Новости / Экономика. Читать ещё. Подпишитесь на рассылку. "
            "Центральный банк сохранил ключевую ставку на уровне 21% годовых. "
            "Об этом сообщается в пресс-релизе регулятора. Фото: пресс-служба ЦБ. "
            "Реклама. Купите квартиру в новостройке. Читайте также: курс рубля. "
            "Решение принято с учётом высокой инфляции и динамики кредитования."
        ),
        "max_tokens": 512,
    },
    "pp_long": {
        "prompt": "Ниже подборка новостей. Отвечай только словом ДА.\n\n" + frag * 20 + "\n\nОтвет:",
        "max_tokens": 8,
    },
}

def call(prompt, max_tokens):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "temperature": 0.1,
        "max_tokens": max_tokens,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if reasoning_effort:
        body["reasoning_effort"] = reasoning_effort
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = time.time()
    with urllib.request.urlopen(req, timeout=1800) as resp:
        raw = resp.read()
    elapsed = time.time() - started
    data = json.loads(raw)
    msg = data["choices"][0]["message"]
    timings = data.get("timings") or {}
    usage = data.get("usage") or {}
    prompt_n = timings.get("prompt_n") or usage.get("prompt_tokens") or 0
    pred_n = timings.get("predicted_n") or usage.get("completion_tokens") or 0
    pp = timings.get("prompt_per_second")
    tg = timings.get("predicted_per_second")
    if not tg and pred_n and elapsed:
        tg = pred_n / elapsed
    content = (msg.get("content") or "")
    return {
        "wall_s": round(elapsed, 3),
        "prompt_tokens": prompt_n,
        "completion_tokens": pred_n,
        "pp_tok_s": round(pp, 2) if pp else None,
        "tg_tok_s": round(tg, 2) if tg else None,
        "content": content[:800],
        "reasoning": (msg.get("reasoning_content") or "")[:300],
        "think_leak": ("<think" in content) or bool(msg.get("reasoning_content")),
    }

print(f"\n[{label}] warmup={warmup}, runs={runs}")
for _ in range(warmup):
    try:
        call("Ответь одним словом: ок", 8)
    except Exception as exc:
        print(f"warmup ERROR: {exc}")

results = {}
for name, spec in PROMPTS.items():
    rows = []
    for i in range(runs):
        try:
            row = call(spec["prompt"], spec["max_tokens"])
            rows.append(row)
            print(
                f"{name} run={i+1}: wall={row['wall_s']}s "
                f"pp={row['pp_tok_s']} tg={row['tg_tok_s']} "
                f"prompt_n={row['prompt_tokens']} out_n={row['completion_tokens']} "
                f"think={row['think_leak']}"
            )
        except Exception as exc:
            print(f"{name} run={i+1}: ERROR {exc}")
    if rows:
        results[name] = {
            "prompt": spec["prompt"][:500],
            "max_tokens": spec["max_tokens"],
            "runs": rows,
            "median": {
                "wall_s": round(statistics.median(r["wall_s"] for r in rows), 3),
                "tg_tok_s": round(statistics.median(
                    r["tg_tok_s"] for r in rows if r["tg_tok_s"]), 2
                ) if any(r["tg_tok_s"] for r in rows) else None,
                "pp_tok_s": round(statistics.median(
                    r["pp_tok_s"] for r in rows if r["pp_tok_s"]), 2
                ) if any(r["pp_tok_s"] for r in rows) else None,
                "completion_tokens": round(statistics.median(
                    r["completion_tokens"] for r in rows), 1),
            },
        }

payload = {"label": label, "model": model, "url": url, "results": results}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(payload, fh, ensure_ascii=False, indent=1)
print(f"saved: {out_path}")
PY
}

# ── 1) проверка окружения ────────────────────────────────────────────
section "1) Окружение"
log "WORK=$WORK"
log "SRC=$SRC"
log "BIN=$BIN"
log "MODEL_FILE=$MODEL_FILE"
log "PORT=$PORT, ctx=$CTX, t=$THREADS, tb=$THREADS_BATCH, cpus=$CPUS, mem=$MEM_MODE"

command -v curl >/dev/null || die "нет curl"
command -v python3 >/dev/null || die "нет python3"
command -v numactl >/dev/null || die "нет numactl"
command -v git >/dev/null || die "нет git"
if [ -z "$CMAKE" ]; then
    CMAKE="$(command -v cmake || true)"
fi
if [ -z "$CMAKE" ] && [ -x "$WORK/cmake/bin/cmake" ]; then
    CMAKE="$WORK/cmake/bin/cmake"
fi
[ -n "$CMAKE" ] || die "нет cmake"
log "cmake: $CMAKE ($("$CMAKE" --version | head -1))"

AVAIL_RAM="$(free -g | awk '/^Mem:/{print $7}')"
AVAIL_DISK="$(df -BG --output=avail "$MODEL_DIR" | tail -1 | tr -dc '0-9')"
log "RAM available: ${AVAIL_RAM}G, disk available: ${AVAIL_DISK}G"
[ -n "$AVAIL_DISK" ] && [ "$AVAIL_DISK" -lt "$MIN_FREE_DISK_GB" ] && \
    die "мало места: ${AVAIL_DISK}G < ${MIN_FREE_DISK_GB}G"
[ -n "$AVAIL_RAM" ] && [ "$AVAIL_RAM" -lt "$MIN_FREE_RAM_GB" ] && \
    log "ВНИМАНИЕ: свободной RAM ${AVAIL_RAM}G < ${MIN_FREE_RAM_GB}G; модель ~37 ГБ + прод ~22 ГБ"

# ── 2) сборка ik_llama.cpp с Qwen4 ───────────────────────────────────
section "2) ik_llama.cpp с поддержкой Qwen4"
if [ "$SKIP_BUILD" != "1" ]; then
    if [ ! -d "$SRC/.git" ]; then
        if [ -d "$WORK/ik_llama.cpp/.git" ]; then
            log "делаю отдельный worktree из $WORK/ik_llama.cpp (прод-бинарник не трогаю)"
            git -C "$WORK/ik_llama.cpp" fetch --depth 1 origin master 2>&1 | tee -a "$LOG" || \
                git -C "$WORK/ik_llama.cpp" fetch --depth 1 origin main 2>&1 | tee -a "$LOG" || \
                die "не удалось обновить git в $WORK/ik_llama.cpp"
            git -C "$WORK/ik_llama.cpp" worktree add --detach "$SRC" FETCH_HEAD 2>&1 | tee -a "$LOG" || \
                die "не удалось создать worktree $SRC"
        else
            log "клонирую ik_llama.cpp"
            git clone --depth 1 https://github.com/ikawrakow/ik_llama.cpp "$SRC" 2>&1 | tee -a "$LOG" || \
                die "не удалось клонировать ik_llama.cpp"
        fi
    fi
    [ -d "$SRC" ] || die "нет исходников ik_llama.cpp в $SRC"

    if ! grep -Rqi -e "qwen4exp" -e "QWEN4" "$SRC/src" 2>/dev/null; then
        die "в исходниках нет qwen4exp — обнови ik_llama.cpp до коммита 5f8a9f89 или новее"
    fi

    log "собираю llama-server (GGML_NATIVE=ON)..."
    "$CMAKE" -S "$SRC" -B "$SRC/build" \
        -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON >"$RES/qwen4-configure-$STAMP.log" 2>&1 || \
        die "cmake configure не удался; лог: $RES/qwen4-configure-$STAMP.log"
    "$CMAKE" --build "$SRC/build" --target llama-server -j "$(nproc)" 2>&1 | tee -a "$LOG"
    BUILD_RC="${PIPESTATUS[0]}"
    [ "$BUILD_RC" -eq 0 ] || die "сборка llama-server не удалась (exit $BUILD_RC)"
fi
[ -x "$BIN" ] || die "llama-server не собран: $BIN"

# ── 3) модель Qwen4 GGUF ─────────────────────────────────────────────
section "3) Модель Qwen4"
if [ "$SKIP_DOWNLOAD" != "1" ] && [ ! -s "$MODEL_FILE" ]; then
    log "качаю Qwen4 Q4_K_M (~37 ГБ): $MODEL_URL"
    log "частичный файл: $MODEL_FILE.part (докачка поддерживается)"
    # HF CDN иногда рвёт HTTP/2 на больших файлах — качаем по HTTP/1.1
    # и докачиваем с места обрыва (--retry-all-errors).
    curl -fL --http1.1 --retry 10 --retry-delay 10 --retry-all-errors \
        -C - -o "$MODEL_FILE.part" "$MODEL_URL" 2>&1 | tee -a "$LOG" || \
        die "не удалось скачать модель; проверь ссылку/место и запусти снова"
    mv "$MODEL_FILE.part" "$MODEL_FILE"
fi
[ -s "$MODEL_FILE" ] || die "нет файла модели: $MODEL_FILE (SKIP_DOWNLOAD=1?)"
MAGIC="$(head -c 4 "$MODEL_FILE")"
[ "$MAGIC" = "GGUF" ] || die "файл модели не GGUF (magic=$MAGIC)"
log "модель: $MODEL_FILE ($(du -h "$MODEL_FILE" | cut -f1))"

# ── 4) ждём, пока прод не считает сводку ─────────────────────────────
section "4) Прод 8082"
PROD_OK=0
if curl -sf http://127.0.0.1:8082/health >/tmp/qwen4_prod_health.json 2>/dev/null; then
    log "прод health: $(cat /tmp/qwen4_prod_health.json)"
    if [ "$FORCE" != "1" ]; then
        for i in $(seq 1 30); do
            if grep -q '"slots_processing":0' /tmp/qwen4_prod_health.json; then
                break
            fi
            log "прод занят ($(cat /tmp/qwen4_prod_health.json)); жду 10 с ($i/30)"
            sleep 10
            curl -sf http://127.0.0.1:8082/health >/tmp/qwen4_prod_health.json 2>/dev/null || true
        done
        grep -q '"slots_processing":0' /tmp/qwen4_prod_health.json || \
            die "прод всё ещё занят; дождись конца сводки или запусти с FORCE=1"
    fi
    PROD_OK=1
else
    log "ВНИМАНИЕ: 8082 недоступен — baseline qwen3.6 будет пропущен"
fi

# ── 5) baseline qwen3.6 через прод 8082 ──────────────────────────────
section "5) Baseline qwen3.6 (llama-server 8082)"
if [ "$PROD_OK" = "1" ]; then
    run_bench "http://127.0.0.1:8082/v1/chat/completions" \
        "qwen3.6" "qwen3.6 (прод 8082)" "$BASE_OUT" "" 2>&1 | tee -a "$LOG"
else
    log "baseline пропущен"
fi

# ── 6) тестовый Qwen4 на 8083 ────────────────────────────────────────
section "6) Qwen4 llama-server 8083"
if pgrep -f "llama-server.*--port $PORT" >/dev/null 2>&1; then
    die "порт $PORT уже занят llama-server; останови его или задай PORT="
fi

TMPL_ARGS=()
if [ -n "$CHAT_TEMPLATE_FILE" ] && [ -f "$CHAT_TEMPLATE_FILE" ]; then
    log "chat template: $CHAT_TEMPLATE_FILE (thinking выключен)"
    TMPL_ARGS+=(--chat-template-file "$CHAT_TEMPLATE_FILE")
else
    log "chat template: встроенный из GGUF (--jinja, reasoning_effort=off)"
    TMPL_ARGS+=(--jinja)
fi

MEM_ARGS=()
if [ "$MEM_MODE" = "interleave" ]; then
    MEM_ARGS+=(--interleave=all)
elif [ "$MEM_MODE" = "bind" ]; then
    MEM_ARGS+=(--membind=1)
fi

log "запускаю: $BIN -m $MODEL_FILE -t $THREADS -tb $THREADS_BATCH -c $CTX --port $PORT"
nohup numactl --physcpubind="$CPUS" "${MEM_ARGS[@]}" \
    "$BIN" -m "$MODEL_FILE" \
    -t "$THREADS" -tb "$THREADS_BATCH" -c "$CTX" \
    "${TMPL_ARGS[@]}" \
    --host 127.0.0.1 --port "$PORT" >>"$SERVER_LOG" 2>&1 &
SERVER_PID=$!
log "pid=$SERVER_PID, лог: $SERVER_LOG"

READY=0
for i in $(seq 1 180); do
    if curl -sf "http://127.0.0.1:$PORT/health" >/tmp/qwen4_test_health.json 2>/dev/null; then
        READY=1
        log "сервер готов: $(cat /tmp/qwen4_test_health.json)"
        break
    fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
        log "сервер упал при загрузке; последние строки лога:"
        tail -40 "$SERVER_LOG" | tee -a "$LOG"
        die "llama-server не запустился"
    fi
    sleep 2
done
[ "$READY" = "1" ] || { tail -40 "$SERVER_LOG" | tee -a "$LOG"; die "сервер не поднялся за 6 минут"; }

# ── 7) Qwen4 benchmark ───────────────────────────────────────────────
section "7) Qwen4 benchmark"
run_bench "http://127.0.0.1:$PORT/v1/chat/completions" \
    "qwen4" "Qwen4-35B-A3B Q4_K_M (тест 8083)" "$TARGET_OUT" "off" 2>&1 | tee -a "$LOG"

cleanup

# ── 8) сравнение ─────────────────────────────────────────────────────
section "8) Сравнение"
if [ -f "$BASE_OUT" ] && [ -f "$TARGET_OUT" ]; then
    python3 - "$BASE_OUT" "$TARGET_OUT" <<'PY' 2>&1 | tee -a "$LOG"
import json, sys

base = json.load(open(sys.argv[1], encoding="utf-8"))
target = json.load(open(sys.argv[2], encoding="utf-8"))

print(f"baseline: {base['label']} ({base['model']})")
print(f"target:   {target['label']} ({target['model']})")
print()
print(f"{'prompt':10} {'base wall':>10} {'q4 wall':>9} {'x':>6} "
      f"{'base tg':>8} {'q4 tg':>7} {'x':>6} "
      f"{'base pp':>8} {'q4 pp':>7} {'x':>6}")
for name in base["results"]:
    if name not in target["results"]:
        continue
    b = base["results"][name]["median"]
    t = target["results"][name]["median"]
    def ratio(a, c):
        return f"{c/a:.2f}" if a and c else "-"
    print(f"{name:10} {b['wall_s']:10.2f} {t['wall_s']:9.2f} "
          f"{ratio(b['wall_s'], t['wall_s']):>6} "
          f"{str(b['tg_tok_s'] or '-'):>8} {str(t['tg_tok_s'] or '-'):>7} "
          f"{ratio(b['tg_tok_s'], t['tg_tok_s']):>6} "
          f"{str(b['pp_tok_s'] or '-'):>8} {str(t['pp_tok_s'] or '-'):>7} "
          f"{ratio(b['pp_tok_s'], t['pp_tok_s']):>6}")
print()
print("x < 1 — Qwen4 быстрее/меньше, x > 1 — медленнее.")
PY
else
    log "сравнение пропущено: нет $BASE_OUT или $TARGET_OUT"
fi

section "Готово"
log "лог:      $LOG"
log "baseline: $BASE_OUT"
log "Qwen4:    $TARGET_OUT"
log "сервер:   $SERVER_LOG"
log "Прод 8082 не останавливался. Для переключения прода: обновить systemd-юнит"
log "на новый GGUF/бинарник, перезапустить llama-server и проверить /health."
