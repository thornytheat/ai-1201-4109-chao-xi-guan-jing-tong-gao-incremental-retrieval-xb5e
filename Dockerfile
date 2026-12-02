FROM python:3.11-slim
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY src/ src/
COPY tests/ tests/
COPY sample_data/ sample_data/
COPY pyproject.toml .
RUN mkdir -p /app/var && chown -R 65532:65532 /app/var
USER 65532:65532
EXPOSE 8080
CMD ["python3", "-m", "tide_visits", "serve", "--host", "0.0.0.0", "--seed", "sample_data/field_catalog.json"]
