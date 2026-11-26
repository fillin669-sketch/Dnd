FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Сохранения игроков хранятся здесь — подключите volume, чтобы они переживали пересборку.
VOLUME /app/saves
CMD ["python", "bot.py"]
