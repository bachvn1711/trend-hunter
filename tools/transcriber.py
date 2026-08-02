import os
import logging
from typing import Optional
from config.settings import WHISPER_MODEL_NAME

logger = logging.getLogger("trend_hunter.transcriber")

# Global cache for the loaded whisper model
_whisper_model = None

def transcribe_video(local_path: str) -> str:
    """
    Transcribes the audio of a local video file using Whisper STT.
    Falls back gracefully if Whisper is not installed or model loading fails.
    """
    global _whisper_model
    logger.info(f"Transcribing video: {local_path} using Whisper model: {WHISPER_MODEL_NAME}")
    
    # Check if this is one of our mock videos (which are saved as <video_id>.mp4)
    import os
    filename = os.path.basename(local_path)
    from config.mock_data import ALL_MOCK_VIDEOS
    for v in ALL_MOCK_VIDEOS:
        if v["video_id"] in filename:
            logger.info(f"Detected mock video ID '{v['video_id']}'. Returning pre-defined transcript.")
            return v["transcript"]
            
    # If set to mock, return placeholder right away
    if WHISPER_MODEL_NAME.lower() == "mock":
        logger.info("Using mock transcriber placeholder.")
        return "This is a mock transcription placeholder. In a full run with a Whisper model, this would contain the actual spoken text from the short-form video."
        
    try:
        import whisper
        
        # Lazy loading of model
        if _whisper_model is None:
            logger.info(f"Loading Whisper model '{WHISPER_MODEL_NAME}' into memory...")
            _whisper_model = whisper.load_model(WHISPER_MODEL_NAME)
            logger.info("Whisper model loaded successfully.")
            
        # Transcribe audio from video file
        result = _whisper_model.transcribe(local_path)
        transcript = result.get("text", "").strip()
        
        logger.info(f"Successfully transcribed video. Length: {len(transcript)} chars.")
        return transcript
        
    except Exception as e:
        logger.warning(f"Whisper transcription failed: {e}. Falling back to default transcript.")
        return "Speech-to-text transcription unavailable. Whisper model could not be loaded or executed due to resource constraints."
