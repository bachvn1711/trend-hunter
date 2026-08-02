from typing import List, Optional
from pydantic import BaseModel, Field

class VideoRecord(BaseModel):
    platform: str = Field(..., description="Platform name: tiktok, douyin, or facebook")
    url: str = Field(..., description="Unique URL of the video")
    canonical_url: Optional[str] = Field(None, description="Normalised canonical URL (tracking params stripped)")
    video_id: Optional[str] = Field(None, description="Platform-specific video ID extracted from the URL")
    creator: str = Field(..., description="Creator username/display name")
    title: str = Field("", description="Video description or title")
    hashtags: List[str] = Field(default_factory=list, description="List of hashtags associated with the video")
    views: int = Field(0, description="Raw view count")
    likes: int = Field(0, description="Raw like count")
    comments: int = Field(0, description="Raw comment count")
    shares: int = Field(0, description="Raw share count")
    publish_time: str = Field(..., description="ISO-8601 publish timestamp")
    engagement_rate: float = Field(0.0, description="Calculated engagement rate: ((likes + comments + shares) / views) * 100")
    
    # Analysis & Status fields
    viral_score: Optional[float] = Field(None, description="Computed viral score between 0 and 100")
    category: Optional[str] = Field("Other", description="Assigned niche category")
    status: str = Field("metadata_only", description="Processing status: metadata_only or fully_processed")
    local_path: Optional[str] = Field(None, description="Local downloaded video file path")
    hook_analysis: Optional[str] = Field(None, description="Visual hook analysis from vision LLM")
    visual_style: Optional[str] = Field(None, description="Visual style analysis from vision LLM")
    pacing: Optional[str] = Field(None, description="Editing pace analysis from vision LLM")
    transcript: Optional[str] = Field(None, description="Whisper transcript of the video audio")
    
    # New AI-powered analysis fields for technology categories
    subcategory: Optional[str] = Field(None, description="Detected subcategory (e.g. Funny Technology, Smart Technology)")
    ai_summary: Optional[str] = Field(None, description="AI summary of the video content")
    ai_trend_score: Optional[int] = Field(None, description="Trend score between 0 and 100")
    trending_reasons: List[str] = Field(default_factory=list, description="Reasons why this video might be trending")
    topics_and_keywords: List[str] = Field(default_factory=list, description="Main topics and keywords")
    recommended_action: Optional[str] = Field(None, description="Action recommended: download or skip")
