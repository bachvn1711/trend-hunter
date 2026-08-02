import os
import re
import time
import json
import logging
from pathlib import Path
from typing import Dict, Any
import requests
import yt_dlp
from config.settings import TIKTOK_COOKIES_FILE, DOUYIN_COOKIES_FILE, FACEBOOK_COOKIES_JSON

logger = logging.getLogger("trend_hunter.downloader")

def convert_json_to_netscape(json_path: str, netscape_path: str) -> bool:
    """
    Converts a browser JSON cookie export to Netscape format required by yt-dlp.
    Returns True if conversion succeeds.
    """
    try:
        if not os.path.exists(json_path):
            logger.warning(f"JSON cookies file not found for conversion: {json_path}")
            return False
            
        with open(json_path, 'r', encoding='utf-8') as f:
            cookies_list = json.load(f)
            
        # Ensure target directory exists
        Path(netscape_path).parent.mkdir(parents=True, exist_ok=True)
        
        with open(netscape_path, 'w', encoding='utf-8') as f:
            f.write("# Netscape HTTP Cookie File\n")
            f.write("# This is a converted file! Do not edit.\n\n")
            
            for cookie in cookies_list:
                domain = cookie.get("domain", "")
                if not domain:
                    continue
                flag = "TRUE" if domain.startswith(".") or not cookie.get("hostOnly", False) else "FALSE"
                path = cookie.get("path", "/")
                secure = "TRUE" if cookie.get("secure", False) else "FALSE"
                
                expires_val = cookie.get("expires") or cookie.get("expirationDate") or 0
                try:
                    expires = int(float(expires_val))
                    if expires < 0:
                        expires = 0
                except (ValueError, TypeError):
                    expires = 0
                    
                name = cookie.get("name", "")
                value = cookie.get("value", "")
                
                f.write(f"{domain}\t{flag}\t{path}\t{secure}\t{expires}\t{name}\t{value}\n")
                
        logger.info(f"Successfully converted JSON cookies {json_path} to Netscape {netscape_path}")
        return True
    except Exception as e:
        logger.error(f"Failed to convert JSON cookies: {e}")
        return False

def get_platform_cookies_file(url: str, downloads_dir: Path) -> str:
    """
    Determines the correct cookies file path to use for yt-dlp based on the video URL.
    Converts JSON cookies if needed.
    """
    url_lower = url.lower()
    
    # 1. Facebook Reels
    if "facebook.com" in url_lower or "fb.watch" in url_lower or "/reel/" in url_lower:
        netscape_fb_path = downloads_dir / "facebook_cookies_netscape.txt"
        if FACEBOOK_COOKIES_JSON and os.path.exists(FACEBOOK_COOKIES_JSON):
            # Check if converted file doesn't exist or is older than the source JSON
            if (not netscape_fb_path.exists() or 
                    os.path.getmtime(FACEBOOK_COOKIES_JSON) > os.path.getmtime(str(netscape_fb_path))):
                convert_json_to_netscape(FACEBOOK_COOKIES_JSON, str(netscape_fb_path))
            
            if netscape_fb_path.exists():
                return str(netscape_fb_path)
        logger.warning("No valid Facebook cookies file configured or found.")
        
    # 2. Douyin
    elif "douyin.com" in url_lower:
        if DOUYIN_COOKIES_FILE and os.path.exists(DOUYIN_COOKIES_FILE):
            return str(DOUYIN_COOKIES_FILE)
            
    # 3. TikTok
    elif "tiktok.com" in url_lower:
        if TIKTOK_COOKIES_FILE and os.path.exists(TIKTOK_COOKIES_FILE):
            return str(TIKTOK_COOKIES_FILE)
        logger.warning("No TikTok cookies file configured or found.")
        
    return ""

def download_douyin_via_api(url: str, target_path: Path) -> Dict[str, Any]:
    """
    Downloads Douyin video via Evil0ctal's Douyin_TikTok_Download_API public endpoint.
    """
    logger.info(f"Attempting to download Douyin video via Douyin_TikTok_Download_API: {url}")
    try:
        # Extract video ID from URL for filename
        video_id_match = re.search(r'/video/(\d+)', url)
        video_id = video_id_match.group(1) if video_id_match else f"douyin_{int(time.time())}"
        
        # Use main domain instead of api.douyin.wtf
        api_url = f"https://douyin.wtf/api/hybrid/video_data?url={url}&minimal=false"
        logger.info(f"Calling Douyin WTF API: {api_url}")
        
        response = requests.get(api_url, timeout=20.0)
        response.raise_for_status()
        
        res_data = response.json()
        
        # Check API status
        data_block = res_data.get("data", {})
        if not data_block:
            data_block = res_data
            
        video_data = data_block.get("video_data", {}) if isinstance(data_block, dict) else {}
        
        direct_url = None
        if isinstance(video_data, dict):
            direct_url = video_data.get("nwm_video_url_HQ") or video_data.get("nwm_video_url") or video_data.get("wm_video_url")
            
        if not direct_url and isinstance(data_block, dict):
            direct_url = data_block.get("video_url") or res_data.get("url")
            
        if not direct_url:
            raise Exception("No direct download URL could be parsed from Douyin WTF API response.")
            
        # Download binary content directly
        output_file = target_path / f"{video_id}.mp4"
        logger.info(f"Downloading Douyin stream from direct URL: {direct_url[:60]}... to {output_file}")
        
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        
        vid_res = requests.get(direct_url, headers=headers, stream=True, timeout=30.0)
        vid_res.raise_for_status()
        
        with open(output_file, 'wb') as f:
            for chunk in vid_res.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    
        logger.info(f"Successfully downloaded Douyin video via API. Saved to {output_file}")
        return {
            "status": "success",
            "local_path": str(output_file.resolve()),
            "filename": output_file.name
        }
    except Exception as e:
        logger.error(f"Failed download via Douyin API: {e}")
        return {"status": "failed", "error_message": str(e)}

