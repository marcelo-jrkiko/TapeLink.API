FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends mtx psmisc lsscsi sg3-utils \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY tapelib .

ENV USERS_FILE=/data/users.json \
    LIBRARIES_FILE=/data/libraries.json
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
