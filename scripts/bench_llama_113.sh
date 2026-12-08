#!/usr/bin/env bash
# bench_llama_113.sh — Ollama vs llama.cpp на сервере 113 (Ubuntu 24.04, CPU-only)
#
# Железо: 2× Xeon (72 потока, 2 NUMA), AVX-512 + AVX512_VNNI, 125 ГБ RAM.
# Цель: понять, сколько даёт сборка llama.cpp под этот CPU против Ollama
# (qwen3.6:latest, 36B MoE Q4_K_M; базлайн ~8 t/s генерация, ~107 t/s промпт).
#
# Что делает:
#   0) CPU/RAM/NUMA + AVX-флаги;
#   1) базлайн Ollama через /api/chat (тот же pp/tg на этом же железе);
#   2) выгрузка модели из Ollama (keep_alive=0);
#   3) поиск GGUF по манифесту Ollama (blob-имя != digest модели);
#   4) если нет cmake — качается portable-версия (без sudo);
#   5) llama.cpp: официальный ubuntu-релиз (generic) + сборка GGML_NATIVE=ON
#      на самом сервере (профит от AVX-512/VNNI);
#   6) пробные прогоны, полная матрица на лучшей: -fa 0/1 × -b 512/2048,
#      затем KV q8_0 + ub 512;
#   7) логи в $WORK/results/.
#
# Запускать ВНЕ окна автосводок (грузит 24 ГБ модели в RAM):
#   bash bench_llama_113.sh
# Переменные: MODEL_NAME, WORK, OLLAMA_URL, PP_FULL, NG. IK=1 — собрать и
# ik_llama.cpp (форк с CPU-ядрами под MoE, обычно ещё +50–100% к tg).
set -uo pipefail

MODEL_NAME="${MODEL_NAME:-qwen3.6:latest}"
OLLAMA_URL="${OLLAMA_URL:-http://127.0.0.1:11434}"
WORK="${WORK:-$HOME/llama_bench}"
PP_FULL="${PP_FULL:-2048}"
NG="${NG:-128}"
STAMP="$(date +%Y%m%d_%H%M%S)"
RES="$WORK/results"
mkdir -p "$WORK" "$RES"
LOG="$RES/bench_$STAMP.log"

log()     { printf '%s\n' "$*" | tee -a "$LOG"; }
section() { printf '\n=== %s ===\n' "$1" | tee -a "$LOG"; }

# ── 0) железо ────────────────────────────────────────────────────────
section "0) CPU / RAM"
LC_ALL=C lscpu | grep -E 'Model name|^CPU\(s\)|Thread\(s\) per core|Core\(s\) per socket|Socket\(s\)|NUMA node\(s\)' | tee -a "$LOG"
FLAGS="$(grep -oE 'avx512[a-z_0-9]*|avx2|avx_vnni|amx[a-z_0-9]*' /proc/cpuinfo | sort -u | tr '\n' ' ')"
log "Флаги:    $FLAGS"
free -g | head -2 | tee -a "$LOG"
df -h "$HOME" | tail -1 | tee -a "$LOG"
THREADS=$(LC_ALL=C lscpu | awk '
  /^Socket\(s\):/            { for(i=2;i<=NF;i++) if($i ~ /^[0-9]+$/) { s=$i; break } }
  /^Core\(s\) per socket:/   { for(i=2;i<=NF;i++) if($i ~ /^[0-9]+$/) { c=$i; break } }
  END { print (s>0&&c>0) ? s*c : 0 }')
case "$THREADS" in ''|*[!0-9]*) THREADS=0;; esac
if [ "$THREADS" -lt 1 ]; then
  THREADS=$(( $(nproc) / 2 ))
  [ "$THREADS" -lt 1 ] && THREADS=1
fi
log "Потоков для llama.cpp: $THREADS (физ. ядра)"

# ── 1) базлайн Ollama ───────────────────────────────────────────────
section "1) Базлайн Ollama ($MODEL_NAME)"
python3 - "$OLLAMA_URL" "$MODEL_NAME" <<'PYEOF' 2>&1 | tee -a "$LOG"
import json, sys, time, urllib.request