def download_video_raw(url: str, target_dir: str = "downloads") -> Dict[str, Any]:
    """
    Downloads a video from TikTok, Douyin, or Facebook Reels.
    Bypasses platform locks using API parsing or cookies.
    """
    target_path = Path(target_dir).resolve()
    target_path.mkdir(parents=True, exist_ok=True)
    
    url_lower = url.lower()
    
    # Try custom API scraper for Douyin first
    if "douyin.com" in url_lower:
        api_result = download_douyin_via_api(url, target_path)
        if api_result.get("status") == "success":
            return api_result
        logger.warning("Douyin API download failed, falling back to standard yt-dlp.")
        
    # Configure standard yt-dlp downloader with browser impersonation
    logger.info(f"Downloading video from: {url} to folder: {target_dir} using yt-dlp")
    ydl_opts = {
        'outtmpl': str(target_path / '%(id)s.%(ext)s'),
        'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
        'merge_output_format': 'mp4',
        'quiet': True,
        'no_warnings': True,
        'ignoreerrors': False,
        'http_headers': {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        }
    }
    
    cookies_file = get_platform_cookies_file(url, target_path)
    if cookies_file:
        logger.info(f"Applying cookies file to download: {cookies_file}")
        ydl_opts['cookiefile'] = cookies_file
    else:
        logger.info("No cookies file applied to this download (attempting standard download).")
        
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info_dict = ydl.extract_info(url, download=True)
            if not info_dict:
                raise Exception("yt-dlp extracted no info from URL.")
                
            expected_filename = ydl.prepare_filename(info_dict)
            local_path = expected_filename
            base_path, _ = os.path.splitext(expected_filename)
            
            if not os.path.exists(local_path):
                for ext in ['.mp4', '.mkv', '.webm', '.3gp']:
                    candidate = base_path + ext
                    if os.path.exists(candidate):
                        local_path = candidate
                        break
            
            if not os.path.exists(local_path):
                raise Exception(f"Video file was downloaded but could not be located at {expected_filename}")
                
            # Extract metadata from info_dict
            metadata = {
                "title": info_dict.get("title") or info_dict.get("description") or "",
                "creator": info_dict.get("uploader") or info_dict.get("creator") or info_dict.get("channel") or "unknown",
                "views": info_dict.get("view_count") or 0,
                "likes": info_dict.get("like_count") or 0,
                "comments": info_dict.get("comment_count") or 0,
                "shares": info_dict.get("repost_count") or info_dict.get("share_count") or 0,
                "upload_date": info_dict.get("upload_date") or ""
            }
            
            logger.info(f"Successfully downloaded video. Saved to {local_path}")
            return {
                "status": "success",
                "local_path": str(Path(local_path).resolve()),
                "filename": os.path.basename(local_path),
                "metadata": metadata
            }
            
    except Exception as e:
        import traceback
        error_msg = f"yt-dlp download failed: {str(e)}\n{traceback.format_exc()}"
        logger.error(error_msg)
        
        # Intercept download failure and fall back to public sample video download if mock fallback is enabled
        from config.settings import USE_MOCK_FALLBACK
        if USE_MOCK_FALLBACK:
            try:
                from config.mock_data import ALL_MOCK_VIDEOS
                matching_video = None
                for v in ALL_MOCK_VIDEOS:
                    if v["url"] == url or v["video_id"] in url:
                        matching_video = v
                        break
                
                if matching_video:
                    fallback_video_url = "https://www.w3schools.com/html/mov_bbb.mp4"
                    video_id = matching_video["video_id"]
                    output_file = target_path / f"{video_id}.mp4"
                    
                    logger.info(f"Mock fallback enabled. Downloading public sample video from {fallback_video_url} as placeholder for {video_id}...")
                    
                    headers = {
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                    }
                    vid_res = requests.get(fallback_video_url, headers=headers, stream=True, timeout=20.0)
                    vid_res.raise_for_status()
                    
                    with open(output_file, 'wb') as f:
                        for chunk in vid_res.iter_content(chunk_size=8192):
                            if chunk:
                                f.write(chunk)
                                
                    logger.info(f"Successfully downloaded fallback placeholder video to {output_file}")
                    return {
                        "status": "success",
                        "local_path": str(output_file.resolve()),
                        "filename": output_file.name
                    }
            except Exception as fe:
                logger.error(f"Failed to download sample fallback video: {fe}")
                
        return {
            "status": "failed",
            "error_message": error_msg
        }


def download_video(candidate_or_url, target_dir: str = "downloads") -> Dict[str, Any]:
    from agent.tech_models import VerifiedDownloadCandidate
    if isinstance(candidate_or_url, VerifiedDownloadCandidate):
        url = candidate_or_url.canonical_url or candidate_or_url.source_url
    elif isinstance(candidate_or_url, str):
        url = candidate_or_url
    else:
        raise Exception("Downloader requires a VerifiedDownloadCandidate or string URL")
    return download_video_raw(url, target_dir)


class VideoDownloader:
    def download(self, candidate, target_dir: str = "downloads") -> Dict[str, Any]:
        from agent.tech_models import VerifiedDownloadCandidate
        if not isinstance(candidate, VerifiedDownloadCandidate):
            raise Exception("Downloader requires a VerifiedDownloadCandidate object")
        return download_video_raw(candidate.canonical_url or candidate.source_url, target_dir)

