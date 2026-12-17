# air_quality_agent

An air quality agent that writes code. The model gets three PM2.5 datasets in a sandbox, a geocoder and a set of
written skills, and writes the code for every answer itself.

## Install

Create a virtual environment with Miniconda or Anaconda:

```bash
conda create -n chatbot python=3.13 --yes
conda activate chatbot
pip install -r requirements.txt
```

Docker must be running: the sandbox image builds itself on the first start.

## Set up

1. Data:
   - The MERRA2-CNN daily archive, 2000 to 2025 (about 3 GB), is on [Google Drive](https://drive.google.com/drive/folders/1_fQizH9n5g1DObkZVLgAg3iVNDs6WxML?usp=sharing). Place each year
     as `DATA/MERRA2_ARCHIVE/<year>/data.parquet`.
   - The two live files, `DATA/latest.parquet` and `DATA/forecast.parquet`, are written by the sync scripts.
     `sync/README.md` gives the cron lines.
   - The nine forecast files of the second example (about 400 MB) are on [Google Drive](https://drive.google.com/drive/folders/1iT9-9EreSGxRFYdaIWO0FlUxdTVsGbM2?usp=sharing). They go in
     `benchmarks/case_studies/question_2/forecast_archive/` and are needed only to rebuild
     `forecast_grid_july_2026.parquet`, which is in the repository.
2. Model: set it in `config/config.yaml`.
3. Bedrock API key: set it in your shell before running the agent, or in your environment variables:

   ```bash
   export AWS_BEARER_TOKEN_BEDROCK=BEDROCK_API_KEY
   ```

## Run

```bash
python -m src.terminal        # /new <name> starts a conversation, /help lists the commands
```

## Benchmark

`benchmarks/` holds 30 questions with their reference notebooks (`TEST_DATA`), the outputs and message traces of
the 270 runs (`TEST_OUTPUT`; `turns.sqlite` is stored with Git LFS) and the notebooks behind the tables of the paper.
Each model attempted every question three times.

| Model | Runs passed (of 90) | Questions passed in all three runs (of 30) | Mean cost per run (US$) |
|---|---|---|---|
| GPT-6.1 Sol | 90 | 30 | 0.159 |
| GPT-6 Luna | 88 | 28 | 0.0098 |
| Gemma 4 31B | 63 | 14 | 0.023 |

Totals over the 90 runs of each model:

| Model | Steps | Tool calls | Input tokens | Output tokens | Cost (US$) | Wall time (h) |
|---|---|---|---|---|---|---|
| GPT-6.1 Sol | 1,063 | 993 | 19.6 M | 0.58 M | 14.33 | 3.7 |
| GPT-6 Luna | 688 | 598 | 12.9 M | 0.83 M | 0.88 | 3.2 |
| Gemma 4 31B | 652 | 545 | 12.2 M | 1.01 M | 2.11 | 3.8 |

Median / 90th percentile / maximum per run:

| Model | Steps | Cost (US$) | Wall time (s) |
|---|---|---|---|
| GPT-6.1 Sol | 11 / 16 / 20 | 0.153 / 0.209 / 0.229 | 136 / 205 / 291 |
| GPT-6 Luna | 7 / 12 / 15 | 0.0088 / 0.0138 / 0.0207 | 110 / 207 / 290 |
| Gemma 4 31B | 7 / 10 / 30 | 0.0218 / 0.0344 / 0.152 | 126 / 244 / 793 |

The folder also holds the refusal check (`refusal_check`) and the three-turn conversation (`conversation_continuity`).

## Example applications

Both are in `benchmarks/case_studies` and were run with GPT-6 Luna. Every number matched an independent reference.
The figures are the agent's own, unedited.

### 1. Wildfire seasons in the western United States, 2016 to 2025

The area-weighted number of July to October days above 35 µg/m³ was highest in 2021 (8.5 days) and 2020 (7.2 days).

![Days above 35 µg/m³ per wildfire season, 2016 to 2025](benchmarks/case_studies/runs/question_1_gpt-6-luna_run_003/chart.png)

![Days above 35 µg/m³ in each grid cell, 2020 and 2021](benchmarks/case_studies/runs/question_1_gpt-6-luna_run_003/maps.png)

### 2. Canadian wildfire smoke over the eastern United States, July 2026

From a gridded forecast added with one new skill: the daily mean peaked at 82 to 90 µg/m³ on 16 July in Milwaukee,
Chicago, Toronto and New York.

![Satellite images and daily mean surface PM2.5, 14 to 17 July 2026](benchmarks/case_studies/runs/question_2_gpt-6-luna_run_001/maps.png)

![Daily mean PM2.5 in six cities, 13 to 20 July 2026](benchmarks/case_studies/runs/question_2_gpt-6-luna_run_001/chart.png)

## License

The code is released under the MIT License (`LICENSE`). The datasets remain under the terms of their sources.
