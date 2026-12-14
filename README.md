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

1. Data: the MERRA-2 archive goes in `DATA/MERRA2_ARCHIVE/<year>/data.parquet`. The two live files,
   `DATA/latest.parquet` and `DATA/forecast.parquet`, come from the sync scripts (`sync/README.md`).
2. Model: set it in `config/config.yaml`.
3. Bedrock API key: set it in your shell before running the agent, or in your environment variables:

   ```bash
   export AWS_BEARER_TOKEN_BEDROCK=BEDROCK_API_KEY
   ```

## Run

```bash
python -m src.terminal        # /new <name> starts a conversation, /help lists the commands
```

