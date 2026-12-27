# ==========================================================
# BRVA Agent Dockerfile / Containerfile
# Compliant with Course Project Containerization Standards
# Supports both Podman Engine and Docker Engine
# ==========================================================

FROM docker.io/library/python:3.11-slim

WORKDIR /app

# Install system utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code, scripts, experiments, evidence, data, tests and container metadata
COPY src/ ./src/
COPY scripts/ ./scripts/
COPY experiments/ ./experiments/
COPY evidence/ ./evidence/
COPY data/ ./data/
COPY tests/ ./tests/
COPY Containerfile Dockerfile .containerignore .dockerignore podman-compose.yml README.md .env.example ./

# Security: Non-root user
RUN useradd -m -u 1000 aero && chown -R aero:aero /app
USER aero

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app

# Expose Streamlit default port
EXPOSE 8501

# 預設啟動 Streamlit 視覺化網頁儀表板 (CLI: python -m src.ui.cli)
# 若要連通宿主機 Ollama，請於 podman run 加上:
#   --add-host=host.containers.internal:host-gateway -e OLLAMA_BASE_URL=http://host.containers.internal:11434
# 若要連通區網 Ollama (如本專案 http://192.168.0.216:11434)，請於 .env 或 -e 設定 OLLAMA_BASE_URL
CMD ["python", "-m", "streamlit", "run", "src/ui/web.py", "--server.port=8501", "--server.address=0.0.0.0"]
