# Dockerfile - builds the container image that Kubernetes runs.

# Small official Python image.
FROM python:3.12-slim

# Don't write .pyc files; send logs straight to the console (kubectl logs).
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first so this layer is cached between code changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the application code.
COPY app ./app
COPY wsgi.py .

# Run as a non-root user (security best practice).
RUN useradd --create-home appuser
USER appuser

EXPOSE 8080

# gunicorn = production web server. 2 worker processes x 4 threads per pod;
# Kubernetes adds more pods when load increases.
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "2", "--threads", "4", "--timeout", "30", "--access-logfile", "-", "wsgi:app"]
