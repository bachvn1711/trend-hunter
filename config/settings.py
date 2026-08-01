import os
from pathlib import Path

# Base Paths
BASE_DIR = Path(__file__).resolve().parent.parent
DOWNLOAD_DIR = BASE_DIR / "downloads"
OUTPUT_DIR = BASE_DIR / "outputs"
DB_PATH = DOWNLOAD_DIR / "trend_hunter.db"

# Ensure directories exist
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Local LLM and Vision Configuration (Ollama)
OLLAMA_API_URL = os.getenv("OLLAMA_API_URL", "http://localhost:11434")
OLLAMA_TEXT_MODEL = os.getenv("OLLAMA_TEXT_MODEL", "qwen3:4b")  # default to qwen3:4b installed on system
OLLAMA_VISION_MODEL = os.getenv("OLLAMA_VISION_MODEL", "qwen2-vl")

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

# Testing & Mock Configuration
# Set to True to allow the discovery search tools to fall back to simulated test data 
# when they are blocked by platform captchas, preventing complete run failure.
USE_MOCK_FALLBACK = os.getenv("USE_MOCK_FALLBACK", "True").lower() == "true"

# Default target number of successfully downloaded videos
DEFAULT_TARGET_DOWNLOADS = 5

# Cookie files for bypassing platform download blockages
TIKTOK_COOKIES_FILE = os.getenv("TIKTOK_COOKIES_FILE", str(BASE_DIR / "config" / "cookies.txt"))
DOUYIN_COOKIES_FILE = os.getenv("DOUYIN_COOKIES_FILE", str(BASE_DIR / "config" / "douyin_cookies.txt"))
FACEBOOK_COOKIES_JSON = os.getenv("FACEBOOK_COOKIES_JSON", str(BASE_DIR / "config" / "www.facebook.com.cookies.json"))



