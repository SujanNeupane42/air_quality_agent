# sync/ — install

Two scripts keep the live files fresh. Each run overwrites one file in `DATA/`.

| script | writes |
|---|---|
| `sync_latest.py` | `DATA/latest.parquet` |
| `sync_forecast.py` | `DATA/forecast.parquet` (only when NASA published a new model run) |

1. The OpenAQ key (only `sync_latest.py` needs one):

   ```bash
   cd /home/ubuntu/air_quality_agent
   cp .env.example .env      # then put your key after OPENAQ_API_KEY=
   chmod 600 .env
   ```

2. Run both once by hand:

   ```bash
   mkdir -p sync/logs
   /home/ubuntu/miniconda3/envs/chatbot/bin/python sync/sync_latest.py
   /home/ubuntu/miniconda3/envs/chatbot/bin/python sync/sync_forecast.py
   ```

3. Add the cron lines (`crontab -e`). Both run every hour. `sync_latest.py` must not run while another job uses
   the same OpenAQ key, or OpenAQ answers 429 and the run fails. On this machine the AAQE job `openaq_nrt.py`
   holds the key from minute 30 to about minute 44 and VAYU's own sync runs at minute 5, so minute 10 is free:

   ```
   # air_quality_agent: live data for the agent
   10 * * * * /home/ubuntu/miniconda3/envs/chatbot/bin/python /home/ubuntu/air_quality_agent/sync/sync_latest.py   >> /home/ubuntu/air_quality_agent/sync/logs/sync_latest.log 2>&1
   30 * * * * /home/ubuntu/miniconda3/envs/chatbot/bin/python /home/ubuntu/air_quality_agent/sync/sync_forecast.py >> /home/ubuntu/air_quality_agent/sync/logs/sync_forecast.log 2>&1
   ```

4. Check that it works:

   ```bash
   tail -3 sync/logs/sync_latest.log
   tail -3 sync/logs/sync_forecast.log
   ```
