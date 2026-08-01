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
    conn.commit()
    conn.close()

def save_video_record(record: VideoRecord) -> bool:
    """Upserts a VideoRecord into the database. Returns True if successful."""
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        # Convert list of hashtags to JSON string
        hashtags_str = json.dumps(record.hashtags)
        
        cursor.execute("""
            INSERT INTO videos (
                url, platform, creator, title, hashtags, views, likes, comments, shares,
                publish_time, engagement_rate, viral_score, category, status,
                local_path, hook_analysis, visual_style, pacing, transcript
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                transcript = COALESCE(excluded.transcript, videos.transcript)
        """, (
            record.url, record.platform, record.creator, record.title, hashtags_str,
            record.views, record.likes, record.comments, record.shares,
            record.publish_time, record.engagement_rate, record.viral_score,
            record.category, record.status, record.local_path, record.hook_analysis,
            record.visual_style, record.pacing, record.transcript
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
        # Parse hashtags JSON string back to list
        try:
            row_dict["hashtags"] = json.loads(row_dict["hashtags"])
        except Exception:
            row_dict["hashtags"] = []
        return VideoRecord(**row_dict)
    return None
