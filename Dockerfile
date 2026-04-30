FROM python:3.11-slim

WORKDIR /app

COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY shared/ shared/
COPY server/ server/

EXPOSE 8766

CMD ["python", "-u", "server/relay_server.py"]
