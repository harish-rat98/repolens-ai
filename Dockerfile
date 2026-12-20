FROM python:3.11-slim

# Keep Python output visible and avoid unnecessary bytecode files.
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/src

WORKDIR /app

# Install Python dependencies.
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Copy application code.
COPY src/ ./src/
COPY app.py .

# Create directory for usage logs.
RUN mkdir -p /app/data

EXPOSE 8000 8501

# Default service: FastAPI backend.
CMD ["uvicorn", "repolens.api:app", "--host", "0.0.0.0", "--port", "8000"]
