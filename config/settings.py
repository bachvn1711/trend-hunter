import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

APP_MODE = os.getenv("APP_MODE", "LIVE").upper()
if APP_MODE not in {"LIVE", "TEST"}:
    APP_MODE = "LIVE"

if APP_MODE == "TEST":
    import logging
    # Ensure logging configuration exists
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("trend_hunter.settings")
    logger.warning(json_log := "{'event': 'mode_warning', 'message': 'TEST MODE IS ENABLED', 'app_mode': 'TEST'}")
    print("!!! WARNING: TEST MODE IS ENABLED. MOCKS ARE ALLOWED. WRITING TO TEST DIRECTORIES. !!!")
    DOWNLOAD_DIR = BASE_DIR / "downloads_test" / "video"
    DB_PATH = BASE_DIR / "downloads_test" / "trend_hunter_test.db"
    USE_MOCK_FALLBACK = True
else:
    DOWNLOAD_DIR = BASE_DIR / "downloads" / "video"
    DB_PATH = BASE_DIR / "downloads" / "trend_hunter.db"
    USE_MOCK_FALLBACK = False

OUTPUT_DIR = BASE_DIR / "outputs"

# Ensure directories exist
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Local LLM and Vision Configuration (Ollama)
OLLAMA_API_URL = os.getenv("OLLAMA_API_URL", "http://localhost:11434")
OLLAMA_TEXT_MODEL = os.getenv("OLLAMA_TEXT_MODEL", "qwen3:4b")  # default to qwen3:4b installed on system
OLLAMA_VISION_MODEL = os.getenv("OLLAMA_VISION_MODEL", "qwen2-vl")

# Hermes API client configurations (supporting local/remote endpoints)
HERMES_ENDPOINT = os.getenv("HERMES_ENDPOINT", "http://localhost:11434")
HERMES_MODEL = os.getenv("HERMES_MODEL", "deepseek-r1:1.5b")
HERMES_TIMEOUT = float(os.getenv("HERMES_TIMEOUT", "60.0"))
HERMES_RETRY_LIMIT = int(os.getenv("HERMES_RETRY_LIMIT", "3"))

# Technology workflow configurations
TECH_SUBCATEGORIES = ["Funny Technology", "Smart Technology", "Other"]
DEFAULT_TECH_DOWNLOADS = 5
MIN_TECH_CANDIDATES = int(os.getenv("MIN_TECH_CANDIDATES", "20"))  # minimum pool size before LLM selection
TECH_DISCOVERY_QUERIES = [
    "Funny Technology",
    "Smart Technology",
    "trending tech gadget",
    "tech fails funny",
    "smart home gadgets",
    "AI technology 2026",
]

# Audio Transcription (Whisper)
# Options: "tiny", "base", "small", "medium", "large", or "mock" (for faster testing)
WHISPER_MODEL_NAME = os.getenv("WHISPER_MODEL_NAME", "base")

# Operational Workflow Config
SEARCH_QUERIES = [
    "Trending",
    "Viral AI",
    "Viral Marketing",
    "Ecommerce Trends",
    "Fast Growing Creators"
]
MAX_RESULTS_PER_QUERY = 20

# Scoring Gate Configuration
VIRAL_SCORE_THRESHOLD = 80.0

# Deterministic Viral Score Weights
SCORING_WEIGHTS = {
    "engagement": 0.30,
    "velocity": 0.20,
    "views": 0.15,
    "comments": 0.15,
    "topic": 0.10,
    "novelty": 0.10
}

# USE_MOCK_FALLBACK is set dynamically based on APP_MODE above.
# USE_MOCK_FALLBACK = os.getenv("USE_MOCK_FALLBACK", "True").lower() == "true"

# Default target number of successfully downloaded videos
DEFAULT_TARGET_DOWNLOADS = 5

# Download Manager configuration
# Default Excel file used by the "Download from Excel" menu option.
DEFAULT_EXCEL_PATH = os.getenv("DEFAULT_EXCEL_PATH", str(BASE_DIR / "config" / "list_of_video" / "video.xlsx"))
# Hard maximum number of videos per channel request.
CHANNEL_MAX_VIDEOS = int(os.getenv("CHANNEL_MAX_VIDEOS", "20"))
# Number of download attempts per URL (initial try + retries).
DOWNLOAD_RETRY_ATTEMPTS = int(os.getenv("DOWNLOAD_RETRY_ATTEMPTS", "2"))

# Cookie files for bypassing platform download blockages
TIKTOK_COOKIES_FILE = os.getenv("TIKTOK_COOKIES_FILE", str(BASE_DIR / "config" / "cookies.txt"))
DOUYIN_COOKIES_FILE = os.getenv("DOUYIN_COOKIES_FILE", str(BASE_DIR / "config" / "douyin_cookies.txt"))
FACEBOOK_COOKIES_JSON = os.getenv("FACEBOOK_COOKIES_JSON", str(BASE_DIR / "config" / "www.facebook.com.cookies.json"))



