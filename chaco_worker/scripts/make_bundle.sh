#!/usr/bin/env bash
# Build a slim helper-worker bundle (no chat UI / full Chaco desktop).
#
# The Worker no longer vendors the main system's agent toolkit: a task is run by
# a CLI the helper host already installed (dsh / codex / claude).  The bundle is
# therefore just the Worker service, its desktop panel source and FloatMD.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${1:-/tmp/chaco-worker-bundle}"
WORKER_SRC="$ROOT/chaco_worker"
FLOATMD_SRC="$WORKER_SRC/apps/floatmd"

echo "[bundle] root=$ROOT"
echo "[bundle] out=$OUT"

rm -rf "$OUT"
mkdir -p "$OUT/chaco_worker"
mkdir -p "$OUT/apps"

# Thin worker app
cp -a "$WORKER_SRC/chaco_worker/." "$OUT/chaco_worker/"
find "$OUT/chaco_worker" -type d -name '__pycache__' -prune -exec rm -rf {} + 2>/dev/null || true
find "$OUT/chaco_worker" -name '*.pyc' -delete 2>/dev/null || true

# Worker-owned Markdown reader.  It remains a separate Python distribution
# but travels in the same bundle and is located by apps/floatmd at runtime.
if [[ -d "$FLOATMD_SRC" ]]; then
  cp -a "$FLOATMD_SRC" "$OUT/apps/floatmd"
  find "$OUT/apps/floatmd" -type d \( -name '__pycache__' -o -name '.pytest_cache' -o -name '*.egg-info' \) -prune -exec rm -rf {} + 2>/dev/null || true
  find "$OUT/apps/floatmd" -name '*.pyc' -delete 2>/dev/null || true
fi

# Entry helpers
cat > "$OUT/run_worker.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$HERE:${PYTHONPATH:-}"
exec python -m chaco_worker "$@"
EOF
chmod +x "$OUT/run_worker.sh"

cat > "$OUT/run_floatmd.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="$HERE/apps/floatmd:${PYTHONPATH:-}"
exec python -m floatmd "$@"
EOF
chmod +x "$OUT/run_floatmd.sh"

# Requirements (helper-oriented; not full Chaco desktop)
cat > "$OUT/requirements.txt" <<'EOF'
quart>=0.19.0
hypercorn>=0.16.0
requests>=2.31.0
python-dotenv>=1.0.0
openai>=1.0.0
aiohttp>=3.9.0
Pillow>=10.0
rapidocr-onnxruntime>=1.4.4
PySide6>=6.6
markdown>=3.5
pymdown-extensions>=10.0
httpx>=0.27
keyring>=25
mss>=9.0
EOF

if [[ -f "$ROOT/chaco_worker/README.md" ]]; then
  cp -a "$ROOT/chaco_worker/README.md" "$OUT/README.md"
fi

echo "[bundle] done: $OUT"
echo "[bundle] on helper host:"
echo "  export CHACO_WORKER_SHARED_TOKEN=xxx"
echo "  cd $OUT && pip install -r requirements.txt && ./run_worker.sh --host 0.0.0.0 --port 7100"
echo "  ./run_floatmd.sh  # Worker-owned Markdown reader"
echo "[bundle] task execution uses the host's own dsh / codex / claude CLI"
