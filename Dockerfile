FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY calculate_grow_cycle_and_profit_estimates.py ./
COPY manage_farm_timer_sqlite_database.py ./
COPY build_farm_dashboard_and_buttons.py ./
COPY serve_web_sync_api_for_railway.py ./
COPY run_robrun_weed_farm_discord_bot.py ./

ENV DATA_DIR=/data
ENV PORT=8080
ENV PYTHONUNBUFFERED=1

EXPOSE 8080

RUN mkdir -p /data

CMD ["python", "-u", "run_robrun_weed_farm_discord_bot.py"]
