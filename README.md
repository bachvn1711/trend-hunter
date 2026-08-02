# TrendHunter: Autonomous Short-Form Video Trend Researcher

TrendHunter is an autonomous AI agent designed to discover, download, score, and analyze viral short-form video content across **TikTok**, **Douyin**, and **Facebook Reels**.

The system utilizes a hybrid model combining deterministic mathematical metrics (views, velocity, engagement rate, comments ratio) with qualitative assessments (topic relevance, novelty) powered by a local Ollama LLM and Vision model.

---

## 📂 Project Structure

```text
trend_hunter/
├── config/
│   ├── settings.py           # API keys, download directories, scoring weights & defaults
│   └── prompts.py            # System prompts for Ollama & Vision analysis
├── database/
│   ├── models.py             # Standardized Pydantic schemas
│   └── db_manager.py         # SQLite persistence operations
├── tools/
│   ├── search_tiktok.py      # TikTok search scraper with retry & mock fallback
│   ├── search_douyin.py      # Douyin search scraper with retry & mock fallback
│   ├── search_facebook.py    # Facebook Reels search scraper with retry & mock fallback
│   ├── downloader.py         # yt-dlp wrapper to download raw MP4s
│   ├── transcriber.py        # Whisper STT model loader and transcription engine
│   ├── local_llm.py          # Metadata analyzer querying local Ollama
│   └── vision_local.py       # Keyframe extractor & Ollama Vision analyzer
├── agent/
│   ├── scoring.py            # Mathematical Viral Score calculator
│   └── workflow.py           # Core orchestrator loop (dynamic category & target-driven loop)
├── downloads/                # Raw MP4 file storage and SQLite database
├── outputs/                  # Execution log files and JSON summary dumps
├── main.py                   # CLI entrypoint (supports interactive and non-interactive runs)
└── requirements.txt          # Python dependencies
```

---

## ⚙️ Prerequisites

