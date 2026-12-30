FROM python:3.12-slim

# TestU01 is packaged in Debian's non-free component.
RUN sed -i 's/^Components: main$/Components: main non-free/' /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get install -y \
    build-essential \
    dieharder \
    libtestu01-0-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements and install dependencies
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# Copy python files from root and backend
COPY *.py ./
COPY seed.hex ./
COPY backend/ ./backend/
RUN sh backend/testu01/build.sh

# Expose port 7860 (Hugging Face Spaces default port)
EXPOSE 7860

# Set working directory to backend to match local runtime context
WORKDIR /app/backend

# Run FastAPI app
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "7860"]
