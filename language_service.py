"""
Language Service Module
=======================
Handles multi-language support for the automotive chatbot.

Features:
- Auto-detect language from user messages
- Translate responses using Gemini AI
- Manage user language preferences
- Feature flag support for Hindi and Bengali
"""

import os
import re
import logging
from typing import Optional, Dict, List

from config import SUPPORTED_LANGUAGES, DEFAULT_LANGUAGE, GEMINI_API_KEY

logger = logging.getLogger(__name__)

# In-memory storage for user language preferences
USER_LANGUAGE_PREFERENCES: Dict[str, str] = {}

# Translation cache to reduce API calls
TRANSLATION_CACHE: Dict[str, str] = {}


def get_enabled_languages() -> List[str]:
    """
    Get list of enabled languages based on feature flags
    
    Returns:
        List[str]: List of enabled language codes
    """
    return list(SUPPORTED_LANGUAGES.keys())


def detect_language(text: str) -> str:
    """
    Detect language from text using script detection and Hinglish/Banglish keywords
    
    Args:
        text (str): Input text
        
    Returns:
        str: Detected language code (english, hindi, or bengali)
    """
    if not text:
        return DEFAULT_LANGUAGE
    
    text_lower = text.lower()
    
    # Check for Devanagari script (Hindi)
    hindi_pattern = re.compile(r'[\u0900-\u097F]')
    if hindi_pattern.search(text):
        if "hindi" in SUPPORTED_LANGUAGES:
            logger.info(f"🌐 Detected Hindi script in: {text[:50]}...")
            return "hindi"
    
    # Check for Bengali script
    bengali_pattern = re.compile(r'[\u0980-\u09FF]')
    if bengali_pattern.search(text):
        if "bengali" in SUPPORTED_LANGUAGES:
            logger.info(f"🌐 Detected Bengali script in: {text[:50]}...")
            return "bengali"
    
    # Check for Hinglish (Hindi words written in English/Latin script)
    # Common Hindi words in romanized form
    hinglish_keywords = [
        # Pronouns & common words
        'kya', 'hai', 'hain', 'kaise', 'kaisa', 'kahan', 'kahaan', 'khaha', 
        'thu', 'tum', 'aap', 'main', 'mujhe', 'mera', 'meri', 'mere',
        'yeh', 'woh', 'ye', 'wo', 'kab', 'kyun', 'kyu', 'kaise',
        # Verbs
        'chahiye', 'chahie', 'chahta', 'chahti', 'dikhao', 'dikha', 'batao', 'bata',
        'hoga', 'hogi', 'hoge', 'hua', 'hui', 'karna', 'karo', 'kare',
        # Questions
        'kitna', 'kitni', 'kitne', 'kaunsa', 'kaunsi', 'kaun',
        # Common phrases
        'accha', 'acha', 'theek', 'thik', 'nahi', 'nahin', 'haan', 'han',
        'shukriya', 'dhanyavad', 'namaste',
    ]
    
    # Check if text contains Hinglish keywords
    words = text_lower.split()
    hinglish_matches = sum(1 for word in words if word in hinglish_keywords)
    
    # If 20% or more words are Hinglish, detect as Hindi
    if words and hinglish_matches / len(words) >= 0.2:
        if "hindi" in SUPPORTED_LANGUAGES:
            logger.info(f"🌐 Detected Hinglish in: {text[:50]}... (matched {hinglish_matches}/{len(words)} words)")
            return "hindi"
    
    # Check for Banglish (Bengali words written in English/Latin script)
    banglish_keywords = [
        'kemon', 'achen', 'acchi', 'tumi', 'apni', 'ami', 'amar', 
        'kothay', 'kobe', 'keno', 'ki', 'hobe', 'hoyeche', 'korbo',
        'dhonnobad', 'shukriya', 'nomoshkar',
    ]
    
    banglish_matches = sum(1 for word in words if word in banglish_keywords)
    if words and banglish_matches / len(words) >= 0.2:
        if "bengali" in SUPPORTED_LANGUAGES:
            logger.info(f"🌐 Detected Banglish in: {text[:50]}... (matched {banglish_matches}/{len(words)} words)")
            return "bengali"
    
    # Default to English
    return DEFAULT_LANGUAGE


