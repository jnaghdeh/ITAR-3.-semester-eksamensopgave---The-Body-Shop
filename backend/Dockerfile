FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Create non-root runtime user (Constitution Principle VII)
RUN addgroup --system bodyshift \
    && adduser --system --ingroup bodyshift --home /home/bodyshift bodyshift

# Install runtime and dev/test dependencies first for optimal Docker layer caching
COPY pyproject.toml ./
RUN mkdir -p src/bodyshift \
    && touch src/bodyshift/__init__.py \
    && pip install --upgrade pip setuptools wheel \
    && pip install --no-build-isolation -e ".[dev]" \
    && rm -rf src

# Copy application source code and test suite
COPY --chown=bodyshift:bodyshift src ./src
COPY --chown=bodyshift:bodyshift tests ./tests
RUN pip install --no-deps --no-build-isolation -e . \
    && chown -R bodyshift:bodyshift /app

USER bodyshift

EXPOSE 8000

CMD ["uvicorn", "bodyshift.main:app", "--host", "0.0.0.0", "--port", "8000"]
