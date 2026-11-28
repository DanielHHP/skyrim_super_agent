FROM public.ecr.aws/docker/library/python:3.12.11-slim

ARG PYPI_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/

RUN pip install --no-cache-dir --index-url "${PYPI_INDEX_URL}" uv==0.13.10

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_DEFAULT_INDEX="${PYPI_INDEX_URL}" \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project \
    --default-index "${PYPI_INDEX_URL}"

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY templates ./templates

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
