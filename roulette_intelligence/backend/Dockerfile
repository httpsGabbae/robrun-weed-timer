FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 libgl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y opencv-python \
    && pip install --no-cache-dir --force-reinstall --no-deps "opencv-python-headless>=4.10.0" \
    && python -c "import cv2, rapidocr_onnxruntime, fastapi, sqlalchemy, alembic; print('Docker imports OK:', cv2.__version__)"

COPY . .

ENV DATA_DIR=/data
ENV PORT=8080
ENV OMP_NUM_THREADS=1
ENV OPENBLAS_NUM_THREADS=1
ENV PYTHONUNBUFFERED=1

RUN mkdir -p /data

EXPOSE 8080

CMD ["sh", "-c", "python -m alembic upgrade head && python -m uvicorn run_roulette_intelligence_api_server:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
