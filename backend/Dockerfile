FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.8 /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HOME=/opt/prepgenius/models \
    PATH="/opt/prepgenius/.venv/bin:$PATH" UV_NO_CACHE=1
WORKDIR /opt/prepgenius
COPY pyproject.toml uv.lock ./
RUN uv venv && uv export --frozen --no-dev --no-emit-project --no-hashes --no-annotate > /tmp/locked.txt \
    && grep -Ev '^(cuda-|nvidia-|triton==)' /tmp/locked.txt > /tmp/cpu.txt \
    && uv pip install --torch-backend cpu -r /tmp/cpu.txt \
    && python -c "import torch; assert torch.version.cuda is None; from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2', device='cpu')"
ENV HF_HUB_OFFLINE=1
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY knowledge_base ./knowledge_base
RUN useradd --create-home --uid 10001 prepgenius && chown -R prepgenius:prepgenius /opt/prepgenius/models
USER prepgenius
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=45s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://localhost:'+os.getenv('PORT','8000')+'/health',timeout=3)"
CMD ["sh","-c","exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