async def translate_text(text: str, target_language: str) -> str:
    """
    Translate text to target language using Gemini AI
    
    Args:
        text (str): Text to translate
        target_language (str): Target language code
        
    Returns:
        str: Translated text
    """
    # Don't translate if target is English or text is empty
    if target_language == "english" or not text or not text.strip():
        return text
    
    # Check if language is enabled
    if target_language not in SUPPORTED_LANGUAGES:
        logger.warning(f"⚠️ Language '{target_language}' not enabled, returning original text")
        return text
    
    # Check cache
    cache_key = f"{text[:100]}_{target_language}"
    if cache_key in TRANSLATION_CACHE:
        logger.info(f"📦 Using cached translation for {target_language}")
        return TRANSLATION_CACHE[cache_key]
    
    try:
        if not GEMINI_API_KEY:
            logger.error("❌ GEMINI_API_KEY not set, cannot translate")
            return text
        
        # Configure Gemini Client
        from google import genai
        client = genai.Client(api_key=GEMINI_API_KEY)
        
        # Get language name
        lang_name = SUPPORTED_LANGUAGES[target_language]["name"]
        
        # Create translation prompt
        translation_prompt = f"""Translate the following text to {lang_name}. 
Maintain automotive terminology and keep technical terms accurate.
Keep any brand names, car model names, and URLs unchanged.
Be natural and conversational in {lang_name}.

Text to translate:
{text}

Provide only the translation, no explanations."""

        # Use Gemini for translation
        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=translation_prompt
        )
        
        translated_text = response.text.strip()
        
        # Cache the translation
        TRANSLATION_CACHE[cache_key] = translated_text
        
        logger.info(f"✅ Translated to {lang_name}: {text[:50]}... -> {translated_text[:50]}...")
        
        return translated_text
        
    except Exception as e:
        logger.error(f"❌ Translation error for {target_language}: {e}")
        return text  # Return original text on error


def get_user_language(user_id: str) -> str:
    """
    Get user's preferred language
    
    Args:
        user_id (str): User ID
        
    Returns:
        str: User's language preference (default: english)
    """
    return USER_LANGUAGE_PREFERENCES.get(user_id, DEFAULT_LANGUAGE)


def set_user_language(user_id: str, language: str) -> bool:
    """
    Set user's language preference
    
    Args:
        user_id (str): User ID
        language (str): Language code
        
    Returns:
        bool: True if language was set successfully
    """
    if language not in SUPPORTED_LANGUAGES:
        logger.warning(f"⚠️ Invalid language '{language}' for user {user_id}")
        return False
    
    USER_LANGUAGE_PREFERENCES[user_id] = language
    logger.info(f"🌐 Set language for {user_id}: {language}")
    return True


def get_language_selection_message() -> Dict:
    """
    Get language selection menu with enabled languages
    
    Returns:
        Dict: WhatsApp-formatted language selection message
    """
    languages = []
    for lang_code, lang_info in SUPPORTED_LANGUAGES.items():
        languages.append(f"{lang_info['native']} ({lang_info['name']})")
    
    message = "Please select your preferred language:\nकृपया अपनी पसंदीदा भाषा चुनें:\nঅনুগ্রহ করে আপনার পছন্দের ভাষা নির্বাচন করুন:"
    
    return {
        "text": message,
        "function_response_id": "1",
        "functin_response": [{
            "data": languages,
            "data_type": "list",
            "message": "Select Language / भाषा चुनें / ভাষা নির্বাচন করুন"
        }]
    }


def get_language_code_from_selection(selection: str) -> Optional[str]:
    """
    Extract language code from user selection
    
    Args:
        selection (str): User's language selection
        
    Returns:
        Optional[str]: Language code or None
    """
    for lang_code, lang_info in SUPPORTED_LANGUAGES.items():
        if lang_info['native'] in selection or lang_info['name'].lower() in selection.lower():
            return lang_code
    return None


# Pre-translated common phrases for better performance
COMMON_PHRASES = {
    "hindi": {
        "thank_you": "धन्यवाद",
        "how_can_i_help": "मैं आपकी कैसे मदद कर सकता हूं?",
        "please_wait": "कृपया प्रतीक्षा करें...",
        "error": "त्रुटि",
        "success": "सफल",
    },
    "bengali": {
        "thank_you": "ধন্যবাদ",
        "how_can_i_help": "আমি কিভাবে আপনাকে সাহায্য করতে পারি?",
        "please_wait": "অনুগ্রহ করে অপেক্ষা করুন...",
        "error": "ত্রুটি",
        "success": "সফল",
    }
}


def get_phrase(phrase_key: str, language: str) -> str:
    """
    Get pre-translated common phrase
    
    Args:
        phrase_key (str): Phrase key
        language (str): Target language
        
    Returns:
        str: Translated phrase or original key
    """
    if language == "english":
        return phrase_key.replace("_", " ").title()
    
    if language in COMMON_PHRASES and phrase_key in COMMON_PHRASES[language]:
        return COMMON_PHRASES[language][phrase_key]
    
    return phrase_key


def get_language_code_for_api(language: str) -> str:
    """
    Convert language name to API language code
    
    Args:
        language (str): Language name (english, hindi, bengali, etc.)
        
    Returns:
        str: API language code (en, hi, ben, tel, tl, or)
    """
    language_map = {
        "english": "en",
        "hindi": "hi",
        "bengali": "ben",
        "telugu": "tel",
        "tamil": "tl",
        "odia": "or"
    }
    
    return language_map.get(language.lower(), "en")
