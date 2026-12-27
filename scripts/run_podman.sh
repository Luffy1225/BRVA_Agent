#!/bin/bash
# ==========================================================
# BRVA Agent - Podman-Only One-Click Deployment Helper (Linux / macOS)
# Handles: clean machine check -> Podman VM init/start (macOS) -> .env init
#          -> Containerfile build -> run / test / Ollama probe
# ==========================================================

set -euo pipefail

IMAGE_NAME="aeroagent:v1"
CONTAINER_NAME="aeroagent-app"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

echo "=========================================================="
echo "BRVA Agent - Podman One-Click Deployment Helper"
echo "=========================================================="

# 1. Verify Podman CLI is installed
if ! command -v podman &> /dev/null; then
    echo "[ERROR] Podman CLI was not found on PATH."
    echo "Install Podman: https://podman.io/docs/installation"
    exit 1
fi

# 2. Ensure Podman engine is ready (auto init/start VM on macOS / rootless VM setups)
if ! podman info &> /dev/null; then
    echo "[INFO] Podman engine is not ready. Checking Podman VM..."
    if [ "$(uname -s)" = "Darwin" ]; then
        if [ -z "$(podman machine list --format '{{.Name}}' 2>/dev/null || true)" ]; then
            echo "[INFO] No Podman VM found. Running 'podman machine init'..."
            podman machine init
        fi
        echo "[INFO] Starting Podman VM ('podman machine start')..."
        podman machine start
    else
        echo "[ERROR] Podman engine is unreachable. Please verify rootless podman setup."
        exit 1
    fi
fi

# 3. Ensure .env exists (auto-copy from .env.example on clean clone)
if [ ! -f ".env" ] && [ -f ".env.example" ]; then
    cp .env.example .env
    echo "[INFO] Created .env from .env.example (zero-key offline mode works out of the box)."
fi

ENV_ARGS=()
if [ -f ".env" ]; then
    ENV_ARGS=(--env-file .env)
fi
COMMON_RUN_ARGS=(
    --add-host=host.containers.internal:host-gateway
    -e NO_PROXY=localhost,127.0.0.1,192.168.0.216,host.containers.internal
)

ensure_image() {
    if ! podman image exists "$IMAGE_NAME" 2>/dev/null; then
        echo "[INFO] Image '$IMAGE_NAME' not found. Building from Containerfile..."
        podman build -t "$IMAGE_NAME" -f Containerfile .
    fi
}

MODE="${1:---web}"

case "$MODE" in
    --build)
        echo "[BUILD] Building image $IMAGE_NAME from Containerfile..."
        podman build -t "$IMAGE_NAME" -f Containerfile .
        echo "[OK] Build completed."
        ;;
    --cli)
        ensure_image
        echo "[RUN] Launching BRVA Agent CLI inside Podman..."
        podman run -it --rm "${COMMON_RUN_ARGS[@]}" "${ENV_ARGS[@]}" "$IMAGE_NAME" python -m src.ui.cli
        ;;
    --ollama-check)
        ensure_image
        TARGET_URL="${2:-http://192.168.0.216:11434}"
        echo "[CHECK] Probing Ollama server ($TARGET_URL) from inside Podman container..."
        podman run --rm "${COMMON_RUN_ARGS[@]}" "${ENV_ARGS[@]}" "$IMAGE_NAME" python scripts/verify_ollama_evidence.py --base-url "$TARGET_URL"
        ;;
    --test)
        ensure_image
        echo "[TEST 1/3] Offline Unit Test Suite (177 tests; live tests require RUN_LIVE_TESTS=1)..."
        podman run --rm "$IMAGE_NAME" python -m unittest discover tests -p "test_*.py"
        echo "[TEST 2/3] End-to-End Demo Scenarios (14 scenarios, mocked backend)..."
        podman run --rm "$IMAGE_NAME" python scripts/demo_test_suite.py --mock-backend
        echo "[TEST 3/3] Reproducible Before/After Experiment (N=20)..."
        podman run --rm "$IMAGE_NAME" python experiments/run_experiment.py
        echo "[OK] All container verification suites passed."
        ;;
    --stop)
        podman rm -f "$CONTAINER_NAME" 2>/dev/null || true
        echo "[OK] Stopped and removed container '$CONTAINER_NAME'."
        ;;
    --web|*)
        ensure_image
        podman rm -f "$CONTAINER_NAME" 2>/dev/null || true
        echo "[RUN] Starting Streamlit Web UI on http://localhost:8501 ..."
        podman run -d --name "$CONTAINER_NAME" -p 8501:8501 "${COMMON_RUN_ARGS[@]}" "${ENV_ARGS[@]}" "$IMAGE_NAME" > /dev/null
        READY=0
        for _ in $(seq 1 20); do
            sleep 1
            if curl -fsS http://localhost:8501/_stcore/health > /dev/null 2>&1; then
                READY=1
                break
            fi
        done
        if [ "$READY" -eq 1 ]; then
            echo "[OK] BRVA Agent is running at http://localhost:8501"
        else
            echo "[INFO] Container started. Check logs with: podman logs -f $CONTAINER_NAME"
        fi
        echo "Stop command: ./scripts/run_podman.sh --stop"
        ;;
esac