1. **Python 3.10+** (Recommend using `uv` for package management).
2. **FFmpeg** installed on your system path (required by `yt-dlp` and `whisper`).
3. **Ollama** running locally on [http://localhost:11434](http://localhost:11434) with the following model installed:
   ```bash
   ollama pull qwen3:4b
   ```
   *(Optional)* For full vision frame analysis, pull a vision-capable model:
   ```bash
   ollama pull qwen2-vl
   ```

---

## 🛠️ Installation & Setup

1. **Create a virtual environment**:
   ```bash
   # Using uv (Recommended)
   uv venv
   
   # Or using standard python
   python -m venv .venv
   ```

2. **Activate the environment**:
   - **Windows (PowerShell)**: `.venv\Scripts\Activate.ps1`
   - **Windows (CMD)**: `.venv\Scripts\activate.bat`
   - **Mac/Linux**: `source .venv/bin/activate`

3. **Install dependencies**:
   ```bash
   uv pip install -r requirements.txt
   # Or using standard pip
   pip install -r requirements.txt
   ```

4. **Install Playwright browsers**:
   ```bash
   playwright install chromium
   ```

---

## 🚀 Usage

TrendHunter can be run in two modes: **Interactive Local AI Agent Mode** or **Direct Command Line Mode**.

### 1. Interactive Local AI Agent Mode
Run the script without flags. The AI agent will prompt you for the category/niche you want to research and the number of videos you want to download (target limits are between 5 and 8 videos):

```bash
python main.py
```
**Console Prompts**:
```text
=================================================================
                TRENDHUNTER: LOCAL AI AGENT ENGINE               
=================================================================
[?] Enter the video trend category you want to find: AI
[?] How many videos do you want to download? (5-8, default 5): 5
```

### 2. Direct Command Line Mode
Pass the search category and target download count directly as CLI parameters:

```bash
# Research AI trends, target downloading 6 videos
python main.py --category AI --limit 6

# Search cooking trends, target downloading 5 videos using mock fallback for offline testing
python main.py --category Cooking --limit 5 --mock-fallback true
```

---

## 🔄 Dynamic Target-Driven Loop

1. **Category Search Query Generation**: When you request a category (e.g. `Cooking`), the agent queries the local Ollama instance (`qwen3:4b`) to generate 3 optimized search queries. If offline, it automatically falls back to standard templates (e.g., `["Viral Cooking", "Cooking Trends", "Cooking Hack"]`).
2. **Deduplication**: Filters duplicate videos by URL, creator + title, or captions with `>85%` similarity.
3. **Scoring**: Calculates a Viral Score from `0` to `100` based on Views, Engagement, Comments, and LLM-analyzed Relevance/Novelty.
4. **Target-Driven Loop Execution**:
   - Candidates are sorted by `viral_score` in descending order.
   - The agent processes each candidate (starting from the highest score): downloads the video, runs Whisper STT transcription, and extracts frames for local Vision LLM analysis.
   - If a download fails, the agent marks the record as `download_failed`, updates the database, and **automatically proceeds to try the next candidate**.
   - The cycle terminates once the target count (e.g., 5 to 8 successful downloads) is reached.
   - Remaining candidates are stored as `metadata_only` in SQLite database to save resources.
5. **Output**: Automatically dumps execution summary reports to `/outputs/summary_YYYYMMDD.json` and logs errors to `/outputs/errors.log`.

---

## 🤖 AI-Powered Technology Analysis & Downloading (Hermes & DeepSeek R1)

TrendHunter includes an advanced AI-powered workflow designed specifically for the **Technology** category. It leverages the **DeepSeek R1 1.5B** reasoning model via the **Hermes** API integration to evaluate, sub-classify (`Funny Technology` / `Smart Technology`), and conditionally download viral videos.

### ⚙️ Hermes & DeepSeek Configuration
Configure these settings in `config/settings.py` or via environment variables:
*   `HERMES_ENDPOINT`: Base URL of the model endpoint (default: `http://localhost:11434` for Ollama). Supports standard Ollama and OpenAI-compatible `/v1/chat/completions` paths.
*   `HERMES_MODEL`: Model name (default: `deepseek-r1:1.5b`).
*   `HERMES_TIMEOUT`: Maximum execution time in seconds for analysis queries (default: `60.0`).
*   `HERMES_RETRY_LIMIT`: Retry limit for model queries (default: `3`).

### 🚀 How to Run
Trigger the AI-powered Technology run directly from the CLI:
```bash
python main.py --category Technology --limit 5
```
Or interactively, run the script and type `Technology` (or `Tech`) when prompted.

### 📦 Output
For every successful candidate where the model recommends `"download"`:
1. The `.mp4` video is downloaded and saved to `downloads/video/`.
2. A corresponding structured JSON metadata file is created under `downloads/video/<video_id>.json` storing:
   - `summary`
   - `detected_subcategory`
   - `trend_score`
   - `trending_reasons`
   - `topics_and_keywords`
   - `recommended_action`
3. SQLite database schema dynamically adds and updates new analysis columns.

### 🧪 Running Tests
We use `pytest` for unit and integration testing:
```bash
# Execute test suite
.venv\Scripts\python.exe -m pytest -v
```

---

## 📊 Real Trending Data & Excel Import Pipeline

### 1. LIVE vs TEST Modes
- **LIVE Mode** (Default): Uses real provider / scraper responses. Fallbacks to mock data are strictly forbidden. All output summaries include `"mode": "LIVE"`.
- **TEST Mode**: Set `APP_MODE=TEST` to enable. Allows mock fallbacks and alters download/database paths to `downloads_test/` and `downloads_test/trend_hunter_test.db`. Emits warning logs on startup.

### 2. Workflow B: Excel URL Import
Import and sequentially download a list of video URLs directly from column A of an Excel sheet:
```bash
.venv\Scripts\python.exe main.py --excel path/to/file.xlsx
```
- Only processes the first worksheet, column A.
- Trims whitespace and ignores headers (`url`, `link`, etc.).
- Validates, normalizes, and deduplicates all URLs before starting any download.
- Emits a clean import summary displaying row numbers for duplicates or invalid cells.

### 3. Explanation of Real Trending-Data Source
- **Real Data Sources**: Real candidate URLs are scraped directly from live search results on TikTok, Douyin, and Facebook Reels using `playwright` browser instances.
- **URL Reality Proof**: The application resolves short redirect URLs using HTTP HEAD requests and validates them against allowed domains. It then executes live metadata probing (`yt-dlp` extraction) on the resolved URL to match the syntactic video ID with the platform video ID returned from the provider's API structure. If the IDs mismatch or yt-dlp fails to retrieve valid metadata, the URL is rejected. Finally, downloads are verified using `ffprobe` to ensure the generated file contains a valid video stream, duration > 0, and non-empty content (>100KB).

