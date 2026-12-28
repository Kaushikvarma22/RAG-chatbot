# A recipe for building a box that contains the app and everything it needs.
FROM python:3.13-slim

# System libraries needed by the OCR and embedding packages.
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Run as a normal user, not as the administrator.
RUN useradd --create-home app
WORKDIR /home/app/project

# Install packages first, so this step is reused when only the code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN chown app:app .

USER app
# Download the embedding model now, so the first visitor does not wait for it.
RUN python -c "from pathlib import Path; from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir=str(Path.home()/'.cache'/'fastembed'))"
COPY --chown=app:app app ./app
COPY --chown=app:app samples ./samples

ENV PYTHONUNBUFFERED=1
# Render says which port to use in $PORT.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
