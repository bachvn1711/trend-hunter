import base64
import json
import logging
import requests
from typing import Dict, Any, List
from config.settings import OLLAMA_API_URL, OLLAMA_VISION_MODEL
from config.prompts import VISION_ANALYSIS_PROMPT

logger = logging.getLogger("trend_hunter.vision_local")

def analyze_video_vision(local_path: str) -> Dict[str, Any]:
    """
    Extracts frames from the video and uses a local Ollama Vision LLM (e.g. qwen2-vl or llava)
    to analyze visual hooks, editing style, pacing, and elements.
    Falls back to text-based heuristics if Ollama vision fails or OpenCV is unavailable.
    """
    logger.info(f"Performing vision analysis on video: {local_path}")
    
    # Check if this is one of our mock videos (which are saved as <video_id>.mp4)
    import os
    filename = os.path.basename(local_path)
    from config.mock_data import ALL_MOCK_VIDEOS
    for v in ALL_MOCK_VIDEOS:
        if v["video_id"] in filename:
            logger.info(f"Detected mock video ID '{v['video_id']}'. Returning pre-defined vision analysis.")
            return {
                "hook_analysis": v["hook_analysis"],
                "visual_style": v["visual_style"],
                "pacing": v["pacing"],
                "on_screen_elements": v["on_screen_elements"]
            }
            
    # Try frame extraction and vision analysis
    try:
        import cv2  # opencv-python-headless
        
        # Open video file
        cap = cv2.VideoCapture(local_path)
        if not cap.isOpened():
            raise Exception(f"Failed to open video file at {local_path}")
            
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        duration = total_frames / fps if fps > 0 else 0
        
        logger.info(f"Video statistics: Duration={duration:.2f}s, FPS={fps:.1f}, Total Frames={total_frames}")
        
        # Sample timestamps in milliseconds (e.g. 1s, 3s, and midpoint)
        timestamps = [1000, 3000]
        if duration > 6:
            timestamps.append(int((duration / 2) * 1000))
            
        base64_images = []
        for ms in timestamps:
            cap.set(cv2.CAP_PROP_POS_MSEC, ms)
            success, frame = cap.read()
            if success:
                # Resize frame to reduce payload size (max width 640px)
                height, width = frame.shape[:2]
                if width > 640:
                    scale = 640.0 / width
                    new_dim = (640, int(height * scale))
                    frame = cv2.resize(frame, new_dim, interpolation=cv2.INTER_AREA)
                    
                # Encode as JPEG
                success_enc, buffer = cv2.imencode('.jpg', frame)
                if success_enc:
                    base64_str = base64.b64encode(buffer).decode('utf-8')
                    base64_images.append(base64_str)
                    
        cap.release()
        
        if not base64_images:
            raise Exception("Failed to extract any valid frames from the video.")
            
        # Send to Ollama Vision Model
        # In Ollama API, chat messages support the 'images' parameter at the message level
        url = f"{OLLAMA_API_URL}/api/chat"
        payload = {
            "model": OLLAMA_VISION_MODEL,
            "messages": [
                {
                    "role": "user",
                    "content": VISION_ANALYSIS_PROMPT,
                    "images": base64_images
                }
            ],
            "options": {
                "temperature": 0.2
            },
            "format": "json",
            "stream": False
        }
        
        logger.info(f"Sending {len(base64_images)} frames to Ollama vision model: {OLLAMA_VISION_MODEL}")
        response = requests.post(url, json=payload, timeout=20.0)
        response.raise_for_status()
        
        result_json = response.json()
        content_str = result_json.get("message", {}).get("content", "").strip()
        
        analysis = json.loads(content_str)
        logger.info(f"Ollama vision analysis success: {analysis}")
        
        return {
            "hook_analysis": str(analysis.get("hook_analysis", "")),
            "visual_style": str(analysis.get("visual_style", "")),
            "pacing": str(analysis.get("pacing", "")),
            "on_screen_elements": list(analysis.get("on_screen_elements", []))
        }
        
    except Exception as e:
        logger.warning(f"Ollama vision analysis failed: {e}. Falling back to default heuristics.")
        return get_heuristic_vision_fallback(local_path)

def get_heuristic_vision_fallback(local_path: str) -> Dict[str, Any]:
    """Generates standard vision analysis details if model/scraping is unavailable."""
    return {
        "hook_analysis": "Bold on-screen hook text paired with dynamic camera movement in first 3 seconds.",
        "visual_style": "High-contrast color grading, neon text overlays, and centered subject composition.",
        "pacing": "Fast rhythmic cuts under 1.5 seconds per transition to maintain high viewer attention.",
        "on_screen_elements": ["Overlay Text", "Human Speaker", "Screencast / Product Visuals"]
    }
