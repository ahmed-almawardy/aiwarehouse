FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential git libgomp1 libglib2.0-0 libstdc++6 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

ENV HF_HOME=/models/huggingface \
    TORCH_HOME=/models/torch \
    PYTHONPATH=/app

COPY requirements.txt .
RUN pip install --upgrade pip \
    && pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision \
    && pip install -r requirements.txt \
    && pip install --no-deps git+https://github.com/cvg/LightGlue.git

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini
COPY scripts ./scripts
COPY setup_speedups.py ./setup_speedups.py

# Compile the hot-path kernels (app/speedups) with Cython and fail the build if any is missing.
# Generated C files and build folders are removed; the .py sources stay as the fallback.
RUN pip install "Cython>=3.0,<4" setuptools \
    && python setup_speedups.py build_ext --inplace \
    && python -c "from app.speedups import compiled_status as s; r = s(); assert all(r.values()), r; print('speedups', r)" \
    && rm -rf build app/speedups/*.c

RUN mkdir -p /app/data/media /app/data/private_uploads /app/data/barcodes /app/data/model_cache /app/data/features/disk /models/huggingface /models/torch

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
