FROM python:3.12-slim AS builder

RUN apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        build-essential \
        libpq-dev \
        libcairo2-dev \
        libpango1.0-dev \
        pkg-config \
        python3-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY requirements.lock.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip wheel --retries 10 --timeout 90 --wheel-dir /wheels -r requirements.lock.txt


FROM python:3.12-slim AS runtime

LABEL description="EduFlow-Agent API Service"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AUTO_DOWNLOAD_NLTK=false \
    NLTK_DATA=/usr/local/share/nltk_data

RUN apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends \
        ffmpeg \
        fontconfig \
        fonts-noto-cjk \
        libcairo2 \
        libpango-1.0-0 \
        libpangocairo-1.0-0 \
        libpq5 \
        poppler-utils \
        tesseract-ocr \
        tesseract-ocr-chi-sim \
        tesseract-ocr-eng \
    && fc-cache -f \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/* \
    && rm -rf /wheels
RUN python -m nltk.downloader -d /usr/local/share/nltk_data punkt_tab averaged_perceptron_tagger_eng \
    && python -c "import nltk; nltk.data.find('tokenizers/punkt_tab'); nltk.data.find('taggers/averaged_perceptron_tagger_eng')"
RUN python -c "from unstructured.partition.pdf import partition_pdf; from unstructured.partition.pptx import partition_pptx; from unstructured.partition.docx import partition_docx; from pypdf import PdfReader" \
    && command -v pdfinfo \
    && tesseract --list-langs | grep chi_sim \
    && tesseract --list-langs | grep eng

# Unstructured uses spaCy during parsing; the runtime sandbox has no network.
RUN pip install --no-cache-dir https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl \
    && python -c "import spacy; spacy.load('en_core_web_sm')"

WORKDIR /app

RUN groupadd --gid 10001 eduflow \
    && useradd --uid 10001 --gid eduflow --no-create-home --shell /usr/sbin/nologin eduflow \
    && mkdir -p /app/data/uploads /app/data/exports /app/data/artifacts /app/data/material-sandbox \
    && chown -R eduflow:eduflow /app

# 应用代码
COPY --chown=eduflow:eduflow . .

ENV NUMBA_CACHE_DIR=/tmp/numba-cache \
    MPLCONFIGDIR=/tmp/matplotlib \
    XDG_CACHE_HOME=/tmp/cache

USER eduflow

EXPOSE 8000

# Schema migration is a separate release job; API replicas never race migrations.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