base, model = sys.argv[1:3]
frag = ("Банк России повысил ключевую ставку до 21 процента годовых. Регулятор объясняет решение "
        "высоким инфляционным давлением и ростом кредитования. Аналитики отмечают, что стоимость "
        "заимствований для бизнеса вырастет, а спрос на кредиты снизится. Дефицит федерального "
        "бюджета за десять месяцев составил 5,234 триллиона рублей. ")
prompt = "Ниже подборка новостей. Отвечай только словом ДА.\n\n" + frag * 20 + "\n\nОтвет:"

for rep in (1, 2):
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False, "think": False, "keep_alive": "10m",
        "options": {"temperature": 0.1, "num_ctx": 8192, "num_predict": 48},
    }).encode()
    req = urllib.request.Request(base + "/api/chat", data=body, headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=900) as r:
            d = json.loads(r.read())
        pp = d.get("prompt_eval_count", 0) / max(d.get("prompt_eval_duration", 1) / 1e9, 1e-9)
        tg = d.get("eval_count", 0) / max(d.get("eval_duration", 1) / 1e9, 1e-9)
        print(f"rep={rep} wall={time.time()-t0:.1f}s load_s={d.get('load_duration',0)/1e9:.1f} "
              f"prompt_n={d.get('prompt_eval_count')} pp_tok_s={pp:.1f} "
              f"gen_n={d.get('eval_count')} tg_tok_s={tg:.2f}")
    except Exception as e:
        print(f"rep={rep} ERROR {e}")
PYEOF

# ── 2) выгрузка модели из Ollama ────────────────────────────────────
section "2) Выгрузка модели из Ollama"
python3 - "$OLLAMA_URL" "$MODEL_NAME" <<'PYEOF' 2>&1 | tee -a "$LOG"
import json, sys, urllib.request
base, model = sys.argv[1:3]
body = json.dumps({"model": model, "keep_alive": 0}).encode()
req = urllib.request.Request(base + "/api/generate", data=body, headers={"Content-Type": "application/json"})
try:
    urllib.request.urlopen(req, timeout=120)
    print("модель выгружена")
except Exception as e:
    print(f"не удалось выгрузить: {e}")
PYEOF

# ── 3) поиск GGUF ────────────────────────────────────────────────────
section "3) Поиск GGUF"
OLLAMA_DIR=""
for d in /usr/share/ollama/.ollama "$HOME/.ollama"; do
    [ -d "$d/models" ] && OLLAMA_DIR="$d" && break
done
[ -n "$OLLAMA_DIR" ] || { log "ОШИБКА: хранилище Ollama не найдено"; exit 1; }
log "Хранилище Ollama: $OLLAMA_DIR"

NAME="${MODEL_NAME%%:*}"; TAG="${MODEL_NAME##*:}"
MANIFEST="$OLLAMA_DIR/models/manifests/registry.ollama.ai/library/$NAME/$TAG"
BLOB_SHA="$(python3 - "$MANIFEST" <<'PYEOF' 2>/dev/null
import json, sys
m = json.load(open(sys.argv[1]))
for l in m.get("layers", []):
    if l.get("mediaType") == "application/vnd.ollama.image.model":
        print(l["digest"]); break
PYEOF
)"
GGUF=""
[ -n "$BLOB_SHA" ] && [ -f "$OLLAMA_DIR/models/blobs/$BLOB_SHA" ] && GGUF="$OLLAMA_DIR/models/blobs/$BLOB_SHA"
if [ -z "$GGUF" ]; then
    GGUF="$(find "$OLLAMA_DIR/models/blobs" -maxdepth 1 -size +20G 2>/dev/null | head -1)"
fi
[ -n "$GGUF" ] || { log "ОШИБКА: GGUF не найден"; exit 1; }
log "GGUF: $GGUF ($(du -h "$GGUF" | cut -f1))"

