import logging
import asyncio
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List

from config import AI_CALL_INTERVAL, GEMINI_API_KEY, GEMINI_MODEL_NAME
from services.car_service import (
    get_car_data_by_name, 
    get_user_car_context, 
    update_user_car_context,
    is_specific_model_name    
)
from services.whatsapp_service import send_whatsapp_message
from services.redis_service import get_main_menu_message
from services.sheet_service import handle_form_request

from dynamic_model_loader import CAR_DATA_REGISTRY, MAIN_MENU_DATA, load_information_file, load_system_prompt
from live_agent_db import insert_chat_message
from universal_tags import TAGGING, model1

import google.generativeai as genai
from tools_def import TOOL_DEF

logger = logging.getLogger(__name__)

# --- State ---
SESSION_ID = {}
KNOWN_USERS = set()

# Initialize Gemini (if not done globally)
if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

# Load resources
try:
    base_system_prompt = load_system_prompt()
    knowledge_base_content = load_information_file()
except Exception as e:
    logger.error(f"Failed to load prompts/knowledge base: {e}")
    base_system_prompt = ""
    knowledge_base_content = ""

# --- Helper Functions ---
# Placeholder for missing function, will be filled if found
def get_whatsapp_response(action_name: str, user_id: str = None):
    # This function seems to fetch message from MAIN_MENU_DATA and format it.
    # Based on usage in universal_auto_api.py
    msg = get_main_menu_message(action_name)
    # Return a dict structure as expected by callers
    return {
        "status": "success",
        "message": msg,
        "data_type": "text" # Default
    }

async def inactivity_monitor(raw_user_id: str, session_id: str, project_id: str, phone_number: str):
    logger.info(f"[MONITOR STARTED] {raw_user_id}")
    while True:
        if raw_user_id not in SESSION_ID:
            break

        if not isinstance(SESSION_ID[raw_user_id], dict):
            SESSION_ID[raw_user_id] = {"last_activity": datetime.now(), "history": []}
            
        last_active = SESSION_ID[raw_user_id].get("last_activity", datetime.now())

        if datetime.now() - last_active > timedelta(minutes=15):
            try:
                history = SESSION_ID[raw_user_id].get('history', [])
                user_prompt = f"Here is the chat history:\n{history}\n\nSummarize and assign tags."
                
                # Using model1 from universal_tags or similar
                # Assuming model1 is available and configured
                response = await model1.start_chat().send_message_async(user_prompt)
                
                query_token = 0
                llm_token = 0
                if response.usage_metadata:
                    query_token = response.usage_metadata.prompt_token_count
                    llm_token = response.usage_metadata.candidates_token_count

                response_text = response.candidates[0].content.parts[0].text.strip()
                if response_text.startswith("```json") and response_text.endswith("```"):
                    result = response_text[7:-3].strip()
                elif response_text.startswith("```") and response_text.endswith("```"):
                    result = response_text[3:-3].strip()
                else:
                    result = response_text

            except Exception as e:
                logger.error(f"❌ Error while processing response: {e}")
                result = str({"chat_summary": "", "tags": []})

            logger.info(f"Final chat summary: {result}")

            await send_whatsapp_message(
                phone_number,
                "👉 Your session has expired due to inactivity. Please restart the conversation by sending a ‘Hi’ message."
            )
            
            await insert_chat_message(
                user_id=phone_number,
                session_id=raw_user_id,
                project_id=project_id,
                user_query=user_prompt,
                tag=result,
                query_token=query_token,
                llm_response=result,
                llm_token=llm_token
            )
            
            SESSION_ID.pop(raw_user_id, None)
            TAGGING.pop(raw_user_id, None)
            break

        await asyncio.sleep(10)

def search_knowledge_base(query: str):
    """Search knowledge base for specific information"""
    if not knowledge_base_content:
        return None

    query_lower = query.lower()
    lines = knowledge_base_content.split('\n')

    best_match = None
    best_score = 0

    for i, line in enumerate(lines):
        if line.startswith('Q:'):
            line_lower = line.lower()
            score = 0
            query_words = query_lower.split()

            for word in query_words:
                if len(word) > 2 and word in line_lower:
                    score += 1

            if score > best_score and score > 2:
                if i + 1 < len(lines) and lines[i + 1].startswith('A:'):
                    question = line[2:].strip()
                    answer = lines[i + 1][2:].strip()
                    full_answer = answer
                    j = i + 2
                    while j < len(lines) and not lines[j].startswith('Q:') and lines[j].strip():
                        full_answer += '\n' + lines[j].strip()
                        j += 1

                    best_match = {
                        "status": "success",
                        "message": f"📍 **{question}**\n\n{full_answer}",
                        "source": "knowledge_base"
                    }
                    best_score = score

    return best_match

def handle_feature_queries(prompt_lower: str, user_id: str = None):
    """Handle feature-specific queries"""
    feature_mappings = {
        "features": "camry features", # Example from original
        "safety": "More about this",
        "interior": "More about this",
        "technology": "More about this",
        "specifications": "More about this",
        "details": "More about this"
    }

    for car_name in CAR_DATA_REGISTRY.keys():
        if car_name != 'Main Menu' and car_name.lower() in prompt_lower:
            for feature_key, action in feature_mappings.items():
                if feature_key in prompt_lower:
                    from services.car_service import get_car_response_with_media_id # Lazy import
                    car_data = get_car_data_by_name(car_name)
                    if car_data and action in car_data:
                        logger.info(f"✅ Feature query match: '{prompt_lower}' -> {car_name} -> {action}")
                        return get_car_response_with_media_id(car_name, action) # Note: get_car_response_with_media_id needs to be available
            break
    return None

