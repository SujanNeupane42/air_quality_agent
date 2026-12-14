import os
from pathlib import Path

import yaml
import sandbox as sb

from . import PROJECT_ROOT

CONFIG_FILE = Path(os.environ.get("VAYU_CONFIG", PROJECT_ROOT / "config" / "config.yaml"))
_cfg = yaml.safe_load(CONFIG_FILE.read_text())

CONV_DIR = PROJECT_ROOT / _cfg["conversation_dir"]    
DATA_DIR = PROJECT_ROOT / _cfg["data_dir"]         
DB_FILE  = CONV_DIR / _cfg["db_file"]
sb.CONV_DIR, sb.DATA_DIR = CONV_DIR, DATA_DIR        

KEEP_TURNS          = _cfg["keep_turns"]
CONV_COST_LIMIT     = _cfg["conv_cost_limit"]
MAX_IMAGES_PER_CALL = _cfg["max_images_per_call"]
SKILLS              = _cfg["skills"]                   
GEOCODER            = _cfg["geocoder"]             

PROVIDER         = _cfg["model"]["provider"]          
REGION           = _cfg["model"]["region"]
BASE_URL         = _cfg["model"]["base_url"].format(region=REGION)
API_KEY          = os.path.expandvars(str(_cfg["model"]["api_key"]))   # ${OPENAI_API_KEY} -> the environment variable
MODEL_ID         = _cfg["model"]["model_id"]
REASONING_EFFORT = _cfg["model"]["reasoning_effort"]
MAX_TOKENS       = _cfg["model"]["max_tokens"]
PROMPT_CACHE_KEY = _cfg["model"]["prompt_cache_key"]
UPDATE_PRICES    = _cfg["model"].get("update_prices", True)  
PRICES           = _cfg["model"].get("prices") or {}  

LIMITS       = _cfg["limits"]           
TOOL_TIMEOUT = _cfg["tool_timeout"]
RETRIES      = _cfg["retries"]

SANDBOX                = _cfg["sandbox"] 
MAX_RUNNING_CONTAINERS = _cfg["max_running_containers"]

VERBOSE = _cfg["terminal"]["verbose"]    