# ── 4) тулчейн (+ portable cmake без sudo) ──────────────────────────
section "4) Тулчейн"
MISSING=""
for c in gcc g++ make git; do command -v "$c" >/dev/null 2>&1 || MISSING="$MISSING $c"; done
[ -n "$MISSING" ] && { log "ОШИБКА: нет тулчейна:$MISSING"; exit 1; }
if ! command -v cmake >/dev/null 2>&1; then
    log "cmake отсутствует — качаю portable..."
    if [ ! -x "$WORK/cmake/bin/cmake" ]; then
        URL="$(curl -fsSL https://api.github.com/repos/Kitware/CMake/releases/latest \
               | grep -oP '"browser_download_url":\s*"\K[^"]+linux-x86_64\.tar\.gz(?=")' | head -1)"
        [ -n "$URL" ] || { log "ОШИБКА: не нашли portable cmake"; exit 1; }
        curl -fsSL -o "$WORK/cmake.tar.gz" "$URL"
        tar -xzf "$WORK/cmake.tar.gz" -C "$WORK"
        mv "$WORK"/cmake-*-linux-x86_64 "$WORK/cmake"
    fi
    export PATH="$WORK/cmake/bin:$PATH"
fi
log "gcc: $(gcc --version | head -1)"
log "cmake: $(cmake --version | head -1)"

