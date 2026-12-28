FROM python:3.12-slim
RUN pip install --no-cache-dir 'mcp==1.30.0'
WORKDIR /srv
COPY server.py .
USER 65534:65534
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "/srv/server.py"]
