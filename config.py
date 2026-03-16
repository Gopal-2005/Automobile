import os
import sys
import logging
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# --- Environment & Logging Configuration ---
ENVIRONMENT = os.getenv("ENVIRONMENT", "production")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# --- Google Sheets Configuration ---
SHEET_ID = os.getenv("SHEET_ID", os.getenv("GOOGLE_SHEETS_ID"))
SHEET_NAME = "Form_Responses"
CRED_JSON_PATH = os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials.json")

# --- WhatsApp Configuration ---
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN")
WHATSAPP_PHONE_ID = os.getenv("WHATSAPP_PHONE_ID")
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN")

# --- Gemini AI Configuration ---
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')
GEMINI_MODEL_NAME = "models/gemini-2.5-flash"

# --- External Service Configuration ---
KIKSY_API_BASE_URL = os.getenv("KIKSY_API_BASE_URL", "https://llm.kiksy.live")
KIKSY_ASSISTANT_ID = os.getenv("KIKSY_ASSISTANT_ID", "36-wp")

# --- Timeout Configuration (in seconds) ---
HTTP_REQUEST_TIMEOUT = int(os.getenv("HTTP_REQUEST_TIMEOUT", "30"))
EXTERNAL_API_TIMEOUT = int(os.getenv("EXTERNAL_API_TIMEOUT", "10"))
DB_TIMEOUT = int(os.getenv("DB_TIMEOUT", "60"))
DB_COMMAND_TIMEOUT = int(os.getenv("DB_COMMAND_TIMEOUT", "30"))

# --- Retry Configuration ---
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
RETRY_BACKOFF_FACTOR = float(os.getenv("RETRY_BACKOFF_FACTOR", "2"))

# --- Rate Limiting ---
RATE_LIMIT_PER_MINUTE = int(os.getenv("RATE_LIMIT_PER_MINUTE", "60"))

# --- Cache Settings ---
CACHE_EXPIRY = 3600  # 1 hour
AI_CALL_INTERVAL = 0.5

# --- Application Defaults ---
DEFAULT_TIMEOUT_MINUTES = 15


def validate_config():
    """Validate required environment variables on startup"""
    required_vars = {
        "GEMINI_API_KEY": GEMINI_API_KEY,
        "WHATSAPP_ACCESS_TOKEN": WHATSAPP_ACCESS_TOKEN,
        "WHATSAPP_PHONE_ID": WHATSAPP_PHONE_ID,
    }
    
    missing_vars = [var for var, value in required_vars.items() if not value]
    
    if missing_vars:
        error_msg = f"Missing required environment variables: {', '.join(missing_vars)}"
        logger.error(error_msg)
        if ENVIRONMENT == "production":
            raise ValueError(error_msg)
        else:
            logger.warning(f"{error_msg} - Continuing in {ENVIRONMENT} mode")
    
    logger.info(f"✅ Configuration validated for {ENVIRONMENT} environment")
    return True


def get_external_service_url(endpoint: str) -> str:
    """Get full URL for external service endpoints"""
    return f"{KIKSY_API_BASE_URL}/{endpoint.lstrip('/')}"

# --- Language Configuration ---
ENABLE_HINDI = os.getenv("ENABLE_HINDI", "false").lower() == "true"
ENABLE_BENGALI = os.getenv("ENABLE_BENGALI", "false").lower() == "true"
DEFAULT_LANGUAGE = "english"

SUPPORTED_LANGUAGES = {
    "english": {"name": "English", "code": "en", "native": "English"},
}

if ENABLE_HINDI:
    SUPPORTED_LANGUAGES["hindi"] = {"name": "Hindi", "code": "hi", "native": "हिंदी"}

if ENABLE_BENGALI:
    SUPPORTED_LANGUAGES["bengali"] = {"name": "Bengali", "code": "bn", "native": "বাংলা"}