# ── 5) llama.cpp: generic релиз + native сборка ───────────────────────
section "5) Загрузка/сборка llama.cpp"
GENERIC_BENCH=""
if [ "${SKIP_GENERIC:-0}" != "1" ]; then
    if [ ! -f "$WORK/generic/llama-bench" ]; then
        TAG="$(curl -fsSL https://api.github.com/repos/ggml-org/llama.cpp/releases/latest | grep -oP '"tag_name":\s*"\K[^"]+' | head -1)"
        log "релиз llama.cpp: ${TAG:-?}"
        URL="$(curl -fsSL https://api.github.com/repos/ggml-org/llama.cpp/releases/latest \
              | grep -oP '"browser_download_url":\s*"\K[^"]*ubuntu[^"]*x64[^"]*\.zip(?=")' | head -1)"
        if [ -n "$URL" ]; then
            curl -fsSL -o "$WORK/generic.zip" "$URL"
            mkdir -p "$WORK/generic" && unzip -oq "$WORK/generic.zip" -d "$WORK/generic"
        else
            log "ubuntu-ассет в релизе не найден — сравниваем только со своей сборкой"
        fi
    fi
    [ -f "$WORK/generic/llama-bench" ] && GENERIC_BENCH="$WORK/generic/llama-bench"
fi

if [ ! -f "$WORK/llama.cpp/build-native/bin/llama-bench" ]; then
    [ -d "$WORK/llama.cpp" ] || git clone --depth 1 https://github.com/ggml-org/llama.cpp "$WORK/llama.cpp" 2>&1 | tee -a "$LOG"
    log "сборка native (GGML_NATIVE=ON, потоки: $THREADS)..."
    rm -rf "$WORK/llama.cpp/build-native"
    cmake -S "$WORK/llama.cpp" -B "$WORK/llama.cpp/build-native" \
          -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON >"$RES/configure_$STAMP.log" 2>&1
    echo "configure: exit=$? (лог: $RES/configure_$STAMP.log)" | tee -a "$LOG"
    cmake --build "$WORK/llama.cpp/build-native" --target llama-bench -j "$THREADS" >"$RES/build_$STAMP.log" 2>&1
    BUILD_RC=$?
    tail -3 "$RES/build_$STAMP.log" | tee -a "$LOG"
    [ $BUILD_RC -ne 0 ] && { log "ОШИБКА: сборка не удалась, полный лог: $RES/build_$STAMP.log"; exit 1; }
fi
NATIVE_BENCH="$WORK/llama.cpp/build-native/bin/llama-bench"
[ -x "$NATIVE_BENCH" ] || { log "ОШИБКА: native llama-bench не собрался"; exit 1; }
log "native:  $NATIVE_BENCH"

# опционально: ik_llama.cpp (форк с CPU-ядрами под MoE) — IK=1
IK_BENCH=""
if [ "${IK:-0}" = "1" ]; then
    section "5b) ik_llama.cpp (форк)"
    if [ ! -d "$WORK/ik_llama.cpp" ]; then
        git clone --depth 1 https://github.com/ikawrakow/ik_llama.cpp "$WORK/ik_llama.cpp" 2>&1 | tee -a "$LOG"
    fi
    if [ ! -f "$WORK/ik_llama.cpp/build/bin/llama-bench" ]; then
        cmake -S "$WORK/ik_llama.cpp" -B "$WORK/ik_llama.cpp/build" \
              -DCMAKE_BUILD_TYPE=Release -DGGML_NATIVE=ON >/dev/null 2>&1
        cmake --build "$WORK/ik_llama.cpp/build" --target llama-bench -j "$THREADS" 2>&1 | tail -3 | tee -a "$LOG"
    fi
    [ -x "$WORK/ik_llama.cpp/build/bin/llama-bench" ] && IK_BENCH="$WORK/ik_llama.cpp/build/bin/llama-bench"
fi

# ── 6) пробы и матрица ────────────────────────────────────────────────
section "6) Пробы (p512/n64)"
tg_of() { grep -oP '\|\s*tg64\s*\|\s*\K[\d.]+' "$1" | tail -1; }
BENCHES="$NATIVE_BENCH"
[ -n "$GENERIC_BENCH" ] && BENCHES="$BENCHES $GENERIC_BENCH"
[ -n "$IK_BENCH" ] && BENCHES="$BENCHES $IK_BENCH"
BEST=""; BEST_TG=0; NUMA_FLAG=""
for B in $BENCHES; do
    TAGB="$(basename "$(dirname "$B")")"
    P="$RES/probe_${TAGB}_$STAMP.log"
    "$B" -m "$GGUF" -t "$THREADS" -p 512 -n 64 -r 1 >"$P" 2>&1 || true
    TG="$(tg_of "$P")"
    log "[$TAGB] system: $(grep -m1 'AVX' "$P" | cut -c1-160)"
    log "[$TAGB] tg64 = ${TG:-0} t/s"
    # второй сокет: пробуем distribute
    P2="$RES/probe_numa_${TAGB}_$STAMP.log"
    "$B" -m "$GGUF" -t "$THREADS" --numa distribute -p 512 -n 64 -r 1 >"$P2" 2>&1 || true
    TG2="$(tg_of "$P2")"
    log "[$TAGB numa:distribute] tg64 = ${TG2:-0} t/s"
    if [ -n "$TG2" ] && awk "BEGIN{exit !(${TG2:-0} > ${TG:-0})}"; then
        TG="$TG2"; NUMA_FLAG="--numa distribute"
    fi
    if [ -n "$TG" ] && awk "BEGIN{exit !($TG > $BEST_TG)}"; then BEST_TG="$TG"; BEST="$B"; fi
done
[ -n "$BEST" ] || { log "ОШИБКА: ни один llama-bench не отработал"; exit 1; }
log "лучшая сборка: $BEST (tg64 = $BEST_TG t/s, numa: ${NUMA_FLAG:-off})"

section "7) Полная матрица ($BEST)"
F1="$RES/full_fa_batch_$STAMP.log"
log "вариант A: fa off/on × b512/b2048, KV f16" | tee -a "$F1"
"$BEST" -m "$GGUF" -t "$THREADS" $NUMA_FLAG -p 512,"$PP_FULL" -n "$NG" -fa off,on -b 512,2048 -r 2 2>&1 | tee "$F1" | tee -a "$LOG"
F2="$RES/full_kvq8_$STAMP.log"
log "вариант B: fa on, KV q8_0, ub512" | tee -a "$F2"
"$BEST" -m "$GGUF" -t "$THREADS" $NUMA_FLAG -p 512,"$PP_FULL" -n "$NG" -fa on -ctk q8_0 -ctv q8_0 -b 2048 -ub 512 -r 2 2>&1 | tee "$F2" | tee -a "$LOG"

section "Готово"
log "Логи:      $RES"
log "Базлайн:   см. раздел 1 (pp_tok_s / tg_tok_s) — сравните с pp$PP_FULL / tg$NG в таблицах."
log "Дальше:    заберу логи для анализа и решения про llama-server."
