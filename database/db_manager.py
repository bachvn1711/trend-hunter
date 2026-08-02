import json
import sqlite3
from typing import Optional
from config.settings import DB_PATH
from database.models import VideoRecord

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Initializes the SQLite database and creates the videos table if it doesn't exist."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            url TEXT PRIMARY KEY,
            platform TEXT NOT NULL,
            creator TEXT NOT NULL,
            title TEXT,
            hashtags TEXT,
            views INTEGER DEFAULT 0,
            likes INTEGER DEFAULT 0,
            comments INTEGER DEFAULT 0,
            shares INTEGER DEFAULT 0,
            publish_time TEXT,
            engagement_rate REAL DEFAULT 0.0,
            viral_score REAL,
            category TEXT,
            status TEXT NOT NULL,
            local_path TEXT,
            hook_analysis TEXT,
            visual_style TEXT,
            pacing TEXT,
            transcript TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # Dynamic column addition for backward compatibility
    for col, col_type in [
        ("subcategory", "TEXT"),
        ("ai_summary", "TEXT"),
        ("ai_trend_score", "INTEGER"),
        ("trending_reasons", "TEXT"),
        ("topics_and_keywords", "TEXT"),
        ("recommended_action", "TEXT"),
        ("canonical_url", "TEXT"),
        ("video_id", "TEXT"),
        ("candidate_id", "TEXT"),
    ]:
        try:
            cursor.execute(f"ALTER TABLE videos ADD COLUMN {col} {col_type}")
        except sqlite3.OperationalError:
            pass  # column already exists

    # Index canonical_url and video_id for fast history lookups
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_canonical_url ON videos(canonical_url)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_video_id ON videos(video_id)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_candidate_id ON videos(candidate_id)"
    )
    conn.commit()
    conn.close()

def save_video_record(record: VideoRecord) -> bool:
    """Upserts a VideoRecord into the database. Returns True if successful."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # Convert list parameters to JSON strings
        hashtags_str = json.dumps(record.hashtags)
        trending_reasons_str = json.dumps(record.trending_reasons)
        topics_str = json.dumps(record.topics_and_keywords)

        cursor.execute("""
            INSERT INTO videos (
                url, platform, creator, title, hashtags, views, likes, comments, shares,
                publish_time, engagement_rate, viral_score, category, status,
                local_path, hook_analysis, visual_style, pacing, transcript,
                subcategory, ai_summary, ai_trend_score, trending_reasons, topics_and_keywords,
                recommended_action, canonical_url, video_id, candidate_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                views = excluded.views,
                likes = excluded.likes,
                comments = excluded.comments,
                shares = excluded.shares,
                engagement_rate = excluded.engagement_rate,
                viral_score = COALESCE(excluded.viral_score, videos.viral_score),
                category = COALESCE(excluded.category, videos.category),
                status = excluded.status,
                local_path = COALESCE(excluded.local_path, videos.local_path),
                hook_analysis = COALESCE(excluded.hook_analysis, videos.hook_analysis),
                visual_style = COALESCE(excluded.visual_style, videos.visual_style),
                pacing = COALESCE(excluded.pacing, videos.pacing),
                transcript = COALESCE(excluded.transcript, videos.transcript),
                subcategory = COALESCE(excluded.subcategory, videos.subcategory),
                ai_summary = COALESCE(excluded.ai_summary, videos.ai_summary),
                ai_trend_score = COALESCE(excluded.ai_trend_score, videos.ai_trend_score),
                trending_reasons = COALESCE(excluded.trending_reasons, videos.trending_reasons),
                topics_and_keywords = COALESCE(excluded.topics_and_keywords, videos.topics_and_keywords),
                recommended_action = COALESCE(excluded.recommended_action, videos.recommended_action),
                canonical_url = COALESCE(excluded.canonical_url, videos.canonical_url),
                video_id = COALESCE(excluded.video_id, videos.video_id),
                candidate_id = COALESCE(excluded.candidate_id, videos.candidate_id)
        """, (
            record.url, record.platform, record.creator, record.title, hashtags_str,
            record.views, record.likes, record.comments, record.shares,
            record.publish_time, record.engagement_rate, record.viral_score,
            record.category, record.status, record.local_path, record.hook_analysis,
            record.visual_style, record.pacing, record.transcript,
            record.subcategory, record.ai_summary, record.ai_trend_score,
            trending_reasons_str, topics_str, record.recommended_action,
            record.canonical_url, record.video_id, record.candidate_id,
        ))
        conn.commit()
        return True
    except Exception as e:
        print(f"[DB ERROR] Failed to save video record: {e}")
        return False
    finally:
        conn.close()

def get_video_by_url(url: str) -> Optional[VideoRecord]:
    """Retrieves a VideoRecord from the database by URL, or None if not found."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM videos WHERE url = ?", (url,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        row_dict = dict(row)
        # Parse JSON string lists back to python lists
        for key in ["hashtags", "trending_reasons", "topics_and_keywords"]:
            try:
                row_dict[key] = json.loads(row_dict[key]) if row_dict.get(key) else []
            except Exception:
                row_dict[key] = []
        return VideoRecord(**row_dict)
    return None


def get_downloaded_urls() -> set:
    """Returns the set of canonical_url (and url) values already fully downloaded."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT url, canonical_url FROM videos WHERE status = 'fully_processed'"
    )
    rows = cursor.fetchall()
    conn.close()
    result = set()
    for row in rows:
        if row["url"]:
            result.add(row["url"])
        if row["canonical_url"]:
            result.add(row["canonical_url"])
    return result


def get_downloaded_video_ids() -> set:
    """Returns the set of video_id values already fully downloaded."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT video_id FROM videos WHERE status = 'fully_processed' AND video_id IS NOT NULL"
    )
    rows = cursor.fetchall()
    conn.close()
    return {row["video_id"] for row in rows}
