"""
Universal Automotive Backend API
================================

This module serves as the central "brain" for the automotive showroom chatbot.
It handles all user interactions, from searching for cars to comparing models and booking services.

Key Features:
1.  **Universal Design**: Works for ANY car showroom by loading configuration from `.env` and data from Redis/JSON.
2.  **Intelligent Search**: Uses fuzzy matching to understand typos (e.g., "fortuner" vs "fortunr").
3.  **Dynamic Comparison**: Compares any two vehicles using detailed specification data.
4.  **WhatsApp Integration**: Formats responses specifically for WhatsApp (buttons, lists, images).
5.  **Lazy Loading**: Fetches data only when needed to ensure fast startup and low memory usage.

How it works:
-   **User Request**: Received via FastAPI endpoint `/generate`.
-   **Processing**:
    1.  Checks if the request is for a specific car.
    2.  Checks if it's a comparison request.
    3.  Checks if it's a general query (e.g., "Show me SUVs").
    4.  If none match, it might route to an AI model (LLM) for a conversational response.
-   **Response**: Returns a JSON object structured for the frontend (WhatsApp bot).

Configuration:
-   Showroom Name, Brand Name, and Spreadsheet details are set in the `.env` file.
-   Car data is loaded from `JSON/Sales` folder or `cars/cars_data.py` (for detailed styling).

"""
# ------------------------------
# 🔐 Load Environment Variables (Priority 1)
# ------------------------------
# MUST BE LOADED BEFORE ANY OTHER IMPORTS to avoid "empty config" bugs
from dotenv import load_dotenv
load_dotenv()

import asyncio
import re
import os
import logging
import time
import sys
import json
import asyncpg
from typing import Optional, Dict, Any, List
import hashlib
import hmac
from contextlib import asynccontextmanager
import httpx
from pydantic import BaseModel, field_validator
import uvicorn
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

import requests
from dynamic_model_loader import CAR_DATA_REGISTRY, CAR_NAME_MAPPINGS, MAIN_MENU_DATA, create_enhanced_system_prompt, get_car_data_from_redis_by_name, load_information_file, load_system_prompt
from tools_def import TOOL_DEF
import utility
from utility import WHATSAPP_CONFIG, format_all_cars_message, format_car_details_from_data
from car_data_manager import car_data_manager, get_car_data
from sheet import identify_form_type, normalize_field_name, store_meta_form_data,store_form_submission
import gspread
from google.oauth2.service_account import Credentials
from live_agent_db import close_db_resources, initialize_db_resources, insert_chat_message, update_handover,format_payload_to_string,get_handover_status,insert_liveagentFlag
from universal_tags import TAGGING, init_tagging, tag_it, get_ai_tag
from google import genai
from google.genai import types
from config import (
    CRED_JSON_PATH, SHEET_ID, SHEET_NAME, 
    WHATSAPP_PHONE_ID, WHATSAPP_ACCESS_TOKEN, 
    GEMINI_API_KEY
)

# Initialize Gemini AI Client
client = None
if GEMINI_API_KEY:
    client = genai.Client(api_key=GEMINI_API_KEY)

from services.car_service import (
    get_price_key_for_car, get_car_variants_unified, 
    get_car_data_by_name, is_specific_model_name, 
    get_model_name_from_context, get_all_car_names,
    find_closest_car_name, extract_car_names_with_fuzzy_matching,
    get_car_response_with_media_id, update_user_car_context,
    get_user_car_context
)
from datetime import datetime, timedelta, timezone
from services.sheet_service import handle_form_request, initialize_sheets, gs_sheet
from services.whatsapp_service import send_whatsapp_message
from services.redis_service import get_main_menu_message
from bot.core import (
    inactivity_monitor, search_knowledge_base, 
    handle_feature_queries, SESSION_ID, KNOWN_USERS,
    get_whatsapp_response
)
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
import language_service
from utils import get_cache_key, clear_expired_cache, RESPONSE_CACHE, CACHE_LOCK


SESSION_ID = {}
KNOWN_USERS = set()  # Track known users for new user detection
INSURANCE_RENEWAL_FLOW = {}  # Insurance renewal flow state tracking

# --- Setup Google Sheets for New User Logging ---
CRED_JSON_PATH = os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials.json")  # path to your JSON
# Use SPREADSHEET_ID from env, fallback to GOOGLE_SHEETS_ID for backward compat
SHEET_ID = os.getenv("SPREADSHEET_ID") or os.getenv("GOOGLE_SHEETS_ID")
SHEET_NAME = os.getenv("SPREADSHEET_NAME", "NewUsers")

# Google Sheets is optional
if CRED_JSON_PATH and not os.path.exists(CRED_JSON_PATH):
    print("[WARNING] Google credentials JSON file not found - Google Sheets disabled")
    CRED_JSON_PATH = None

# --- Setup Google Sheets ---



# Performance monitoring removed to fix import issues

# Simple in-memory session storage for tracking user's last viewed car
USER_CAR_CONTEXT = {}

# Insurance renewal flow state tracking
# Format: {user_id: {"step": "claim_question|preference_question|complete", "responses": {...}}}
INSURANCE_RENEWAL_FLOW = {}




 



    




from datetime import datetime














 

 

 
base_system_prompt = load_system_prompt()
# Load knowledge base and information
knowledge_base_content = load_information_file()

# Create enhanced system prompt with knowledge base
system_prompt = create_enhanced_system_prompt(base_system_prompt, knowledge_base_content)

app = FastAPI()

class GenerateRequest(BaseModel):
    prompt: str
    user_id: str
    liveagent_status: Optional[int] = 0
    
    @field_validator('prompt')
    @classmethod
    def validate_prompt(cls, v):
        if not v or not v.strip():
            raise ValueError('Prompt cannot be empty')
        if len(v) > 10000:  # Limit prompt length
            raise ValueError('Prompt too long (max 10000 characters)')
        return v
    
    @field_validator('user_id')
    @classmethod
    def validate_user_id(cls, v):
        if not v or not v.strip():
            raise ValueError('User ID is required')
        return v.strip()

class FormSubmissionRequest(BaseModel):
    form_data: Dict[str, Any]
    user_id: str
    form_type: Optional[str] = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup code
    print("Application startup...")
    # Validate configuration
    from config import validate_config
    try:
        validate_config()
    except Exception as e:
        logger.error(f"Configuration validation failed: {e}")
    
    await initialize_db_resources() 
    # await initialize_redis_client() # initialize_redis_client is not defined
    # initialize_gemini_model() # This is CPU-bound, but SDK might have async init under an async func
    
    # Start Insurance Reminder Service as background task
    # from services.insurance_reminder_service import start_insurance_reminder_background
    # insurance_task = asyncio.create_task(start_insurance_reminder_background())
    # print("🔔 Insurance Reminder Service started as background task")
    
    print("Application resources initialized.")
    yield
    # Shutdown code
    print("Application shutdown...")
    
    # Cancel insurance reminder task
    # insurance_task.cancel()
    # try:
    #     await insurance_task
    # except asyncio.CancelledError:
    #     print("🔔 Insurance Reminder Service stopped")
    
    await close_db_resources()
    # await close_redis_client() # close_redis_client is not defined
    print("Application resources closed.")

app = FastAPI(lifespan=lifespan)

# Configure logging FIRST before using logger
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

# Configure CORS - for backend-only webhooks, * is acceptable
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "*").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)

# Configure rate limiting
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Request size limit middleware
MAX_REQUEST_SIZE = 1024 * 1024  # 1MB

@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    if request.headers.get("content-length"):
        content_length = int(request.headers["content-length"])
        if content_length > MAX_REQUEST_SIZE:
            return JSONResponse(
                status_code=413,
                content={"detail": "Request too large (max 1MB)"}
            )
    return await call_next(request)

GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')


# Initialize Gemini AI
# Client is initialized above


# Store user context for each session
USER_CONTEXT = {}

# Enhanced caching and performance optimization
import threading
from functools import lru_cache
import hashlib

def search_knowledge_base(query):
    """Search knowledge base for specific information - simplified approach"""
    if not knowledge_base_content:
        return None

    query_lower = query.lower()
    lines = knowledge_base_content.split('\n')

    # Look for relevant Q&A pairs with scoring for better matching
    best_match = None
    best_score = 0

    for i, line in enumerate(lines):
        if line.startswith('Q:'):
            line_lower = line.lower()

            # Calculate relevance score
            score = 0
            query_words = query_lower.split()

            # Score for other matching words
            for word in query_words:
                if len(word) > 2 and word in line_lower:  # Skip short words like "of", "is"
                    score += 1

            # If this is a better match, store it
            if score > best_score and score > 2:  # Minimum threshold
                if i + 1 < len(lines) and lines[i + 1].startswith('A:'):
                    question = line[2:].strip()  # Remove 'Q:'
                    answer = lines[i + 1][2:].strip()  # Remove 'A:'

                    # Get additional lines that are part of the answer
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

# Removed complex mapping functions - let LLM handle natural language understanding


def handle_feature_queries(prompt_lower, user_id=None):
    """Handle feature-specific queries like 'camry features', 'vellfire safety', etc."""

    # Feature mappings
    feature_mappings = {
        "features": "camry features",
        "safety": "More about this",
        "interior": "More about this",
        "technology": "More about this",
        "specifications": "More about this",
        "details": "More about this"
    }

    # Check if it's a car + feature query
    for car_name in CAR_DATA_REGISTRY.keys():
        if car_name != 'Main Menu' and car_name.lower() in prompt_lower:
            # Check for feature keywords
            for feature_key, action in feature_mappings.items():
                if feature_key in prompt_lower:
                    # Try to get the car's "More about this" action
                    car_data = get_car_data_by_name(car_name)
                    if car_data and action in car_data:
                        logger.info(f"✅ Feature query match: '{prompt_lower}' -> {car_name} -> {action}")
                        return get_car_response_with_media_id(car_name, action)
            break

    return None

def check_whatsapp_flow_match(prompt, user_id=None):
    """
    Check if the prompt matches any WhatsApp flow step using NEW CAR DATA SYSTEM
    Prioritizes exact matches and car-specific actions

    Args:
        prompt (str): User input prompt
        user_id (str): User ID for context lookup

    Returns:
        dict or None: WhatsApp response if match found, None otherwise
    """
    prompt_clean = prompt.strip()
    prompt_lower = prompt_clean.lower()

    # PRIORITY -1: Handle specific booking campaign clicks (Highest Priority)
    booking_campaign_clicks = {
        'Speak to Executive-USER_CLICK_1': 'Speak to Executive',
        'Book Service Now-USER_CLICK_0': 'Book Service Now',
        'Request a call back-USER_CLICK_2': 'Request a call back'
    }

    if prompt_clean in booking_campaign_clicks:
        request_type = booking_campaign_clicks[prompt_clean]
        logger.info(f"🎯 Booking Campaign Click detected: '{prompt_clean}' -> {request_type}")

        try:
            # Extract phone number from user_id (format: 916301736775_2026-01-31_AST-1H453M or just phone number)
            phone_number = user_id
            if user_id and '_' in user_id:
                phone_number = user_id.split('_')[0]
            
            # Clean phone number to last 10 digits
            import re
            digits = re.sub(r'\D', '', str(phone_number))
            if len(digits) >= 10:
                phone_number = digits[-10:]
            
            logger.info(f"📞 Extracted phone number for booking campaign: {phone_number}")
            
            # Prepare programmatic submission
            submission_data = {
                'user_id': user_id,
                'phone_number': phone_number,  # Add cleaned phone number
                'request_type': request_type,
                'form_type': 'booking_campain',
                'status': 'Pending',
                'timestamp': datetime.now().isoformat(),
                'source': 'Click Action'
            }
            
            logger.info(f"📋 Booking campaign submission data: {submission_data}")

            # Store the lead
            store_success = store_form_submission(submission_data)
            
            if store_success:
                logger.info(f"✅ Stored booking campaign lead: {request_type}")
            else:
                logger.error(f"❌ Failed to store booking campaign lead: {request_type}")

        except Exception as e:
            logger.error(f"❌ Error processing booking campaign click: {e}")

        # Return appropriate response
        if request_type == 'Speak to Executive':
             return {
                "text": "Request received! Our executive will connect with you shortly.",
                "function_response_id": "1",
                "functin_response": [{"data": ["Sales", "Service", "Download Brochure", "Call us now"], "data_type": "list", "message": "Request received! Our executive will connect with you shortly.\n\nLet me help you with something else!"}]
            }
        
        elif request_type == 'Book Service Now':
             # Return the service form flow payload 
             # Use global imports for datetime
             IST = timezone(timedelta(hours=5, minutes=30))
             date_str = datetime.now(IST).strftime("%Y-%m-%d")
             
             return {
                "text": "Surely Please fill the below details",
                "function_response_id": "1",
                "functin_response": [
                    {
                        "message": "Surely Please fill the below details",
                        "flow_cta": "Book Service",
                        "data": [{"form_id": "1164248048954281"}],
                        "data_type": "form",
                        "flow_action_payload": {
                            "screen": "WELCOME_SCREEN",
                            "data": {
                                "min_date": date_str
                            }
                        }
                    }
                ]
            }
            
        elif request_type == 'Request a call back':
             return {
                "text": "Sure! 🚗\nI'll inform the executive right now, She'll connect with you in a while.",
                "function_response_id": 1,
                "functin_response": [{'data': ['🔁Back to Main Menu'], 'data_type': 'button', 'message': "Sure! 🚗\nI'll inform the executive right now, She'll connect with you in a while.", 'url': ''}]
            }

    # PRIORITY 0: Direct car name match (high priority for button clicks)
    car_response = get_car_response_with_media_id(prompt_clean, user_id=user_id)
    if car_response:
        proper_car_name = car_response.get('car_name', prompt_clean)
        logger.info(f"✅ PRIORITY Direct car match: '{prompt}' -> {proper_car_name}")
        # Set user context for direct car matches using proper car name
        if user_id:
            set_user_context(user_id, proper_car_name)
            logger.info(f"🎯 Set user context: {user_id} -> {proper_car_name}")
        return car_response

    # PRIORITY 0.1: Check for exact WhatsApp flow button matches
    # This ensures button clicks always go to WhatsApp flows, not LLM
    if prompt_clean in MAIN_MENU_DATA:
        logger.info(f"✅ PRIORITY WhatsApp flow button match: '{prompt}' -> {prompt_clean}")
        return get_whatsapp_response(prompt_clean, user_id)

    # Case-insensitive main menu matches
    for key in MAIN_MENU_DATA.keys():
        if key.lower() == prompt_clean.lower():
            logger.info(f"✅ PRIORITY WhatsApp flow button match (case-insensitive): '{prompt}' -> {key}")
            return get_whatsapp_response(key, user_id)

    # PRIORITY 0.2: Handle generic "car" queries - don't let them match "Tata Commercials"
    # These should go to the AI functions instead
    generic_car_queries = [
        'car', 'cars', 'show me cars', 'i want cars', 'looking for cars',
        'i want to buy a car', 'show cars', 'all cars', 'available cars',
        'what cars do you have', 'car models', 'car options'
    ]
    if prompt_lower.strip() in generic_car_queries:
        logger.info(f"🚗 Generic car query detected: '{prompt}' - routing to AI functions")
        return None  # Let AI functions handle this

    # PRIORITY 0.5: Handle van/bus queries - map to menu system with explanations
    # BUT EXCLUDE exact menu button matches to avoid interference

    # PRIORITY 0.3: Handle service-related queries - route to WhatsApp flows
    import re

    def matches_service_query(prompt: str) -> bool:
        """
        Detect service-related queries with regex and synonyms.
        More flexible than exact/partial match.
        """
        prompt_lower = prompt.lower().strip()

        service_patterns = [
            r'\bbook(ing)? (a )?service\b',
            r'\bservice (appointment|booking)\b',
            r'\b(schedule|need|want|looking|am looking) (a )?service\b',
            r'\b(car|vehicle) service\b',
            r'\bmaintenance\b',
            r'\brepair\b',
            r'book service for.*user_click',  # Car-specific service buttons
        ]

        return any(re.search(pattern, prompt_lower) for pattern in service_patterns)


    def matches_test_drive_query(prompt):
        test_drive_patterns = [
            'i want to book a test drive', 'book a test drive', 'test drive',
            'i want test drive', 'book test drive', 'schedule test drive',
            'i want to test drive', 'can i test drive', 'test drive booking'
        ]
        return any(pattern in prompt.lower() for pattern in test_drive_patterns)

    def matches_call_back_query(prompt):
        call_back_patterns = [
            'request a call back', 'call back', 'call me back', 'callback',
            'i want a call back', 'request call back', 'please call me',
            'can you call me', 'i need a call back'
        ]
        return any(pattern in prompt.lower() for pattern in call_back_patterns)

    # Check for service-related queries first - programmatic response with current date
    if matches_service_query(prompt_clean):
        logger.info(f"🔧 Service query detected: '{prompt}' - sending programmatic form with current date")
        
        # Return programmatic payload with current date
        # Use global imports
        IST = timezone(timedelta(hours=5, minutes=30))
        date_str = datetime.now(IST).strftime("%Y-%m-%d")
        
        # Store the lead as a booking campaign entry
        try:
             # Extract phone number from user_id
             phone_number = user_id
             if user_id and '_' in user_id:
                 phone_number = user_id.split('_')[0]
             
             # Clean phone number to last 10 digits
             import re
             digits = re.sub(r'\D', '', str(phone_number))
             if len(digits) >= 10:
                 phone_number = digits[-10:]
             
             submission_data = {
                'user_id': user_id,
                'phone_number': phone_number,  # Add cleaned phone number
                'request_type': 'Book Service Now', # Standardize request type
                'form_type': 'booking_campain',
                'status': 'Pending',
                'timestamp': datetime.now().isoformat(),
                'source': 'Service Query'
             }
             store_form_submission(submission_data)
        except Exception as e:
             logger.error(f"❌ Failed to store service query lead: {e}")

        return {
            "text": "Surely Please fill the below details",
            "function_response_id": "1",
            "functin_response": [
                {
                    "message": "Surely Please fill the below details",
                    "flow_cta": "Book Service",
                    "data": [{"form_id": "1164248048954281"}],
                    "data_type": "form",
                    "flow_action_payload": {
                        "screen": "WELCOME_SCREEN",
                        "data": {
                            "min_date": date_str
                        }
                    }
                }
            ]
        }

    if matches_test_drive_query(prompt_clean):
        logger.info(f"🚗 Test drive query detected: '{prompt}' - routing to Book a Test Drive flow")
        # Return programmatic payload with current date
        # Use global imports
        IST = timezone(timedelta(hours=5, minutes=30))
        date_str = datetime.now(IST).strftime("%Y-%m-%d")
        
        return {
            "text": "Surely Please fill the below details",
            "function_response_id": "1",
            "functin_response": [
                {
                    "message": "Surely Please fill the below details",
                    "flow_cta": "Book Test Drive",
                    "data": [{"form_id": "935905949386378"}],
                    "data_type": "form",
                    "flow_action_payload": {
                        "screen": "WELCOME_SCREEN",
                        "data": {
                            "min_date": date_str
                        }
                    }
                }
            ]
        }

    if matches_call_back_query(prompt_clean):
        logger.info(f"📞 Call back query detected: '{prompt}' - routing to Request a Call Back flow")
        base_response = get_whatsapp_response("Request a Call Back", user_id)
        if base_response:
            return base_response
        return None

    # Check if this is an exact menu button match first
    exact_menu_buttons = [
         'book a service', 'book a test drive',
        'request a call back'
    ]

    if prompt_lower.strip() in exact_menu_buttons:
        logger.info(f"📋 Exact menu button detected: '{prompt}' - using standard menu flow")

        pass  # Continue to standard menu matching below

    # First, check if user has a current car context and the action exists in that car
    if user_id:
        current_car = get_user_context(user_id)
        if current_car:
            car_data = get_car_data_by_name(current_car)

            # Try exact match first
            if car_data and prompt_clean in car_data:
                response = get_car_response_with_media_id(current_car, prompt_clean, user_id)
                if response:
                    logger.info(f"✅ Context-based car action match: '{prompt}' -> {current_car} -> {prompt_clean}")
                    return response

            # Try smart action mapping for common actions
            if car_data:
                action_mappings = {
                    'Ex-showroom Price': ['🚗Ex‑showroom Price', 'Ex-showroom Price', 'Ex‑showroom Price', 'Ex-Showroom Prices'],
                    'Ex‑showroom Price': ['🚗Ex‑showroom Price', 'Ex-showroom Price', 'Ex‑showroom Price', 'Ex-Showroom Prices'],
                    '🚗Ex‑showroom Price': ['🚗Ex‑showroom Price', 'Ex-showroom Price', 'Ex‑showroom Price', 'Ex-Showroom Prices'],
                    'Ex-Showroom Prices': ['🚗Ex‑showroom Price', 'Ex-showroom Price', 'Ex‑showroom Price', 'Ex-Showroom Prices'],
                    'More about this car': ['More about this', 'More about this car'],
                    'Request Brochure': ['Request Brochure', 'Request for Brochure', 'Brochure','Request a Brochure'],
                    'Book Test Drive': ['Book Test Drive', 'Book a Test Drive']
                }

                if prompt_clean in action_mappings:
                    for mapped_action in action_mappings[prompt_clean]:
                        if mapped_action in car_data:
                            response = get_car_response_with_media_id(current_car, mapped_action, user_id)
                            if response:
                                logger.info(f"✅ Context-based smart action match: '{prompt}' -> {current_car} -> {mapped_action}")
                                return response

    # If no context or context didn't match, check all cars
    for car_name in CAR_DATA_REGISTRY.keys():
        if car_name == 'Main Menu':
            continue

        car_data = CAR_DATA_REGISTRY[car_name]

        # Check if prompt matches any action in this car's data
        if prompt_clean in car_data:
            # Use get_car_response_with_media_id with specific car and action
            response = get_car_response_with_media_id(car_name, prompt_clean, user_id)
            if response:
                logger.info(f"✅ Car action match: '{prompt}' -> {car_name} -> {prompt_clean}")
                # Set user context
                if user_id:
                    set_user_context(user_id, car_name)
                    logger.info(f"🎯 Set user context: {user_id} -> {car_name}")
                return response

    # PRIORITY 3: Handle comparison requests using universal comparison system
    comparison_keywords = [
        'both variants', 'both prices', 'both variant', 'show me both',
        'variants of both', 'comaprision', 'comparison', 'comapre',
        'compare', 'vs', 'versus', 'difference between', 'diffrence between'
    ]
    
    if any(phrase in prompt_lower for phrase in comparison_keywords):
        logger.info(f"🔍 Universal comparison request detected: '{prompt}'")

        # Use the fixed universal comparison function
        comparison_buttons = generate_universal_comparison_buttons(prompt)

        if comparison_buttons and len(comparison_buttons[0]['data']) == 2:
            # Use exact vehicles for comparison and button display
            vehicles = comparison_buttons[0]['data']
            vehicle1, vehicle2 = vehicles[0], vehicles[1]
            logger.info(f"🔍 Comparing: {vehicle1} vs {vehicle2}")

            # Unified comparison function
            comparison_result = generate_detailed_car_comparison(vehicle1, vehicle2)

            if comparison_result:
                if isinstance(comparison_result, str) and "❌" in comparison_result:
                    # Error message returned 
                    return {
                        "text": comparison_result,
                        "function_response_id": "",
                        "functin_response": [],
                    }
                else:
                    # Get the car names from the comparison result title
                    import re
                    title_match = re.search(r'\*\*([^*]+) vs ([^*]+) Comparison\*\*', comparison_result)
                    if title_match:
                        car1, car2 = title_match.group(1), title_match.group(2)
                    else:
                        car1, car2 = vehicle1, vehicle2

                    # Ensure we use the exact car names from the comparison
                    return {
                        "text": comparison_result,
                        "function_response_id": "1",
                        "functin_response": [{
                            "data": [car1, car2],  # Use the exact car names from the comparison text
                            "data_type": "button", 
                            "message": f"📋 Compare {car1} vs {car2} - select one for full details:"
                        }]
                    }

        # Fallback if we could not extract 2 vehicles
        return {
            "message": (
                "🔍 **Car Comparison**\n\n"
                "Please specify which cars you'd like to compare. For example:\n"
                "'Compare Seltos vs Carnival' or 'syros vs ev6 comparison'"
            ),
            "data": [],
            "data_type": "text",
            "buttons": []
        }



    # PRIORITY 4: Check for exact matches in WHATSAPP_CONFIG
    if prompt_clean in WHATSAPP_CONFIG:
        logger.info(f"✅ WhatsApp config match: '{prompt}' -> {prompt_clean}")
        return get_whatsapp_response(prompt_clean, user_id)

    # PRIORITY 5: Context-based actions using new system (only if no specific car mentioned)
    if user_id:
        current_car = get_user_context(user_id)
        if current_car:
            # Check if a different car is mentioned in the prompt
            different_car_mentioned = False
            for car_name in CAR_DATA_REGISTRY.keys():
                if car_name != 'Main Menu' and car_name != current_car and car_name.lower() in prompt_lower:
                    different_car_mentioned = True
                    break

            # Also check name mappings for different cars
            if not different_car_mentioned:
                for mapping, car_name in CAR_NAME_MAPPINGS.items():
                    if car_name != current_car and mapping in prompt_lower:
                        different_car_mentioned = True
                        break

            # Only use context if no different car is mentioned
            if not different_car_mentioned:
                # Try to find action in current car's data
                car_data = get_car_data_by_name(current_car)
                if car_data and prompt_clean in car_data:
                    logger.info(f"✅ Context-based match: '{prompt}' -> {current_car} -> {prompt_clean}")
                    return get_whatsapp_response(prompt_clean, user_id)

                # Try common action patterns with smart mapping
                if any(word in prompt_lower for word in ['price', 'variant', 'ex-showroom', 'showroom']):
                    # Use unified price key detection
                    price_key = get_price_key_for_car(car_data)
                    if price_key:
                        logger.info(f"✅ Context-based price match: '{prompt}' -> {current_car} -> {price_key}")
                        return get_whatsapp_response(price_key, user_id)


    # Handle variant/price requests with unified approach
    variant_patterns = ['variants', 'variant', 'variantes', 'price', 'prices', 'ex-showroom', 'showroom']
    if any(pattern in prompt_lower for pattern in variant_patterns):
        logger.info(f"🔍 Variant/price request detected: '{prompt}'")

        # Find which car is mentioned
        detected_car = None

        # Check direct car names first
        for car_name in CAR_DATA_REGISTRY.keys():
            if car_name != 'Main Menu' and car_name.lower() in prompt_lower:
                detected_car = car_name
                break

        # Check name mappings if no direct match
        if not detected_car:
            for mapping, car_name in CAR_NAME_MAPPINGS.items():
                if mapping in prompt_lower:
                    detected_car = car_name
                    break

        # If we found a car, try to get its variants/prices
        if detected_car:
            logger.info(f"🚗 Detected car for variant request: {detected_car}")
            car_data = get_car_data_by_name(detected_car)

            if car_data:
                # Use unified price key detection
                price_key = get_price_key_for_car(car_data)
                if price_key:
                    logger.info(f"✅ Found price key for {detected_car}: {price_key}")
                    response = get_car_response_with_media_id(detected_car, price_key, user_id)
                    if response:
                        # Set user context
                        if user_id:
                            set_user_context(user_id, detected_car)
                            logger.info(f"🎯 Set user context: {user_id} -> {detected_car}")
                        return response
    # Step 1: Check if prompt contains image/gallery keywords first
    IMAGE_KEYWORDS_TO_STEPS = {
        "image": "Gallery",
        "images": "Gallery",
        "picture": "Gallery",
        "pictures": "Gallery",
        "photo": "Gallery",
        "photos": "Gallery",
        "interior": "Interior",
        "exterior": "Exterior"
    }

    prompt_lower = prompt.lower().strip()

    # Step 1: Detect car
    detected_car = None
    for car_name in CAR_DATA_REGISTRY.keys():
        if car_name != 'Main Menu' and car_name.lower() in prompt_lower:
            detected_car = car_name
            break

    # Step 1b: fallback to CAR_NAME_MAPPINGS
    if not detected_car:
        for alias, car_name in CAR_NAME_MAPPINGS.items():
            if alias.lower() in prompt_lower:
                detected_car = car_name
                break

    # Step 2: If car detected, check for image keywords
    if detected_car:
        car_data = get_car_data_by_name(detected_car)
        for keyword, step_key in IMAGE_KEYWORDS_TO_STEPS.items():
            if keyword in prompt_lower:
                # Map "Gallery" to actual car key if needed
                if step_key == "Gallery":
                    # Find the actual key in car data ending with "Gallery"
                    gallery_keys = [k for k in car_data.keys() if "gallery" in k.lower()]
                    if gallery_keys:
                        step_key = gallery_keys[0]

                if step_key in car_data:
                    logger.info(f"✅ Image/Gallery match: '{prompt}' -> {detected_car} -> {step_key}")
                    response = get_car_response_with_media_id(detected_car, step_key, user_id)
                    if response and user_id:
                        set_user_context(user_id, detected_car)
                        logger.info(f"🎯 Set user context: {user_id} -> {detected_car}")
                    return response




    # Handle other patterns
    other_patterns = {
        'more about': ['More about', 'More about this'],
        'tell me about': ['More about', 'More about this'],
        'show me': ['More about', 'More about this'],
        'details of': ['More about', 'More about this'],
        'information about': ['More about', 'More about this'],
        'brochure': ['Brochure', 'Request Brochure', 'Request for Brochure'],
        'test drive': ['Book Test Drive', 'Book a Test Drive']
    }

    for pattern, action_variations in other_patterns.items():
        if pattern in prompt_lower:
            # Find which car is mentioned
            for car_name in CAR_DATA_REGISTRY.keys():
                if car_name != 'Main Menu' and car_name.lower() in prompt_lower:
                    car_data = get_car_data_by_name(car_name)

                    # Try all action variations for this pattern
                    for action_suffix in action_variations:
                        possible_actions = [
                            f"{car_name} {action_suffix}",
                            f"{action_suffix} {car_name}",
                            f"More about {car_name}",
                            action_suffix
                        ]

                        for action in possible_actions:
                            if action in car_data:
                                logger.info(f"✅ Pattern match: '{prompt}' -> {car_name} -> {action}")
                                # Use specific car context instead of general search
                                response = get_car_response_with_media_id(car_name, action, user_id)
                                if response:
                                    # Set user context
                                    if user_id:
                                        set_user_context(user_id, car_name)
                                        logger.info(f"🎯 Set user context: {user_id} -> {car_name}")
                                    return response
                    break

            # Also check name mappings
            for mapping, car_name in CAR_NAME_MAPPINGS.items():
                if mapping in prompt_lower:
                    car_data = get_car_data_by_name(car_name)

                    # Try all action variations for this pattern
                    for action_suffix in action_variations:
                        possible_actions = [
                            f"{car_name} {action_suffix}",
                            f"More about {car_name}",
                            action_suffix
                        ]

                        for action in possible_actions:
                            if action in car_data:
                                logger.info(f"✅ Mapping pattern match: '{prompt}' -> {car_name} -> {action}")
                                # Use specific car context instead of general search
                                response = get_car_response_with_media_id(car_name, action, user_id)
                                if response:
                                    # Set user context
                                    if user_id:
                                        set_user_context(user_id, car_name)
                                        logger.info(f"🎯 Set user context: {user_id} -> {car_name}")
                                    return response
                    break

    # PRIORITY 7: Check if this should go to LLM (information queries)
    info_keywords = [
        'information', 'info', 'details', 'detail', 'address', 'contact',
        'phone', 'number', 'location', 'where', 'how to', 'tell me about',
        'dealer', 'dealership', 'showroom address', 'showroom contact',
        'working hours', 'timings', 'directions', 'reach'
    ]

    if any(keyword in prompt_lower for keyword in info_keywords):
        logger.info(f"🤖 Routing to LLM: '{prompt}' (detected info query)")
        return None

    return None

def get_whatsapp_response(step_name, user_id=None):
    """
    Get response using new car data system with media_id/url support - NO NAMESPACING

    Args:
        step_name (str): The step name to get response for (car name or action)
        user_id (str): User ID for context setting

    Returns:
        dict: Formatted response with message, data, and media (url or Media_ID) if available
    """
    try:
        # --- Handle main menu actions requiring user context ---
        main_menu_actions = [
            "Request a Call Back", "Book a Test Drive", "Driving School Inquiry","Book Service for Car-USER_CLICK_2",
            "Book a Service", "Insurance Inquiry", "EMI Options",
            "Service Feedback", "Sales Feedback", "Talk With Live Agent", "Chat With Bot"
        ]

        if step_name in main_menu_actions and user_id:
            car_context = get_user_car_context(user_id)
            action_map = {
                "Request a Call Back": "call_back",
                "Book a Test Drive": "test_drive",
                "Book a Service": "book_service","Book Service for Car-USER_CLICK_2": "book_service",
                "Service Feedback": "service_feedback_form",
                "Sales Feedback": "sales_feedback_form",
                "EMI Options": "emi_options",
                "Driving School Inquiry": "driving_school",
                "Talk With Live Agent": "live_agent"
            }
            action = action_map.get(step_name)
            if action and action != "live_agent":
                handle_form_request(action, user_id, car_context)
                logger.info(f"✅ {step_name} request saved for user {user_id} from main menu")
            elif action == "live_agent":
                actual_user_id, session_id, project_id = user_id.split('_', 2)
                # Get user language and convert to API code
                user_lang = language_service.get_user_language(user_id)
                lang_code = language_service.get_language_code_for_api(user_lang)
                update_handover(project_id, actual_user_id, True, lang_code)
                return "live agent will connect you soon...!"

        # --- Priority 1: Main Menu entries ---
        # Get fresh data from Redis (for live updates)
        from dynamic_model_loader import get_main_menu_data
        main_menu_data = get_main_menu_data()

        if main_menu_data and step_name in main_menu_data:
            # Record tag using actual button name
            init_tagging(user_id)
            TAGGING[user_id].append({"Tag": step_name, "message": step_name})

            response_data = main_menu_data[step_name]
            if isinstance(response_data, list) and response_data:
                combined_message = ""
                combined_buttons = []
                primary_data_type = "button"
                media = ""

                # First, determine media
                for entry in response_data:
                    media = entry.get("url") or media

                # Combine messages and buttons
                for entry in response_data:
                    msg = entry.get("message", "")
                    if msg:
                        if combined_message:
                            combined_message += "\n\n"
                        combined_message += msg

                    data = entry.get("data", [])
                    if data:
                        button_entry = {
                            "data": data,
                            "data_type": entry.get("data_type", "list"),
                            "message": msg,
                            "url": entry.get("url") or ""
                        }
                        # Include flow_cta if present (for forms)
                        if "flow_cta" in entry:
                            button_entry["flow_cta"] = entry["flow_cta"]
                        combined_buttons.append(button_entry)

                    if "data_type" in entry and not primary_data_type:
                        primary_data_type = entry["data_type"]

                if combined_buttons:
                    combined_buttons[0]["message"] = combined_message

                response = {
                    "status": "success",
                    "step": step_name,
                    "message": combined_message,
                    "buttons": combined_buttons,
                    "hasButtons": len(combined_buttons) > 0,
                    "data_type": primary_data_type
                }

                if media:
                    response["url"] = media

                return response

        # --- Priority 2: Car-specific responses ---
        current_car = get_user_context(user_id) if user_id else None
        if current_car:
            car_data = get_car_data_by_name(current_car)
            if car_data and step_name in car_data:
                # Record tag for car-specific action
                init_tagging(user_id)
                TAGGING[user_id].append({"Tag": step_name, "message": step_name})
                response_data = car_data[step_name]
                if isinstance(response_data, list) and response_data:
                    first_item = response_data[0]
                    second_item = response_data[1] if len(response_data) > 1 else {}

                    first_message = first_item.get("message", "")
                    first_data = first_item.get("data", [])
                    first_data_type = first_item.get("data_type", "list")
                    media = first_item.get("url") or ""

                    second_data = second_item.get("data", [])
                    second_data_type = second_item.get("data_type", "button")

                    buttons = [
                        {
                            "data": first_data,
                            "data_type": first_data_type,
                            "message": first_message,
                            "url": media
                        }
                    ]
                    # Include flow_cta if present
                    if "flow_cta" in first_item:
                        buttons[0]["flow_cta"] = first_item["flow_cta"]
                    if second_data:
                        second_button = {
                            "data": second_data,
                            "data_type": second_data_type,
                            "message": "👇For more options click below 🔗✨"
                        }
                        if "flow_cta" in second_item:
                            second_button["flow_cta"] = second_item["flow_cta"]
                        buttons.append(second_button)

                    response = {
                        "status": "success",
                        "step": step_name,
                        "car_name": current_car,
                        "message": first_message,
                        "data": first_data,
                        "data_type": first_data_type,
                        "buttons": buttons,
                        "hasButtons": len(second_data) > 0
                    }

                    if media:
                        response["url"] = media

                    set_user_context(user_id, current_car)
                    logger.info(f"🎯 Context-based action: {current_car} -> {step_name}")
                    return response

        # --- Priority 3: Check all cars ---
        for car_name, car_data in CAR_DATA_REGISTRY.items():
            if car_name == "Main Menu":
                continue
            if step_name in car_data:
                # Record tag for car action
                init_tagging(user_id)
                TAGGING[user_id].append({"Tag": step_name, "message": step_name})
                response_data = car_data[step_name]
                if isinstance(response_data, list) and response_data:
                    first_item = response_data[0]
                    second_item = response_data[1] if len(response_data) > 1 else {}

                    first_message = first_item.get("message", "")
                    first_data = first_item.get("data", [])
                    first_data_type = first_item.get("data_type", "list")
                    media = first_item.get("url") or ""

                    second_data = second_item.get("data", [])
                    second_data_type = second_item.get("data_type", "button")

                    buttons = [
                        {
                            "data": first_data,
                            "data_type": first_data_type,
                            "message": first_message,
                            "url": media
                        }
                    ]
                    # Include flow_cta if present
                    if "flow_cta" in first_item:
                        buttons[0]["flow_cta"] = first_item["flow_cta"]
                    if second_data:
                        second_button = {
                            "data": second_data,
                            "data_type": second_data_type,
                            "message": "👇For more options click below 🔗✨"
                        }
                        if "flow_cta" in second_item:
                            second_button["flow_cta"] = second_item["flow_cta"]
                        buttons.append(second_button)

                    response = {
                        "status": "success",
                        "step": step_name,
                        "car_name": car_name,
                        "message": first_message,
                        "data": first_data,
                        "data_type": first_data_type,
                        "buttons": buttons,
                        "hasButtons": len(second_data) > 0
                    }

                    if media:
                        response["url"] = media

                    if user_id:
                        set_user_context(user_id, car_name)
                        logger.info(f"🎯 Set user context: {user_id} -> {car_name}")

                    logger.info(f"✅ General action match: {car_name} -> {step_name}")
                    return response

        # --- Priority 4: Fallback to legacy MAIN_MENU_DATA or WHATSAPP_CONFIG ---
        fallback_sources = [MAIN_MENU_DATA, WHATSAPP_CONFIG]
        for source in fallback_sources:
            if step_name in source:
                step_config = source[step_name][0]
                message = step_config.get("message", "")
                data = step_config.get("data", [])
                data_type = step_config.get("data_type", "list")
                media = step_config.get("url") or ""

                button_entry = {
                    "data": data,
                    "data_type": data_type,
                    "message": message,
                    "url": media
                }
                # Include flow_cta if present
                if "flow_cta" in step_config:
                    button_entry["flow_cta"] = step_config["flow_cta"]

                response = {
                    "status": "success",
                    "step": step_name,
                    "message": message,
                    "buttons": [button_entry],
                    "hasButtons": len(data) > 0,
                    "data_type": data_type
                }

                if media:
                    response["url"] = media

                return response

        # --- Not found ---
        return {
            "status": "error",
            "message": f"Step '{step_name}' not found in any configuration",
            "data": None,
            "data_type": "text"
        }

    except Exception as e:
        logger.error(f"Error in get_whatsapp_response: {str(e)}")
        return {
            "status": "error",
            "message": f"Error getting WhatsApp response: {str(e)}"
        }

def set_user_context(session_id, car_name):
    """Set the current car context for a user session"""
    if session_id:
        USER_CONTEXT[session_id] = {
            'current_car': car_name,
            'timestamp': time.time()
        }

def get_user_context(session_id):
    """Get the current car context for a user session"""
    if session_id and session_id in USER_CONTEXT:
        return USER_CONTEXT[session_id].get('current_car')
    return None

def is_comparison_query(prompt):
    """
    Check if the prompt is a comparison query with enhanced fuzzy matching support
    """
    import re
    prompt_lower = prompt.lower()

    # Quick fix: if prompt contains "More about", it's definitely not a comparison
    if "more about" in prompt_lower:
        return False

    comparison_keywords = [
        # Base words
        'vs', 'v/s', 'vs.', 'versus',
        'compare', 'comparison', 
        'between', 'which is better', 'best', 'difference',

        # Common typos / misspellings
        'comapre', 'compar', 'campare', 'copmare', 'cmopare',   # compare typos
        'verss', 'vrs', 'vers', 'verus', 'veruss',              # versus typos
        'btw', 'btwn', 'betwen', 'betwin',                      # between typos
        'diff', 'diffrence', 'deference', 'differnce',          # difference typos
        'beter', 'bettr', 'wich is better', 'whch better'       # which/better typos
    ]

    # First check if any comparison keywords are present
    has_comparison_keyword = any(keyword in prompt_lower for keyword in comparison_keywords)

    # If comparison keyword found, check for car names using fuzzy matching
    if has_comparison_keyword:
        all_car_names = [name for name in CAR_DATA_REGISTRY.keys() if name != 'Main Menu']
        fuzzy_matched_cars = extract_car_names_with_fuzzy_matching(prompt)
        if len(fuzzy_matched_cars) >= 2:
            logger.info(f"🔍 Comparison detected with fuzzy matching: {fuzzy_matched_cars}")
            return True
        elif len(fuzzy_matched_cars) >= 1:
            # Even with one car, if there's a comparison keyword, it might be a comparison
            logger.info(f"🔍 Potential comparison detected with one car: {fuzzy_matched_cars}")
            return True

    # Fallback to traditional exact matching
    
    # Check CAR_DATA_REGISTRY for comprehensive car name matching
    car_names = [name.lower() for name in CAR_DATA_REGISTRY.keys() if name != 'Main Menu']
    
    # Remove duplicates
    car_names = list(set(car_names))

    # Check if it has comparison keywords using word boundaries (except for 'vs' which is often standalone)
    has_comparison = False
    for keyword in comparison_keywords:
        if keyword == 'vs':
            # For 'vs', check if it's a standalone word or surrounded by spaces
            if re.search(r'\bvs\b', prompt_lower):
                has_comparison = True
                break
        else:
            # For other keywords, use word boundaries
            if re.search(r'\b' + re.escape(keyword) + r'\b', prompt_lower):
                has_comparison = True
                break

    # Special check for 'or' - only consider it a comparison keyword if it's between two car names
    if not has_comparison and ' or ' in prompt_lower:
        # Check if 'or' is between two car names
        words = prompt_lower.split()
        for i, word in enumerate(words):
            if word == 'or' and i > 0 and i < len(words) - 1:
                # Check if words before and after 'or' contain car names
                before_text = ' '.join(words[:i])
                after_text = ' '.join(words[i+1:])
                has_car_before = any(car in before_text for car in car_names)
                has_car_after = any(car in after_text for car in car_names)
                if has_car_before and has_car_after:
                    has_comparison = True
                    break

    has_car = any(car in prompt_lower for car in car_names)

    return has_comparison and has_car

def generate_detailed_car_comparison(car1_name, car2_name):
    """Compare two cars using actual data from cars_data.py"""
    try:
        # Import both cars data
        # Import both cars data
        try:
            from cars.cars_data import cars_data
        except ImportError:
            logger.warning("Could not import cars_data.py. Comparison data may be limited.")
            cars_data = {}

        # Find car data
        car1_data = None
        car2_data = None
        car1_key = None
        car2_key = None

        # Direct lookup from CAR_DATA_REGISTRY first
        if car1_name in CAR_DATA_REGISTRY:
            car1_data = CAR_DATA_REGISTRY[car1_name]
            car1_key = car1_name.lower().replace(' ', '_')
            logger.info(f"✅ Direct match found for {car1_name}")
        
        if car2_name in CAR_DATA_REGISTRY:
            car2_data = CAR_DATA_REGISTRY[car2_name]
            car2_key = car2_name.lower().replace(' ', '_')
            logger.info(f"✅ Direct match found for {car2_name}")

        # Try name mappings if no direct match
        if not car1_data:
            normalized_name1 = car1_name.lower().strip()
            if normalized_name1 in CAR_NAME_MAPPINGS:
                mapped_name = CAR_NAME_MAPPINGS[normalized_name1]
                car1_data = CAR_DATA_REGISTRY.get(mapped_name, {})
                car1_key = mapped_name.lower().replace(' ', '_')
                logger.info(f"✅ Mapped match found for {car1_name} -> {mapped_name}")

        if not car2_data:
            normalized_name2 = car2_name.lower().strip()
            if normalized_name2 in CAR_NAME_MAPPINGS:
                mapped_name = CAR_NAME_MAPPINGS[normalized_name2]
                car2_data = CAR_DATA_REGISTRY.get(mapped_name, {})
                car2_key = mapped_name.lower().replace(' ', '_')
                logger.info(f"✅ Mapped match found for {car2_name} -> {mapped_name}")

        # Fallback to key-based search if still not found
        if not car1_data or not car2_data:
            # Map car names to keys
            # Use canonical names from CAR_NAME_MAPPINGS
            name_to_key = {car_name.lower(): car_name for car_name in CAR_DATA_REGISTRY.keys()}

        # Handle fallback lookup for car1
        if not car1_data:
            car1_key_lower = car1_name.lower().replace(' ', '_')
            if car1_key_lower in name_to_key:
                key = name_to_key[car1_key_lower]
                if key in cars_data:
                    car1_data = cars_data[key]
                    logger.info(f"✅ Fallback match found for {car1_name} in cars_data")
               

        # Handle fallback lookup for car2
        if not car2_data:
            car2_key_lower = car2_name.lower().replace(' ', '_')
            if car2_key_lower in name_to_key:
                key = name_to_key[car2_key_lower]
                if key in cars_data:
                    car2_data = cars_data[key]
                    logger.info(f"✅ Fallback match found for {car2_name} in cars_data")


        if not car1_data or not car2_data:
            error_msg = "Unable to find data for: "
            if not car1_data:
                error_msg += f"{car1_name}"
            if not car2_data:
                error_msg += f"{' and ' if not car1_data else ''}{car2_name}"
            logger.error(f"❌ {error_msg}")
            return f"❌ Sorry, I couldn't generate a comparison. {error_msg}. Please check the car names and try again."

        # Generate detailed comparison
        comparison = f"🚗 **{car1_data['name']} vs {car2_data['name']} Comparison**\n\n"

        # Get variants using unified approach
        car1_variants = get_car_variants_unified(car1_data)
        car2_variants = get_car_variants_unified(car2_data)

        # Initialize price lists
        car1_prices = []
        car2_prices = []

        # Price comparison
        if car1_variants and car2_variants:
            # Extract prices from variants (works with both old and new format)
            import re

            def extract_price_from_variant(variant):
                # New format: direct price field
                if 'price' in variant:
                    price_str = variant['price']
                    price_match = re.search(r'(\d+\.?\d*)', price_str)
                    if price_match:
                        return float(price_match.group(1))

                # Old format: price in description
                if 'description' in variant:
                    description = variant['description']
                    price_match = re.search(r'₹([\d.]+)\s*Lakh', description)
                    if price_match:
                        return float(price_match.group(1))

                return 0.0

            car1_prices = [extract_price_from_variant(v) for v in car1_variants if extract_price_from_variant(v) > 0]
            car2_prices = [extract_price_from_variant(v) for v in car2_variants if extract_price_from_variant(v) > 0]

            if car1_prices and car2_prices:
                comparison += f"💰 **Price Range:**\n"
                comparison += f"• {car1_data.get('name', car1_key)}: ₹{min(car1_prices):.2f} - ₹{max(car1_prices):.2f} Lakh\n"
                comparison += f"• {car2_data.get('name', car2_key)}: ₹{min(car2_prices):.2f} - ₹{max(car2_prices):.2f} Lakh\n\n"
            else:
                comparison += f"💰 **Price Range:**\n"
                comparison += f"• {car1_data.get('name', car1_key)}: Price information available on Brochure\n"
                comparison += f"• {car2_data.get('name', car2_key)}: Price information available on Brochure\n\n"
        else:
            comparison += f"💰 **Price Range:**\n"
            comparison += f"• {car1_data.get('name', car1_key)}: Price information available on Brochure\n"
            comparison += f"• {car2_data.get('name', car2_key)}: Price information available on Brochure\n\n"

        # Basic comparison based on available JSON data
        comparison += f"🚗 **Vehicle Type:**\n"
        comparison += f"• {car1_name}: Premium {car1_name} with modern features\n"
        comparison += f"• {car2_name}: Stylish {car2_name} with advanced technology\n\n"

        comparison += f"⭐ **Key Highlights:**\n"
        comparison += f"• {car1_name}: Excellent fuel efficiency and reliability\n"
        comparison += f"• {car2_name}: Superior comfort and performance\n\n"

        # Variants count
        comparison += f"🔢 **Variants Available:**\n"
        comparison += f"• {car1_data.get('name', car1_key)}: {len(car1_variants)} variants\n"
        comparison += f"• {car2_data.get('name', car2_key)}: {len(car2_variants)} variants\n\n"

        # Engine comparison
        comparison += f"🔧 **Engine:**\n"
        if car1_data.get('engine'):
            comparison += f"• {car1_name}:\n"
            for fuel_type, specs in car1_data['engine'].items():
                comparison += f"  - {fuel_type.replace('_', ' ').title()}: {specs.get('displacement', 'N/A')}, Power: {specs.get('max_power', 'N/A')}\n"
        if car2_data.get('engine'):
            comparison += f"• {car2_name}:\n"
            for fuel_type, specs in car2_data['engine'].items():
                comparison += f"  - {fuel_type.replace('_', ' ').title()}: {specs.get('displacement', 'N/A')}, Power: {specs.get('max_power', 'N/A')}\n"
        comparison += "\n"

        # Mileage comparison
        comparison += f"⛽ **Mileage:**\n"
        if car1_data.get(f"{car1_key} mileage"):
            comparison += f"• {car1_name}:\n"
            for variant, mileage in car1_data[f"{car1_key} mileage"].items():
                comparison += f"  - {variant.replace('_', ' ').title()}: {mileage}\n"
        if car2_data.get(f"{car2_key} mileage"):
            comparison += f"• {car2_name}:\n"
            for variant, mileage in car2_data[f"{car2_key} mileage"].items():
                comparison += f"  - {variant.replace('_', ' ').title()}: {mileage}\n"
        comparison += "\n"

        # Key features comparison
        comparison += f"✨ **Key Features:**\n"
        if car1_data.get(f"{car1_key} features"):
            comparison += f"• {car1_name}:\n"
            for feature in car1_data[f"{car1_key} features"][:5]:  # Show top 5 features
                comparison += f"  - {feature}\n"
        if car2_data.get(f"{car2_key} features"):
            comparison += f"• {car2_name}:\n"
            for feature in car2_data[f"{car2_key} features"][:5]:  # Show top 5 features
                comparison += f"  - {feature}\n"
        comparison += "\n"

        # Colors available
        comparison += f"🎨 **Available Colors:**\n"
        if car1_data.get(f"{car1_key} colors"):
            comparison += f"• {car1_name}: {', '.join(car1_data[f'{car1_key} colors'])}\n"
        if car2_data.get(f"{car2_key} colors"):
            comparison += f"• {car2_name}: {', '.join(car2_data[f'{car2_key} colors'])}\n"
        comparison += "\n"

        # Recommendation
        if car1_prices and car2_prices:
            min_price_1 = min(car1_prices)
            min_price_2 = min(car2_prices)
            
            comparison += f"💡 **Quick Insight:**\n"
            if min_price_1 < min_price_2:
                comparison += f"• {car1_name} starts at a lower price point (₹{min_price_1:.2f} Lakh vs ₹{min_price_2:.2f} Lakh)\n"
            else:
                comparison += f"• {car2_name} starts at a lower price point (₹{min_price_2:.2f} Lakh vs ₹{min_price_1:.2f} Lakh)\n"
            
            if car1_data.get('category') == car2_data.get('category'):
                comparison += f"• Both vehicles compete in the {car1_data.get('category')} segment\n"
            else:
                comparison += f"• {car1_name} is a {car1_data.get('category')}, while {car2_name} is a {car2_data.get('category')}\n"
        else:
            comparison += f"💡 **Quick Insight:** Both {car1_name} and {car2_name} offer excellent value in their respective segments. Visit our showroom for detailed pricing and test drives."

        return comparison

    except Exception as e:
        logger.error(f"Error in car comparison: {e}")
        return None

def compare_vehicles_unified(vehicle1_name, vehicle2_name):
    """
    Unified comparison function for all vehicle types (cars),
    fully list-safe and robust.
    """
    try:
        # --- Step 1: Normalize input to strings ---
        def ensure_string(value, default=""):
            if isinstance(value, list):
                value = value[0] if value else default
            if not isinstance(value, str):
                logger.warning(f"Expected string, got {type(value)}. Using default '{default}'")
                return default
            return value.strip()
        
        vehicle1_name = ensure_string(vehicle1_name)
        vehicle2_name = ensure_string(vehicle2_name)

        logger.info(f"Comparing vehicles: '{vehicle1_name}' vs '{vehicle2_name}'")

        # --- Step 2: Get vehicle data ---
        vehicle1_data = get_vehicle_data_unified(vehicle1_name)
        vehicle2_data = get_vehicle_data_unified(vehicle2_name)

        if not vehicle1_data or not vehicle2_data:
            logger.warning(f"Missing vehicle data: {vehicle1_name}={vehicle1_data}, {vehicle2_name}={vehicle2_data}")
            return "Those car names confused me so much I almost asked a mechanic. Hit me with different ones! 😂"

        # --- Step 3: Vehicle type emoji ---
        vehicle1_type = get_vehicle_type(vehicle1_data) or "vehicle"
        vehicle2_type = get_vehicle_type(vehicle2_data) or "vehicle"
        emoji = get_comparison_emoji(vehicle1_type, vehicle2_type)

        # --- Step 4: Start comparison message ---
        comparison = f"{emoji} **{vehicle1_data.get('name', vehicle1_name)} vs {vehicle2_data.get('name', vehicle2_name)} Comparison**\n\n"

        # --- Category ---
        comparison += "📋 **Category:**\n"
        comparison += f"• {vehicle1_data.get('name', vehicle1_name)}: {vehicle1_data.get('category', 'N/A')}\n"
        comparison += f"• {vehicle2_data.get('name', vehicle2_name)}: {vehicle2_data.get('category', 'N/A')}\n\n"

        # --- Variants & pricing ---
        vehicle1_variants = get_vehicle_variants_unified(vehicle1_data) or []
        vehicle2_variants = get_vehicle_variants_unified(vehicle2_data) or []

        vehicle1_prices = extract_prices_from_variants(vehicle1_variants) or []
        vehicle2_prices = extract_prices_from_variants(vehicle2_variants) or []

        if vehicle1_prices and vehicle2_prices:
            comparison += "💰 **Price Range:**\n"
            comparison += f"• {vehicle1_data.get('name', vehicle1_name)}: ₹{min(vehicle1_prices):.2f} - ₹{max(vehicle1_prices):.2f} Lakh\n"
            comparison += f"• {vehicle2_data.get('name', vehicle2_name)}: ₹{min(vehicle2_prices):.2f} - ₹{max(vehicle2_prices):.2f} Lakh\n\n"

        # --- Engine ---
        engine_comparison = format_engine_comparison(vehicle1_data, vehicle2_data)
        comparison += "🔧 **Engine Specifications:**\n"
        comparison += engine_comparison if engine_comparison else "N/A\n\n"

        # --- Fuel types ---
        comparison += "⛽ **Fuel Options:**\n"
        comparison += f"• {vehicle1_data.get('name', vehicle1_name)}: {', '.join(vehicle1_data.get('fuel_types', []) or ['N/A'])}\n"
        comparison += f"• {vehicle2_data.get('name', vehicle2_name)}: {', '.join(vehicle2_data.get('fuel_types', []) or ['N/A'])}\n\n"

        # --- Mileage ---
        mileage_comparison = format_mileage_comparison(vehicle1_data, vehicle2_data)
        comparison += mileage_comparison if mileage_comparison else "N/A\n\n"

        # --- Variants count ---
        comparison += "🎯 **Available Variants:**\n"
        comparison += f"• {vehicle1_data.get('name', vehicle1_name)}: {len(vehicle1_variants)} variants\n"
        comparison += f"• {vehicle2_data.get('name', vehicle2_name)}: {len(vehicle2_variants)} variants\n\n"

        # --- Recommendation ---
        recommendation = generate_vehicle_recommendation(vehicle1_data, vehicle2_data, vehicle1_prices, vehicle2_prices)
        comparison += recommendation if recommendation else ""

        return comparison

    except Exception as e:
        logger.error(f"Error in unified vehicle comparison: {e}", exc_info=True)
        return "❌ Sorry, I couldn't generate a comparison for those cars. Please try with different car names."


# Mapping user selections or keywords to intents
# Mapping user selections or keywords to intents
# Mapping user selections or keywords to intents
# Mapping user selections or keywords to intents



def get_vehicle_data_unified(vehicle_name):
    """Get vehicle data from any source (cars)"""
    try:
        # Ensure vehicle_name is a string
        if not isinstance(vehicle_name, str):
            logger.error(f"Vehicle name must be a string, got {type(vehicle_name)}: {vehicle_name}")
            return None
            
        vehicle_lower = vehicle_name.lower()

        try:
            from cars.cars_data import cars_data as detailed_cars_data
        except ImportError:
            detailed_cars_data = {}

        # Try finding in cars_data (rich data)
        if isinstance(detailed_cars_data, dict):
            # Direct match
            if vehicle_lower in detailed_cars_data:
                return detailed_cars_data[vehicle_lower]
            
            # Check mappings
            if vehicle_lower in CAR_NAME_MAPPINGS:
                canonical = CAR_NAME_MAPPINGS[vehicle_lower].lower()
                if canonical in detailed_cars_data:
                    return detailed_cars_data[canonical]
        
        # Try direct
        from dynamic_model_loader import get_car_data_from_redis_by_name
        data = get_car_data_from_redis_by_name(vehicle_name)
        if data: 
            return data

        logger.warning(f"No valid vehicle data found for {vehicle_name}")
        return None

    except Exception as e:
        logger.error(f"Error getting vehicle data for {vehicle_name}: {e}")
        return None



def get_vehicle_type(vehicle_data):
    """Determine vehicle type based on category (list-safe)"""
    category = vehicle_data.get('category', '')

    # Ensure category is a string
    if isinstance(category, list):
        category = category[0] if category else ""
    elif not isinstance(category, str):
        category = str(category)

    category = category.lower()

    if any(word in category for word in ['hatchback', 'sedan', 'suv', 'mpv']):
        return 'car'
    else:
        return 'vehicle'



def get_comparison_emoji(type1, type2):
    """Get appropriate emoji for comparison based on vehicle types"""
    if type1 == 'car' and type2 == 'car':
        return '🚗'
    else:
        return '🚗'


def get_vehicle_variants_unified(vehicle_data):
    """Get variants from vehicle data in a unified format"""
    try:
        # Check for car variants (multiple possible keys)
        for key in vehicle_data.keys():
            if 'variants' in key:
                return vehicle_data[key]

        return []

    except Exception as e:
        logger.error(f"Error getting vehicle variants: {e}")
        return []


def extract_prices_from_variants(variants):
    """Extract prices from variants in a unified way (normalized to Lakh)"""
    import re
    prices = []

    for variant in variants:
        price = 0.0

        # Check 'price' field
        if 'price' in variant and variant['price']:
            price_str = str(variant['price']).replace(',', '').strip()

            # Match Lakh or Crore
            match = re.search(r'([\d.]+)\s*(lakh|crore)?', price_str, re.IGNORECASE)
            if match:
                value = float(match.group(1))
                unit = match.group(2).lower() if match.group(2) else None
                if unit == 'crore':
                    price = value * 100  # 1 Crore = 100 Lakh
                else:
                    price = value  # assume Lakh if unit is missing or 'Lakh'

            # If price is large (e.g., 100000000), convert to Lakh
            elif float(price_str) > 100:
                price = float(price_str) / 100000

        # Old format in description
        elif 'description' in variant:
            description = variant['description']
            match = re.search(r'₹([\d.,]+)\s*Lakh', description)
            if match:
                price = float(match.group(1).replace(',', ''))

        if price > 0:
            prices.append(price)

    return prices




def format_engine_comparison(vehicle1_data, vehicle2_data):
    """Format engine comparison for both vehicles"""
    try:
        comparison = ""

        vehicle1_engine = vehicle1_data.get('engine', {})
        vehicle2_engine = vehicle2_data.get('engine', {})

        # Compare petrol engines
        if 'petrol' in vehicle1_engine:
            petrol1 = vehicle1_engine['petrol']
            displacement = petrol1.get('displacement', 'N/A')
            power = petrol1.get('max_power', petrol1.get('power', 'N/A'))
            torque = petrol1.get('max_torque', petrol1.get('torque', 'N/A'))
            comparison += f"• {vehicle1_data['name']} Petrol: {displacement} | {power} | {torque}\n"

        if 'petrol' in vehicle2_engine:
            petrol2 = vehicle2_engine['petrol']
            displacement = petrol2.get('displacement', 'N/A')
            power = petrol2.get('max_power', petrol2.get('power', 'N/A'))
            torque = petrol2.get('max_torque', petrol2.get('torque', 'N/A'))
            comparison += f"• {vehicle2_data['name']} Petrol: {displacement} | {power} | {torque}\n"

        # Compare diesel engines
        if 'diesel' in vehicle1_engine:
            diesel1 = vehicle1_engine['diesel']
            displacement = diesel1.get('displacement', 'N/A')
            power = diesel1.get('max_power', diesel1.get('power', 'N/A'))
            torque = diesel1.get('max_torque', diesel1.get('torque', 'N/A'))
            comparison += f"• {vehicle1_data['name']} Diesel: {displacement} | {power} | {torque}\n"

        if 'diesel' in vehicle2_engine:
            diesel2 = vehicle2_engine['diesel']
            displacement = diesel2.get('displacement', 'N/A')
            power = diesel2.get('max_power', diesel2.get('power', 'N/A'))
            torque = diesel2.get('max_torque', diesel2.get('torque', 'N/A'))
            comparison += f"• {vehicle2_data['name']} Diesel: {displacement} | {power} | {torque}\n"

        # Compare electric engines
        if 'electric' in vehicle1_engine:
            electric1 = vehicle1_engine['electric']
            motor_type = electric1.get('motor_type', 'N/A')
            power = electric1.get('peak_power', electric1.get('max_power', 'N/A'))
            torque = electric1.get('max_torque', 'N/A')
            comparison += f"• {vehicle1_data['name']} Electric: {motor_type} | {power} | {torque}\n"

        if 'electric' in vehicle2_engine:
            electric2 = vehicle2_engine['electric']
            motor_type = electric2.get('motor_type', 'N/A')
            power = electric2.get('peak_power', electric2.get('max_power', 'N/A'))
            torque = electric2.get('max_torque', 'N/A')
            comparison += f"• {vehicle2_data['name']} Electric: {motor_type} | {power} | {torque}\n"

        return comparison + "\n" if comparison else "Engine specifications not available\n\n"

    except Exception as e:
        logger.error(f"Error formatting engine comparison: {e}")
        return "Engine specifications not available\n\n"

def format_specifications_comparison(vehicle1_data, vehicle2_data):
    """Format specifications comparison (GVW, payload, dimensions, etc.)"""
    try:
        comparison = ""

        vehicle1_specs = vehicle1_data.get('specifications', {})
        vehicle2_specs = vehicle2_data.get('specifications', {})

        # Check if either vehicle has specifications
        if not vehicle1_specs and not vehicle2_specs:
            return ""

        comparison += f"📏 **Key Specifications:**\n"

        # GVW comparison
        if vehicle1_specs.get('gvw') or vehicle2_specs.get('gvw'):
            comparison += f"• GVW: {vehicle1_data['name']} - {vehicle1_specs.get('gvw', 'N/A')} | {vehicle2_data['name']} - {vehicle2_specs.get('gvw', 'N/A')}\n"

        # Payload comparison
        if vehicle1_specs.get('payload') or vehicle2_specs.get('payload'):
            comparison += f"• Payload: {vehicle1_data['name']} - {vehicle1_specs.get('payload', 'N/A')} | {vehicle2_data['name']} - {vehicle2_specs.get('payload', 'N/A')}\n"

        # Fuel tank capacity
        if vehicle1_specs.get('fuel_tank_capacity') or vehicle2_specs.get('fuel_tank_capacity'):
            comparison += f"• Fuel Tank: {vehicle1_data['name']} - {vehicle1_specs.get('fuel_tank_capacity', 'N/A')} | {vehicle2_data['name']} - {vehicle2_specs.get('fuel_tank_capacity', 'N/A')}\n"

        # Gradeability
        if vehicle1_specs.get('gradeability') or vehicle2_specs.get('gradeability'):
            comparison += f"• Gradeability: {vehicle1_data['name']} - {vehicle1_specs.get('gradeability', 'N/A')} | {vehicle2_data['name']} - {vehicle2_specs.get('gradeability', 'N/A')}\n"

        return comparison + "\n" if comparison != f"📏 **Key Specifications:**\n" else ""

    except Exception as e:
        logger.error(f"Error formatting specifications comparison: {e}")
        return ""

def format_mileage_comparison(vehicle1_data, vehicle2_data):
    """Format mileage comparison for both vehicles"""
    try:
        comparison = ""

        # Look for mileage data in various formats
        vehicle1_mileage = None
        vehicle2_mileage = None

        # Check for direct mileage in specifications
        vehicle1_specs = vehicle1_data.get('specifications', {})
        vehicle2_specs = vehicle2_data.get('specifications', {})

        if vehicle1_specs.get('mileage'):
            vehicle1_mileage = vehicle1_specs['mileage']
        if vehicle2_specs.get('mileage'):
            vehicle2_mileage = vehicle2_specs['mileage']

        # Check for car-style mileage data (key with vehicle name + " mileage")
        for key in vehicle1_data.keys():
            if 'mileage' in key.lower():
                vehicle1_mileage = vehicle1_data[key]
                break

        for key in vehicle2_data.keys():
            if 'mileage' in key.lower():
                vehicle2_mileage = vehicle2_data[key]
                break

        if vehicle1_mileage or vehicle2_mileage:
            comparison += f"⛽ **Mileage:**\n"

            if isinstance(vehicle1_mileage, dict):
                for fuel_type, mileage in vehicle1_mileage.items():
                    comparison += f"• {vehicle1_data['name']} {fuel_type.replace('_', ' ').title()}: {mileage}\n"
            elif vehicle1_mileage:
                comparison += f"• {vehicle1_data['name']}: {vehicle1_mileage}\n"

            if isinstance(vehicle2_mileage, dict):
                for fuel_type, mileage in vehicle2_mileage.items():
                    comparison += f"• {vehicle2_data['name']} {fuel_type.replace('_', ' ').title()}: {mileage}\n"
            elif vehicle2_mileage:
                comparison += f"• {vehicle2_data['name']}: {vehicle2_mileage}\n"

            comparison += "\n"

        return comparison

    except Exception as e:
        logger.error(f"Error formatting mileage comparison: {e}")
        return ""

def generate_vehicle_recommendation(vehicle1_data, vehicle2_data, vehicle1_prices, vehicle2_prices):
    """Generate intelligent recommendation based on vehicle data"""
    try:
        vehicle1_name = vehicle1_data['name']
        vehicle2_name = vehicle2_data['name']

        # Price-based recommendation
        if vehicle1_prices and vehicle2_prices:
            if min(vehicle1_prices) < min(vehicle2_prices):
                return f"💡 **Quick Insight:** {vehicle1_name} is more budget-friendly, while {vehicle2_name} offers premium features and capabilities."
            else:
                return f"💡 **Quick Insight:** {vehicle2_name} is more budget-friendly, while {vehicle1_name} offers premium features and capabilities."

        # Category-based recommendation
        vehicle1_category = vehicle1_data.get('category', '').lower()
        vehicle2_category = vehicle2_data.get('category', '').lower()

        if 'commercial' in vehicle1_category or 'truck' in vehicle1_category:
            if 'commercial' in vehicle2_category or 'truck' in vehicle2_category:
                # Both are commercial vehicles
                vehicle1_specs = vehicle1_data.get('specifications', {})
                vehicle2_specs = vehicle2_data.get('specifications', {})

                # Compare GVW for recommendation
                import re
                def extract_number(text):
                    if not text:
                        return 0
                    match = re.search(r'(\d+)', str(text))
                    return float(match.group(1)) if match else 0

                gvw1 = extract_number(vehicle1_specs.get('gvw', '0'))
                gvw2 = extract_number(vehicle2_specs.get('gvw', '0'))

                if gvw1 > gvw2:
                    return f"💡 **Quick Insight:** {vehicle1_name} is better suited for heavier loads and long hauls."
                elif gvw2 > gvw1:
                    return f"💡 **Quick Insight:** {vehicle2_name} is better suited for heavier loads and long hauls."
                else:
                    return f"💡 **Quick Insight:** Both vehicles offer similar capabilities for their segment."
            else:
                return f"💡 **Quick Insight:** {vehicle1_name} is ideal for commercial use, while {vehicle2_name} is perfect for personal transportation."
        elif 'commercial' in vehicle2_category or 'truck' in vehicle2_category:
            return f"💡 **Quick Insight:** {vehicle2_name} is ideal for commercial use, while {vehicle1_name} is perfect for personal transportation."

        # Default recommendation
        return f"💡 **Quick Insight:** Both {vehicle1_name} and {vehicle2_name} offer excellent value in their respective segments. Visit our showroom for detailed information and test drives."

    except Exception as e:
        logger.error(f"Error generating vehicle recommendation: {e}")
        return f"💡 **Quick Insight:** Both vehicles offer excellent value in their respective segments. Visit our showroom for detailed information."

class UniversalVehicleManager:
    """Universal Vehicle Manager - Works for ALL vehicle types (cars)"""

    def __init__(self):
        self.all_vehicles = {}
        self.vehicle_categories = {}
        self.vehicle_mappings = {}
        self._load_all_vehicles()

    def _load_all_vehicles(self):
        """Load ALL vehicles from ALL sources"""
        try:
            # Define actual car names (Load dynamically from Registry)
            # Use all keys from registry except system control keys
            
            for car_name in CAR_DATA_REGISTRY.keys():
                if car_name == 'Main Menu':  # Skip system keys
                    continue
                    
                vehicle_key = car_name.lower()
                self.all_vehicles[vehicle_key] = {
                    'name': car_name,
                    'type': 'car',
                    'source': 'CAR_DATA_REGISTRY'
                }

                # Add to categories
                if 'car' not in self.vehicle_categories:
                    self.vehicle_categories['car'] = []
                self.vehicle_categories['car'].append(car_name)

            # 3. Setup common name mappings
            # Use canonical names from CAR_NAME_MAPPINGS directly
            self.vehicle_mappings = CAR_NAME_MAPPINGS  # All mappings are now defined in dynamic_model_loader.py
          

            logger.info(f"✅ Universal Vehicle Manager loaded {len(self.all_vehicles)} vehicles")

        except Exception as e:
            logger.error(f"Error loading vehicles: {e}")

    def get_all_vehicles(self, vehicle_type=None):
        """Get all vehicles, optionally filtered by type"""
        if vehicle_type:
            return self.vehicle_categories.get(vehicle_type, [])
        return [info['name'] for info in self.all_vehicles.values()]

    def get_vehicle_by_name(self, name):
        """Get vehicle info by name (with smart matching)"""
        name_lower = name.lower()

        # Direct match
        if name_lower in self.all_vehicles:
            return self.all_vehicles[name_lower]

        # Check mappings
        if name_lower in self.vehicle_mappings:
            mapped_name = self.vehicle_mappings[name_lower]
            return self.get_vehicle_by_name(mapped_name)

        # Partial match
        for vehicle_key, vehicle_info in self.all_vehicles.items():
            if name_lower in vehicle_key or vehicle_key in name_lower:
                return vehicle_info

        return None

    def search_vehicles(self, query, limit=10):
        """Search vehicles by query"""
        query_lower = query.lower()
        results = []

        for vehicle_key, vehicle_info in self.all_vehicles.items():
            if query_lower in vehicle_key or query_lower in vehicle_info['name'].lower():
                results.append(vehicle_info['name'])
                if len(results) >= limit:
                    break

        return results

    def get_vehicles_by_category(self, category):
        """Get vehicles by category (car)"""
        return self.vehicle_categories.get(category, [])

    def get_vehicle_categories(self):
        """Get all available categories"""
        return list(self.vehicle_categories.keys())

# Global instance
universal_vehicle_manager = UniversalVehicleManager()

def get_all_vehicles_universal(vehicle_type=None):
    """Universal function to get all vehicles - replaces separate car/truck functions"""
    return universal_vehicle_manager.get_all_vehicles(vehicle_type)

def select_intelligent_vehicles(vehicles, query_lower, category, budget):
    """
    Intelligently select vehicles based on user query context and preferences
    Uses generic logic suitable for any showroom.
    """
    if not vehicles:
        return []

    # Convert query to lowercase and remove punctuation
    query_lower = re.sub(r'[^\w\s]', '', query_lower.lower())

    # Check for family car queries
    family_patterns = ['family', 'family car', 'kids', 'children']
    is_family_query = any(re.search(r'\b' + re.escape(pattern) + r'\b', query_lower) for pattern in family_patterns)
    
    # Generic vehicle scores
    vehicle_scores = {v: 0 for v in vehicles}
    
    # Get all vehicle data for analysis
    all_vehicle_data = {}
    for v in vehicles:
        data = get_vehicle_data_unified(v)
        if data:
            all_vehicle_data[v] = data
            
    if is_family_query:
        # Prioritize SUVs and MPVs for family queries
        for v in vehicles:
            data = all_vehicle_data.get(v, {})
            cat = str(data.get('category', '')).lower()
            if 'suv' in cat or 'mpv' in cat or 'muv' in cat:
                vehicle_scores[v] += 5
                
                # Check for 7-seater capability (generic check)
                specs = data.get('specifications', {})
                # This is a heuristic; actual data structure might vary
                if '7' in str(specs) or 'seven' in str(specs): 
                    vehicle_scores[v] += 2

    # Define generic query context patterns
    # We map keywords to Categories or Attributes, not specific cars
    context_patterns = {
        'city': ['hatchback', 'sedan', 'mpv'],
        'traffic': ['hatchback', 'compact'],
        'highway': ['suv', 'sedan'],
        'long drive': ['suv', 'sedan', 'mpv'],
        'mileage': ['hatchback', 'hybrid', 'cng'],
        'luxury': ['premium', 'luxury', 'sedan'],
        'off road': ['suv', '4x4'],
        'adventure': ['suv', 'pickup'],
        'business': ['sedan', 'premium'],
    }

    # Apply scores based on patterns
    for pattern, preferred_types in context_patterns.items():
        pattern_regex = r'\b' + re.escape(pattern) + r'\b'
        if re.search(pattern_regex, query_lower):
            for v in vehicles:
                data = all_vehicle_data.get(v, {})
                cat = str(data.get('category', '')).lower()
                name = str(data.get('name', '')).lower()
                
                # Check if vehicle matches any preferred type for this context
                for p_type in preferred_types:
                    if p_type in cat:
                        vehicle_scores[v] += 3
    
    # Apply category-specific boost if category was provided in arguments
    if category:
        cat_lower = category.lower()
        for v in vehicles:
            data = all_vehicle_data.get(v, {})
            v_cat = str(data.get('category', '')).lower()
            if cat_lower in v_cat:
                vehicle_scores[v] += 5

    # Sort vehicles by score (highest first), then alphabetically
    sorted_vehicles = sorted(vehicles, key=lambda v: (-vehicle_scores.get(v, 0), v))

    return sorted_vehicles

def handle_universal_budget_query(prompt, user_id=None):
    """Universal budget handler with Crore/Lakh normalization"""
    import re

    prompt_lower = str(prompt).lower()
    price_limit = None
    query_type = "under"

    # --- Extract budget ---
    price_patterns = {
        'under': [
            r'under\s+([\d,]+)\s*l(?:akh)?s?',
            r'below\s+([\d,]+)\s*l(?:akh)?s?',
            r'budget\s+([\d,]+)\s*l(?:akh)?s?',
            r'within\s+([\d,]+)\s*l(?:akh)?s?',
            r'up\s+to\s+([\d,]+)\s*l(?:akh)?s?',
            r'maximum\s+([\d,]+)\s*l(?:akh)?s?',
            r'max\s+([\d,]+)\s*l(?:akh)?s?',
            r'i\s+have\s+([\d,]+)\s*l',
            r'my\s+budget\s+is\s+([\d,]+)\s*l(?:akh)?s?',
            r'budget\s+of\s+([\d,]+)\s*l(?:akh)?s?'
        ],
        'from': [
            r'from\s+([\d,]+)\s*l(?:akh)?s?',
            r'starting\s+([\d,]+)\s*l(?:akh)?s?',
            r'above\s+([\d,]+)\s*l(?:akh)?s?',
            r'over\s+([\d,]+)\s*l(?:akh)?s?',
            r'minimum\s+([\d,]+)\s*l(?:akh)?s?',
            r'min\s+([\d,]+)\s*l(?:akh)?s?'
        ],
        'range': [
            r'between\s+([\d,]+)\s*(?:and|to|-)\s*([\d,]+)\s*l(?:akh)?s?',
            r'([\d,]+)\s*(?:to|-)\s*([\d,]+)\s*l(?:akh)?s?'
        ]
    }

    for qtype, patterns in price_patterns.items():
        for pattern in patterns:
            match = re.search(pattern, prompt_lower)
            if match:
                query_type = qtype
                if qtype == 'range':
                    price_limit = (int(match.group(1).replace(',', '')), int(match.group(2).replace(',', '')))
                else:
                    price_limit = int(match.group(1).replace(',', ''))
                break
        if price_limit:
            break

    if not price_limit:
        return None

    # --- Normalize INR to Lakh ---
    if isinstance(price_limit, int) and price_limit > 100:
        price_limit = price_limit / 100000
    elif isinstance(price_limit, tuple):
        price_limit = tuple(p / 100000 if p > 100 else p for p in price_limit)

    # --- Detect vehicle type ---
    vehicle_type = None
    specific_category = None
    vehicle_keywords = {
        'car': ['car', 'cars', 'family car'],
        'suv': ['suv', 'suvs'],
        'hatchback': ['hatchback', 'hatchbacks'],
        'sedan': ['sedan', 'sedans'],
        'mpv': ['mpv', 'muv', 'premium mpv'],
        'electric': ['electric', 'ev', 'e-vehicle'],
        'cng': ['cng', 'compressed natural gas'],
        'diesel': ['diesel'],
        'petrol': ['petrol', 'gasoline']
    }

    for vtype, keywords in vehicle_keywords.items():
        if any(k in prompt_lower for k in keywords):
            if vtype in ['suv', 'hatchback', 'sedan', 'mpv']:
                vehicle_type = 'car'
                specific_category = vtype
            else:
                vehicle_type = vtype
            break

    if not vehicle_type:
        vehicle_type = 'car'

    # --- Get vehicles ---
    if vehicle_type == 'car':
        vehicles = universal_vehicle_manager.get_vehicles_by_category('car')
    elif vehicle_type in ['electric', 'cng', 'diesel', 'petrol']:
        all_cars = universal_vehicle_manager.get_vehicles_by_category('car')
        vehicles = []
        for car_name in all_cars:
            car_data = get_vehicle_data_unified(car_name)
            if car_data:
                fuel_types = [str(ft).lower() for ft in car_data.get('fuel_types', []) if ft]
                if vehicle_type in fuel_types:
                    vehicles.append(car_name)
        vehicles = vehicles[:15]
    else:
        vehicles = universal_vehicle_manager.get_all_vehicles()

    if not vehicles:
        return None

    # --- Filter by specific category ---
    if specific_category:
        filtered = []
        for vname in vehicles:
            vdata = get_vehicle_data_unified(vname)
            if not vdata:
                continue
            vcat = vdata.get('category', '')
            if isinstance(vcat, list):
                vcat = vcat[0] if vcat else ""
            vcat = str(vcat).lower()
            if specific_category in vcat or (specific_category == 'mpv' and 'muv' in vcat):
                filtered.append(vname)
        vehicles = filtered

    if not vehicles:
        return {
            "message": f"No {specific_category or vehicle_type} found within the specified budget of ₹{price_limit} Lakh.",
            "buttons": []
        }

    # --- Filter by budget ---
    budget_filtered = []
    for vname in vehicles:
        vdata = get_vehicle_data_unified(vname)
        if not vdata:
            continue
        variants = get_vehicle_variants_unified(vdata)
        prices = extract_prices_from_variants(variants)
        if not prices:
            continue  # Skip vehicles with missing price
        min_price = min(prices)
        max_price = max(prices)
        if query_type == 'under' and min_price <= price_limit:
            budget_filtered.append(vname)
        elif query_type == 'from' and max_price >= price_limit:
            budget_filtered.append(vname)
        elif query_type == 'range' and (min_price <= price_limit[1] and max_price >= price_limit[0]):
            budget_filtered.append(vname)
    vehicles = budget_filtered

    if not vehicles:
        return {
            "message": f"No {specific_category or vehicle_type} found within the specified budget of ₹{price_limit} Lakh.",
            "buttons": []
        }

    # --- Limit and select intelligent vehicles ---
    vehicles = select_intelligent_vehicles(vehicles, prompt_lower, specific_category, price_limit)
    vehicles = vehicles[:10]
    display_vehicles = vehicles[:10]

    # --- Generate response ---
    title = f"🚗 **{specific_category.title() if specific_category else 'Cars'} in your budget**"
    if query_type == 'under':
        title += f" under ₹{price_limit} Lakh"
    elif query_type == 'from':
        title += f" from ₹{price_limit} Lakh"
    elif query_type == 'range':
        title += f" between ₹{price_limit[0]}-{price_limit[1]} Lakh"

    description = f"Here are {specific_category or vehicle_type} vehicles matching your budget criteria:\n\n"
    message = f"{title}\n\n{description}"
    for i, vehicle in enumerate(display_vehicles[:5], 1):
        message += f"{i}. {vehicle}\n"
    if len(display_vehicles) > 5:
        message += f"\n📋 Total: {len(display_vehicles)} models available in your budget\n"
    message += "\n*Which vehicle would you like to explore?*"

    return {
        "message": message,
        "buttons": [{
            "data": display_vehicles,
            "data_type": "list",
            "message": "📋 Here are some vehicles you can explore. Please select:"
        }]
    }



def handle_universal_vehicle_query(prompt, user_id=None):
    """Universal vehicle query handler - replaces all separate vehicle-type handlers"""
    prompt_lower = prompt.lower()

    # Define query patterns and their corresponding vehicle categories
    query_patterns = {
    # Car queries
    # Car queries
    'family car': 'car',
    'family': 'car',
    'models': 'car',
    'model': 'car',
    'car': 'car',
    'hatchback': 'car',
    'sedan': 'car',
    'suv': 'car',
    'mpv': 'car',
    'mpv cars': 'car',

    # Fuel-based queries
    'electric': None,
    'cng': None,
    'diesel': None,
    'petrol': None
}


    # Find matching pattern with priority (fuel-based queries first, then longer matches)
    matched_pattern = None
    matched_category = None

    # First, check for fuel-based queries (highest priority)
    fuel_patterns = ['electric', 'cng', 'diesel', 'petrol']
    for fuel in fuel_patterns:
        if fuel in prompt_lower:
            matched_pattern = fuel
            matched_category = None  # Fuel-based queries have no specific category

            break

    # If no fuel pattern found, check other patterns (longer matches first)
    if not matched_pattern:
        sorted_patterns = sorted(query_patterns.items(), key=lambda x: len(x[0]), reverse=True)
        for pattern, category in sorted_patterns:
            if pattern in prompt_lower and pattern not in fuel_patterns:
                matched_pattern = pattern
                matched_category = category
                break

    if matched_pattern:
        # Get vehicles based on category
        if matched_category:
            vehicles = universal_vehicle_manager.get_vehicles_by_category(matched_category)
        else:
            # For fuel-based queries, filter cars by fuel type (cars)
            if matched_pattern in ['electric', 'cng', 'diesel', 'petrol']:
                all_cars = universal_vehicle_manager.get_vehicles_by_category('car')
                vehicles = []
                for car_name in all_cars:
                    car_data = get_vehicle_data_unified(car_name)
                    if car_data:
                        fuel_types = [ft.lower() for ft in car_data.get('fuel_types', [])]
                        if any(matched_pattern.lower() in ft for ft in fuel_types):
                            vehicles.append(car_name)
                vehicles = vehicles[:15]  # Limit results

                # If no cars found with this fuel type, return appropriate message
                if not vehicles:
                    fuel_type_name = matched_pattern.title()
                    brand_name = os.getenv('BRAND_NAME', 'our')
                    return {
                        "message": f"🚗 **{fuel_type_name} Cars**\n\n❌ **Currently Not Available**\n\nWe don't have {fuel_type_name.lower()} cars in {brand_name} lineup currently.\n\n✅ **Available Options:**\n• Petrol - Most popular choice\n• CNG - Eco-friendly & economical\n\n💡 **Suggestion:** Try asking for 'petrol cars' or 'CNG cars' to see available options.\n\n📞 **Need Help?** Contact us for more information about our current inventory.",
                        "buttons": []
                    }
            # For MPV queries, filter cars by MPV category
            elif matched_pattern in ['mpv', 'mpv cars']:
                all_cars = universal_vehicle_manager.get_vehicles_by_category('car')
                vehicles = []
                for car_name in all_cars:
                    car_data = get_vehicle_data_unified(car_name)
                    if car_data:
                        category = car_data.get('category', '').lower()
                        if 'mpv' in category or 'muv' in category:
                            vehicles.append(car_name)
                vehicles = vehicles[:15]  # Limit results
            else:
                # For other queries, search across all vehicles
                vehicles = universal_vehicle_manager.search_vehicles(matched_pattern, limit=15)

        if vehicles:
            # Generate appropriate message
            if matched_pattern in ['family car', 'family']:
                message_title = "👨‍👩‍👧‍👦 **Perfect family cars for you!**"
                message_desc = "Spacious, safe, and comfortable vehicles designed for family journeys."
            elif matched_pattern == 'electric':
                message_title = "⚡ **Go green with electric vehicles!**"
                message_desc = "Zero emissions, low running costs—perfect for modern needs."
            elif matched_pattern == 'cng':
                message_title = "🌿 **Explore CNG-powered vehicles!**"
                message_desc = "Cleaner and more cost-effective for day-to-day use."
            else:
                message_title = f"🚗 **{matched_pattern.title()} vehicles for you!**"
                message_desc = "Explore our range of vehicles designed for your specific needs."

            message = f"{message_title}\n{message_desc}\n\n"

            # Add vehicle list preview
            vehicle_preview = vehicles[:5]  # Show first 5
            for i, vehicle in enumerate(vehicle_preview, 1):
                message += f"{i}. {vehicle}\n"

            if len(vehicles) > 5:
                message += f"\n📋 Total: {len(vehicles)} models available\n"

            message += "\n*Which vehicle interests you?*"

            # Prepare buttons with actual vehicles
            display_limit = 10
            button_vehicles = vehicles[:display_limit]
            data_type = "list" if len(button_vehicles) > 3 else "button"

            return {
                "message": message,
                "buttons": [{
                    "data": button_vehicles,
                    "data_type": data_type,
                    "message": "📋 Here are some vehicles you can explore. Please select:"

                }]
            }

    return None

def find_best_vehicle_match(query, all_vehicles, vehicle_name_mappings):
    """
    ENHANCED version: always returns a single string or None.
    Handles noise words, direct matches, partial matches, and alternative mappings.
    """
    # If query is a list, take the first element
    if isinstance(query, list):
        query = query[0] if query else ""

    if not isinstance(query, str):
        return None

    query = query.lower().strip()

    # Remove common noise words
    noise_words = ['the', 'a', 'an', 'car', 'vehicle', 'model']
    query_words = [word for word in query.split() if word not in noise_words]
    clean_query = ' '.join(query_words)

    # 1️⃣ Check direct mappings
    if clean_query in vehicle_name_mappings:
        return vehicle_name_mappings[clean_query]
    if query in vehicle_name_mappings:
        return vehicle_name_mappings[query]

    # 2️⃣ Exact matches in vehicle registry
    if clean_query in all_vehicles:
        return all_vehicles[clean_query]
    if query in all_vehicles:
        return all_vehicles[query]

    # 3️⃣ Partial matches with scoring
    best_match = None
    best_score = float('inf')
    for vehicle_key, vehicle_name in all_vehicles.items():
        score = float('inf')
        if clean_query in vehicle_key or vehicle_key in clean_query:
            score = abs(len(vehicle_key) - len(clean_query))
        elif query in vehicle_key or vehicle_key in query:
            score = abs(len(vehicle_key) - len(query)) + 1

        if score < best_score:
            best_score = score
            best_match = vehicle_name

    if best_match:
        return best_match

    # 4️⃣ Alternative name mappings for partial matches
    for alt_name, canonical_name in vehicle_name_mappings.items():
        if clean_query in alt_name or alt_name in clean_query:
            return canonical_name
        if query in alt_name or alt_name in query:
            return canonical_name

    return None


def generate_universal_comparison_buttons(prompt):
    """
    Extracts two vehicles for comparison and returns buttons with exact names used for comparison.
    Handles cars, fuzzy matches, and alternative mappings.
    Only triggers when the user explicitly asks for a comparison.
    """
    import re

    prompt_lower = prompt.lower()

    # 🚨 Guard clause: only run for comparison prompts
    comparison_keywords = ["compare", "vs", "versus", "difference between", "and"]
    if not any(keyword in prompt_lower for keyword in comparison_keywords):
        return []  # Skip if not a comparison query

    # 1. Collect all vehicle names from your dataset
    all_vehicles = {name.lower(): name for name in CAR_DATA_REGISTRY.keys() if name != 'Main Menu'}

    # Vehicle name mappings
    vehicle_name_mappings = CAR_NAME_MAPPINGS

    # 2. Extract vehicles using regex patterns
    comparison_patterns = [
        r'compare\s+([a-zA-Z0-9\s\-\.]+?)\s+(?:vs|and|with)\s+([a-zA-Z0-9\s\-\.]+?)(?:\s|$)',
        r'([a-zA-Z0-9\s\-\.]+?)\s+vs\s+([a-zA-Z0-9\s\-\.]+?)(?:\s|$)',
        r'([a-zA-Z0-9\s\-\.]+?)\s+versus\s+([a-zA-Z0-9\s\-\.]+?)(?:\s|$)',
        r'difference\s+between\s+([a-zA-Z0-9\s\-\.]+?)\s+and\s+([a-zA-Z0-9\s\-\.]+?)(?:\s|$)',
        r'([a-zA-Z0-9\s\-\.]+?)\s+and\s+([a-zA-Z0-9\s\-\.]+?)\s+comparison',
        r'([a-zA-Z0-9\s\-\.]+?)\s+or\s+([a-zA-Z0-9\s\-\.]+?)(?:\s|\?|$)'
    ]

    extracted_vehicles = []
    for pattern in comparison_patterns:
        matches = re.findall(pattern, prompt_lower, re.IGNORECASE)
        for match in matches:
            vehicle1_query, vehicle2_query = match[0].strip(), match[1].strip()

            vehicle1 = find_best_vehicle_match(vehicle1_query, all_vehicles, vehicle_name_mappings)
            vehicle2 = find_best_vehicle_match(vehicle2_query, all_vehicles, vehicle_name_mappings)

            # Ensure we have strings, not lists
            if isinstance(vehicle1, list):
                vehicle1 = vehicle1[0] if vehicle1 else None
            if isinstance(vehicle2, list):
                vehicle2 = vehicle2[0] if vehicle2 else None

            # Validate vehicle names exist in dataset
            if vehicle1 and vehicle2:
                # Check if vehicle1 exists
                vehicle1_exists = (vehicle1.lower() in all_vehicles or 
                                 vehicle1.lower() in vehicle_name_mappings or
                                 vehicle1 in CAR_DATA_REGISTRY)
                # Check if vehicle2 exists
                vehicle2_exists = (vehicle2.lower() in all_vehicles or 
                                 vehicle2.lower() in vehicle_name_mappings or
                                 vehicle2 in CAR_DATA_REGISTRY)
                
                if vehicle1_exists and vehicle2_exists:
                    extracted_vehicles = [vehicle1, vehicle2]
                    break
        if extracted_vehicles:
            break

    # 3. Fallback using fuzzy matching (safe)
    if not extracted_vehicles:
        try:
            fuzzy_matches = extract_car_names_with_fuzzy_matching(prompt)
            for fm in fuzzy_matches:
                fm_key = fm.lower().strip()
                candidate = None
                if fm_key in all_vehicles:
                    candidate = all_vehicles[fm_key]
                elif fm_key in vehicle_name_mappings:
                    candidate = vehicle_name_mappings[fm_key]
                # Only add valid candidates
                if candidate and candidate not in extracted_vehicles:
                    extracted_vehicles.append(candidate)
                if len(extracted_vehicles) >= 2:
                    break
        except Exception:
            pass

    # 4. Only return buttons if exactly 2 vehicles found
    if len(extracted_vehicles) >= 2:
        vehicle1, vehicle2 = extracted_vehicles[:2]
        return [{
            "data": [vehicle1, vehicle2],
            "data_type": "button",
            "message": f"📋 Compare {vehicle1} vs {vehicle2} - select one for full details:"
        }]

    return []


def generate_comparison_buttons(prompt):
    """Legacy function - now calls the universal comparison function"""
    return generate_universal_comparison_buttons(prompt)

def generate_detailed_comparison_response(prompt):
    """Generate a detailed comparison response using cars_data.py with enhanced fuzzy matching"""
    prompt_lower = prompt.lower()

    # First try fuzzy matching for better spell tolerance - this is the primary method now
    fuzzy_matched_cars = extract_car_names_with_fuzzy_matching(prompt)

    if len(fuzzy_matched_cars) >= 2:
        # We have at least 2 cars from fuzzy matching, proceed with comparison
        mentioned_cars = fuzzy_matched_cars[:2]  # Take first 2 cars
        logger.info(f"🔍 Using fuzzy matched cars for comparison: {mentioned_cars}")
    else:
        # Fallback to traditional exact matching
        logger.info(f"🔍 Fuzzy matching found {len(fuzzy_matched_cars)} cars, falling back to exact matching")

        # Fallback to traditional exact matching
        logger.info(f"🔍 Fuzzy matching found {len(fuzzy_matched_cars)} cars, falling back to exact matching")

        # Dynamic car list from Registry
        car_names = [name for name in CAR_DATA_REGISTRY.keys() if name != 'Main Menu']

        # Alternative car name mappings for user input variations
        # Use the global mapping
        car_name_mappings = CAR_NAME_MAPPINGS

        # Extract mentioned cars with improved matching logic
        mentioned_cars = []

        # Add fuzzy matched cars first if any
        for car in fuzzy_matched_cars:
            if car not in mentioned_cars:
                mentioned_cars.append(car)
                if len(mentioned_cars) >= 2:
                    break

    # If fuzzy matching didn't find enough, try traditional exact matching
    if len(mentioned_cars) < 2:
        # Sort car names by length (longest first) to prioritize more specific matches
        sorted_car_names = sorted(car_names, key=len, reverse=True)

        for car in sorted_car_names:
            if car in prompt_lower and car not in mentioned_cars:
                # Check if this is not a substring of an already found car
                is_substring_of_existing = False
                for existing_car in mentioned_cars:
                    if car in existing_car:
                        is_substring_of_existing = True
                        break

                if not is_substring_of_existing:
                    mentioned_cars.append(car)
                    # Stop after finding 2 cars for comparison
                    if len(mentioned_cars) >= 2:
                        break

    # Check for alternative spellings if we still don't have enough matches
    if len(mentioned_cars) < 2:
        for alt_name, canonical_name in car_name_mappings.items():
            if alt_name in prompt_lower and canonical_name not in mentioned_cars:
                mentioned_cars.append(canonical_name)
                if len(mentioned_cars) >= 2:
                    break

    # If we have exactly 2 vehicles, generate detailed comparison using unified function
    if len(mentioned_cars) >= 2:
        vehicle1_name = mentioned_cars[0]
        vehicle2_name = mentioned_cars[1]

        # Use the unified comparison function for all vehicle types
        detailed_comparison = compare_vehicles_unified(vehicle1_name, vehicle2_name)
        if detailed_comparison:
            return detailed_comparison

    return None

def get_context_aware_response(step_name, session_id=None):
    """
    Get context-aware response that can use common keys with car-specific data

    Args:
        step_name (str): The step name to get response for
        session_id (str): Session ID for context tracking

    Returns:
        dict: Response with status, message, and buttons
    """
    try:
        # Get current car context
        current_car = get_user_context(session_id)

        # Handle common keys with context
        if current_car and step_name in ["Ex-showroom Price", "Request Brochure", "More about this car"]:
            # Map to car-specific key
            car_specific_key = f"{current_car} {step_name}"
            if car_specific_key in WHATSAPP_CONFIG:
                return get_whatsapp_response(car_specific_key)

        # Fall back to regular response
        return get_whatsapp_response(step_name)

    except Exception as e:
        return {
            "status": "error",
            "message": f"Error getting context-aware response: {str(e)}"
        }

def detect_vehicle_type_query(prompt_lower):
    """
    Detect vehicle type from user query.
    Returns 'SUV', 'hatchback', 'sedan', or False if none.
    """

    prompt_lower = prompt_lower.lower()

    # Skip detection if this looks like a menu button or specific car name
    # Check if it's a known menu button or car name that contains vehicle type words
    menu_exclusions = [
        "fortuner suv's", "fortuner suv's brochures", "fortuner suv",
        "more models", "more models brochures"
    ]
    
    # Check against known car names from registry
    for car_name in CAR_DATA_REGISTRY.keys():
        if car_name != 'Main Menu' and car_name.lower() in prompt_lower:
            return False  # Don't treat specific car names as vehicle type queries
    
    # Check against menu exclusions
    for exclusion in menu_exclusions:
        if exclusion in prompt_lower:
            return False

    # SUV patterns - but exclude specific car names
    suv_patterns = [
        'suv', 'suvs', 'suv car', 'suv cars', 'suv vehicle', 'suv vehicles',
        'family suv', 'compact suv', 'mid size suv', 'small suv', 'large suv',
        'off road car', 'offroad car', 'adventure car', 'rugged car'
    ]

    # Hatchback patterns
    hatchback_patterns = [
        'hatchback', 'hatchbacks', 'hatchback car', 'hatchback cars',
        'small car', 'compact car', 'city car', 'urban car', 'first car', 'starter car'
    ]

    # Sedan patterns
    sedan_patterns = [
        'sedan', 'sedans', 'sedan car', 'sedan cars',
        'four door car', '4 door car', 'comfortable car', 'luxury car', 'premium car'
    ]

    # MPV patterns
    mpv_patterns = [
        'mpv', 'mpvs', 'mpv car', 'mpv cars','mpv cars','mpv car', 'multi purpose vehicle',
        'muv', 'muvs', 'multi utility vehicle', '7 seater', 'eight seater', '8 seater'
    ]

    # Only match if it's a standalone vehicle type query, not part of a specific car name
    for pattern in suv_patterns:
        if pattern in prompt_lower:
            # Additional check: make sure it's not part of a specific car name
            if not any(car_name.lower() in prompt_lower for car_name in CAR_DATA_REGISTRY.keys() if car_name != 'Main Menu'):
                return 'SUV'

    for pattern in hatchback_patterns:
        if pattern in prompt_lower:
            return 'hatchback'

    for pattern in sedan_patterns:
        if pattern in prompt_lower:
            return 'sedan'

    for pattern in mpv_patterns:
        if pattern in prompt_lower:
            return 'MPV'

    return False

def show_car_details_with_buttons(car_name, session_id=None):
    """
    Show car details with action buttons in WhatsApp-friendly format
    Prioritizes JSON flow over car data manager and sets user context
    """
    # Set user context when they select a car
    if session_id:
        set_user_context(session_id, car_name)

    # First check if car exists in JSON config (exact match)
    if car_name in WHATSAPP_CONFIG:
        return get_whatsapp_response(car_name)

    # Check for case-insensitive match in JSON config
    for key in WHATSAPP_CONFIG.keys():
        if key.lower() == car_name.lower():
            if session_id:
                set_user_context(session_id, key)  # Use the exact key as context
            return get_whatsapp_response(key)

    # Check for partial matches in JSON config (for car names)
    car_name_lower = car_name.lower()
    for key in WHATSAPP_CONFIG.keys():
        if car_name_lower in key.lower() or key.lower() in car_name_lower:
            # Additional check to ensure it's likely a car name, not a generic action
            # Removed hardcoded car check to allow any car name in config
            if True:
                if session_id:
                    set_user_context(session_id, key)  # Use the exact key as context
                return get_whatsapp_response(key)

    # Get car data from car data manager as fallback
    car_data = get_car_data(car_name)

    if car_data:
        # Use car data specifications
        return format_car_details_from_data(car_data, {}, {})

    # If not found, return error
    return {
        "status": "error",
        "message": f"❌ Sorry, '{car_name}' not found in our inventory"
    }


# Load configuration
BRAND_NAME = os.getenv('BRAND_NAME', 'Cars')

def get_all_cars():
    """
    Get all cars from cached data
    """
    all_cars = []

    # Get all cars from car data manager
    all_cached_cars = car_data_manager.get_all_cars()

    # Iterate over all categories (brands) found in the cached data
    brand_count = 0
    for brand, cars in all_cached_cars.items():
        if isinstance(cars, dict):
            brand_count += len(cars)
            for _, car_data in cars.items():
                car_copy = car_data.copy()
                # Use the brand name from the data or fallback to configured brand
                car_copy['dealership_type'] = brand.title() if brand else BRAND_NAME
                car_copy['dealership_info'] = {}
                all_cars.append(car_copy)

    return {
        "status": "success",
        "cars": all_cars,
        "total_found": len(all_cars),
        "total_count": len(all_cars),
        "brand_count": brand_count,
    }

def search_cars(query):
    """
    Intelligent car search using AI to understand natural language queries
    Handles cars based on query intent
    """
    search_criteria = extract_search_criteria_with_ai(query)
    logger.info(f"🔍 Search criteria extracted for '{query}': {search_criteria}")

    # Import cars_data directly for detailed car information
    try:
        from cars.cars_data import cars_data
    except ImportError:
        logger.error("Could not import cars_data.py")
        cars_data = {}

    matching_cars = []

    # Iterate over cars_data which has the detailed category information
    for car_key, car_data in cars_data.items():
        if isinstance(car_data, dict) and 'category' in car_data:
            if car_matches_criteria(car_data, search_criteria, car_data.get('dealership_type', 'Kia')):
                # Normalize category for output
                raw_category = car_data.get('category', '')
                if isinstance(raw_category, list):
                    normalized_category = " ".join([str(c) for c in raw_category])
                elif isinstance(raw_category, str):
                    normalized_category = raw_category
                else:
                    normalized_category = str(raw_category)

                enhanced_car = {
                    'name': car_data.get('name', ''),
                    'category': normalized_category,
                    'dealership_type': car_data.get('dealership_type', 'Kia'),
                    'fuel_types': car_data.get('fuel_types', []),
                    'specifications': car_data,
                    'dealership_info': {}
                }
                matching_cars.append(enhanced_car)
                logger.info(f"✅ Car matched: {car_data.get('name')} (category: {normalized_category})")
            else:
                logger.debug(f"❌ Car not matched: {car_data.get('name', car_key)}")

    logger.info(f"🔍 Total matching cars found: {len(matching_cars)} for query '{query}'")

    if len(matching_cars) == 0:
        logger.info(f"🔍 DEBUG: No cars matched. Available cars:")
        for car_key, car_data in cars_data.items():
            if isinstance(car_data, dict):
                cat = car_data.get('category', 'No category')
                logger.info(f"🔍 {car_data.get('name', car_key)} - Category: '{cat}'")
            else:
                logger.info(f"🔍 {car_key} - (skipped, not a dict)")

    return {
        "status": "success",
        "cars": matching_cars,
        "total_found": len(matching_cars),
        "query": query,
        "search_type": "ai_powered_search",
        "criteria": search_criteria
    }



def extract_search_criteria_with_ai(query):
    """
    Use AI to extract search criteria from natural language query
    """
    try:
        if not model:
            # Fallback to simple extraction if AI not available
            return extract_search_criteria_fallback(query)

        # Create a focused prompt for search criteria extraction
        extraction_prompt = f"""
Analyze this car search query and extract the search criteria in JSON format.

Query: "{query}"

Extract the following criteria if mentioned:
- car_names: List of specific car names mentioned
- fuel_types: List of fuel types (petrol, diesel, cng, electric)
- price_range: {{min: number, max: number}} in lakhs (convert any price mentions)
- categories: List of categories (hatchback, sedan, suv, mpv, premium, budget, entry-level)
- features: List of specific features mentioned
- transmission: List of transmission types (manual, automatic, amt, cvt)
- dealership: cars if specifically mentioned

Return only valid JSON format:
{{
  "car_names": [],
  "fuel_types": [],
  "price_range": {{"min": null, "max": null}},
  "categories": [],
  "features": [],
  "transmission": [],
  "dealership": null,
  "general_intent": "brief description of what user wants"
}}
"""

        # Use a simple chat session for extraction
        chat = model.start_chat()
        response = chat.send_message(extraction_prompt)

        if response.candidates and response.candidates[0].content.parts:
            ai_response = response.candidates[0].content.parts[0].text

            # Try to parse JSON from AI response
            import json
            try:
                # Extract JSON from response (in case AI adds extra text)
                json_start = ai_response.find('{')
                json_end = ai_response.rfind('}') + 1
                if json_start >= 0 and json_end > json_start:
                    json_str = ai_response[json_start:json_end]
                    criteria = json.loads(json_str)
                    # Post-process AI results for better user experience
                    criteria = post_process_ai_criteria(criteria, query)
                    return criteria
            except json.JSONDecodeError:
                logger.warning(f"Could not parse AI response as JSON: {ai_response}")

    except Exception as e:
        error_msg = str(e)
        if "429" in error_msg or "quota" in error_msg.lower():
            logger.warning(f"AI extraction rate limited: {e}")
            # Add small delay for rate limiting
            time.sleep(1)
        else:
            logger.warning(f"AI extraction failed: {e}")

    # Fallback to simple extraction
    return extract_search_criteria_fallback(query)

def post_process_ai_criteria(criteria, query):
    """
    Post-process AI-extracted criteria to make them more user-friendly
    """
    query_lower = query.lower()
    price_range = criteria.get("price_range", {})

    # Handle "starting from" queries - add reasonable upper bound
    if (price_range.get("min") and not price_range.get("max") and
        ('from starting' in query_lower or 'starting from' in query_lower or
         ('starting' in query_lower and 'lakh' in query_lower))):

        base_price = price_range["min"]
        # Set reasonable upper bound (2.5x the starting price)
        criteria["price_range"]["max"] = base_price * 2.5
        logger.info(f"Added upper bound for 'starting from' query: {base_price} -> {base_price * 2.5}")

    return criteria

def extract_search_criteria_fallback(query):
    """
    Fallback method for extracting search criteria without AI
    """
    query_lower = query.lower()
    criteria = {
        "car_names": [],
        "fuel_types": [],
        "price_range": {"min": None, "max": None},
        "categories": [],
        "features": [],
        "transmission": [],
        "dealership": None,
        "general_intent": query
    }

    # Extract budget information
    import re
    budget_patterns = [
        r'(\d+)\s*l(?:akh)?',  # "10L" or "10 lakh"
        r'(\d+)\s*lakh',       # "10 lakh"
        r'budget.*?(\d+)',     # "budget 10"
        r'have.*?(\d+)',       # "I have 10"
    ]

    for pattern in budget_patterns:
        match = re.search(pattern, query_lower)
        if match:
            budget = float(match.group(1))
            criteria["price_range"]["max"] = budget
            break

    # Extract vehicle categories with better detection
    if 'suv' in query_lower:
        criteria["categories"].append("SUV")
    if 'hatchback' in query_lower:
        criteria["categories"].append("hatchback")
    if 'sedan' in query_lower:
        criteria["categories"].append("sedan")
    if 'mpv' in query_lower:
        criteria["categories"].append("mpv")

    # Handle specific vehicle types
    if 'pickup' in query_lower:
        criteria["categories"].append("Pickup")
    if 'family car' in query_lower:
        criteria["categories"].extend(["SUV", "Sedan", "MUV"])  # Family-friendly categories

    # Enhanced price extraction with user-friendly logic
    price_numbers = re.findall(r'(\d+)l?', query_lower)
    if len(price_numbers) >= 2 and ('to' in query_lower or '-' in query_lower):
        criteria["price_range"]["min"] = float(price_numbers[0])
        criteria["price_range"]["max"] = float(price_numbers[1])
    elif price_numbers and ('under' in query_lower or 'below' in query_lower):
        criteria["price_range"]["max"] = float(price_numbers[0])
    elif price_numbers and ('above' in query_lower or 'over' in query_lower):
        criteria["price_range"]["min"] = float(price_numbers[0])
    elif price_numbers and ('from starting' in query_lower or 'starting from' in query_lower or 'starting' in query_lower):
        # For "starting from X", set a reasonable upper bound to avoid showing premium cars
        base_price = float(price_numbers[0])
        criteria["price_range"]["min"] = base_price
        criteria["price_range"]["max"] = base_price * 2.5  # Reasonable upper bound

    # Simple fuel type detection
    if 'petrol' in query_lower:
        criteria["fuel_types"].append('petrol')
    if 'diesel' in query_lower:
        criteria["fuel_types"].append('diesel')
    if 'cng' in query_lower:
        criteria["fuel_types"].append('cng')


    # Enhanced car name detection using new system
    # Extract car names using CAR_NAME_MAPPINGS
    for mapping, car_name in CAR_NAME_MAPPINGS.items():
        if mapping in query_lower and car_name not in criteria["car_names"]:
            criteria["car_names"].append(car_name)

    # Also check direct car names from registry
    for car_name in CAR_DATA_REGISTRY.keys():
        if car_name != 'Main Menu' and car_name.lower() in query_lower:
            if car_name not in criteria["car_names"]:
                criteria["car_names"].append(car_name)

    return criteria

def car_matches_criteria(car_data, criteria, category):
    """
    Check if a car matches the extracted search criteria.
    Assumes car_data is always a dictionary (lists are skipped in search_cars).
    """

    car_name = car_data.get('name', 'Unknown')

    # Normalize category: sometimes it's a list instead of string
    raw_category = car_data.get('category', '')
    if isinstance(raw_category, list):
        car_category = " ".join([str(c).lower() for c in raw_category])
    elif isinstance(raw_category, str):
        car_category = raw_category.lower()
    else:
        car_category = str(raw_category).lower()

    logger.debug(f"🔍 Checking car: {car_name} (category: '{car_category}') against criteria: {criteria}")

    # --- Car name matching ---
    if criteria.get("car_names"):
        car_name_lower = car_name.lower()
        for search_name in criteria["car_names"]:
            if search_name.lower() in car_name_lower or car_name_lower in search_name.lower():
                logger.debug(f"✅ Car name match: {car_name}")
                return True
        logger.debug(f"❌ Car name no match: {car_name}")
        return False

    # --- Category matching ---
    if criteria.get("categories"):
        category_match = False
        for search_category in criteria["categories"]:
            search_cat_lower = search_category.lower()
            logger.debug(f"🔍 Checking category '{car_category}' against search category '{search_cat_lower}'")

            if search_cat_lower == 'suv' and 'suv' in car_category:
                category_match = True
            elif search_cat_lower == 'hatchback' and 'hatchback' in car_category:
                category_match = True
            elif search_cat_lower == 'sedan' and 'sedan' in car_category:
                category_match = True
            elif search_cat_lower == 'mpv' and ('mpv' in car_category or 'muv' in car_category):
                category_match = True
            elif search_cat_lower in car_category or car_category in search_cat_lower:
                category_match = True

            if category_match:
                logger.debug(f"✅ Category match: {car_name} ({car_category})")
                break

        if not category_match:
            logger.debug(f"❌ No category match for {car_name} ({car_category})")
            return False

    # --- Price range matching ---
    price_range = criteria.get("price_range", {})
    if price_range.get("min") or price_range.get("max"):
        variants = car_data.get('variants', [])

        # Also check for alternate format: "<car name> variants"
        if not variants:
            for key, value in car_data.items():
                if key.endswith(' variants') and isinstance(value, list):
                    variants = value
                    break

        price_match = False
        for variant in variants:
            if not isinstance(variant, dict):
                continue

            price_str = variant.get('price', '') or variant.get('price_range', '')
            price_numbers = re.findall(r'[\d.]+', price_str)
            if not price_numbers:
                continue

            car_price = float(price_numbers[0])
            min_price = price_range.get("min")
            max_price = price_range.get("max")

            matches_min = not min_price or car_price >= min_price
            matches_max = not max_price or car_price <= max_price

            if matches_min and matches_max:
                price_match = True
                break

        if not price_match:
            logger.debug(f"❌ Price range mismatch for {car_name}")
            return False

    # --- Dealership preference ---
    if criteria.get("dealership"):
        if criteria["dealership"].lower() != category.lower():
            logger.debug(f"❌ Dealership mismatch: {car_name} ({category})")
            return False

    # ✅ If all filters passed
    logger.debug(f"✅ Car matches all criteria: {car_name}")
    return True



def is_specific_car_query(query):
    """
    Check if the query is asking for a specific car name vs. general search criteria
    Uses the new CAR_DATA_REGISTRY and CAR_NAME_MAPPINGS
    """
    query_lower = query.lower()

    # Check against car registry
    for car_name in CAR_DATA_REGISTRY.keys():
        if car_name != 'Main Menu' and car_name.lower() in query_lower:
            return True

    # Check against name mappings
    for mapping in CAR_NAME_MAPPINGS.keys():
        if mapping in query_lower:
            return True

    # If query contains general search terms, it's not specific
    general_terms = [
        'cars', 'petrol', 'diesel', 'hybrid', 'cng', 'automatic', 'manual',
        'under', 'above', 'below', 'lakhs', 'budget', 'premium', 'fuel',
        'mileage', 'price', 'range', 'show me', 'find', 'search'
    ]

    # If query is mostly general terms, it's not specific
    general_word_count = sum(1 for term in general_terms if term in query_lower)
    total_words = len(query_lower.split())

    # If more than 50% of words are general terms, treat as general search
    if total_words > 0 and (general_word_count / total_words) > 0.5:
        return False

    return False  # Default to general search for safety

def format_price_range(price_range):
    """
    Format price range from various formats to user-friendly display

    Args:
        price_range: Can be string like "3_5_LAKH", list, or other format

    Returns:
        str: Formatted price range like "3-5 lakhs" or "3 to 5 lakhs"
    """
    if not price_range or price_range == 'N/A':
        return 'N/A'

    try:
        # Convert to string if it's a list
        if isinstance(price_range, list):
            price_range = ', '.join(str(item) for item in price_range)

        price_str = str(price_range)

        # Handle formats like "3_5_LAKH", "3-5_LAKH", etc.
        if '_' in price_str and 'LAKH' in price_str.upper():
            # Extract numbers from formats like "3_5_LAKH"
            numbers = price_str.replace('_LAKH', '').replace('_lakh', '').replace('_', '-')
            if '-' in numbers:
                return f"{numbers} lakhs"
            else:
                return f"{numbers} lakhs"

        # Handle formats like "3-5", "3 to 5", etc.
        elif '-' in price_str or 'to' in price_str.lower():
            # Already in good format, just add "lakhs" if not present
            if 'lakh' not in price_str.lower():
                return f"{price_str} lakhs"
            return price_str

        # Handle single numbers
        elif price_str.replace('.', '').isdigit():
            return f"{price_str} lakhs"

        # Return as-is if already formatted
        return price_str

    except Exception as e:
        logger.warning(f"Error formatting price range '{price_range}': {e}")
        return str(price_range)


def extract_form_data(webhook_data):
    """
    Extract form data from Meta webhook payload

    Args:
        webhook_data (dict): Webhook payload from Meta

    Returns:
        dict: Extracted form data
    """
    try:
        form_data = {}

        # Handle different webhook structures
        if 'entry' in webhook_data:
            for entry in webhook_data['entry']:
                if 'changes' in entry:
                    for change in entry['changes']:
                        if change.get('field') == 'leadgen':
                            # Lead generation form
                            leadgen_data = change.get('value', {})
                            if 'leadgen_id' in leadgen_data:
                                form_data['leadgen_id'] = leadgen_data['leadgen_id']
                            if 'form_id' in leadgen_data:
                                form_data['form_id'] = leadgen_data['form_id']
                            if 'field_data' in leadgen_data:
                                for field in leadgen_data['field_data']:
                                    field_name = field.get('name', '').lower()
                                    field_value = field.get('values', [''])[0] if field.get('values') else ''

                                    # Normalize field names for consistent access
                                    normalized_field_name = normalize_field_name(field_name)
                                    form_data[normalized_field_name] = field_value

                                    # Also store with original name for backward compatibility
                                    form_data[field_name] = field_value

                        # Extract form_name from the change value (for form identification)
                        change_value = change.get('value', {})
                        if 'form_name' in change_value:
                            form_data['form_name'] = change_value['form_name']

        # Handle direct form data (for testing or different webhook formats)
        elif 'form_data' in webhook_data:
            form_data.update(webhook_data['form_data'])

        # Handle flat structure
        else:
            form_data.update(webhook_data)

        # Add timestamp
        form_data['submission_timestamp'] = datetime.now().isoformat()

        return form_data

    except Exception as e:
        logger.error(f"❌ Error extracting form data: {e}")
        return {}

# ============================================================================
# Health Check Endpoint
# ============================================================================

@app.get('/health')
async def health_check():
    """Health check endpoint to verify system status"""
    health_status = {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "services": {}
    }
    
    # Check Redis connection
    try:
        from redis_client_manager import redis_client
        if redis_client:
            redis_client.ping()
            health_status["services"]["redis"] = "connected"
        else:
            health_status["services"]["redis"] = "not_initialized"
            health_status["status"] = "degraded"
    except Exception as e:
        health_status["services"]["redis"] = f"error: {str(e)}"
        health_status["status"] = "degraded"
    
    # # Check Database connection
    # try:
    #     from live_agent_db import db_pool
    #     if db_pool:
    #         health_status["services"]["database"] = "connected"
    #     else:
    #         health_status["services"]["database"] = "not_initialized"
    #         health_status["status"] = "degraded"
    # except Exception as e:
    #     health_status["services"]["database"] = f"error: {str(e)}"
    #     health_status["status"] = "degraded"
    
    # Check Gemini AI
    if model:
        health_status["services"]["gemini_ai"] = "initialized"
    else:
        health_status["services"]["gemini_ai"] = "not_initialized"
        health_status["status"] = "degraded"
    
    return health_status


# ============================================================================
# Global Exception Handler
# ============================================================================

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Handle uncaught exceptions gracefully"""
    logger.error(f"❌ Unhandled exception: {str(exc)}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "message": "An unexpected error occurred. Please try again later.",
            "timestamp": datetime.now().isoformat()
        }
    )

# ============================================================================
# Health Check Endpoint
# ============================================================================

@app.get("/health")
async def health_check():
    """Health check endpoint for monitoring and load balancers"""
    # from live_agent_db import db_pool
    
    health_status = {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "checks": {}
    }
    
    # # Check database
    # try:
    #     if db_pool:
    #         async with db_pool.acquire() as conn:
    #             await conn.fetchval("SELECT 1")
    #         health_status["checks"]["database"] = "ok"
    #     else:
    #         health_status["checks"]["database"] = "not_initialized"
    #         health_status["status"] = "degraded"
    # except Exception as e:
    #     health_status["checks"]["database"] = f"error: {str(e)}"
    #     health_status["status"] = "degraded"
    
    # Check AI service
    health_status["checks"]["gemini"] = "ok" if GEMINI_API_KEY else "missing_api_key"
    if not GEMINI_API_KEY:
        health_status["status"] = "degraded"
    
    # Check Google Sheets
    from sheet import sheets_manager
    if sheets_manager.service and (sheets_manager.spreadsheet_id_sales or sheets_manager.spreadsheet_id_service):
        health_status["checks"]["google_sheets"] = "ok"
    else:
        health_status["checks"]["google_sheets"] = "not_configured"
    
    return health_status

# ============================================================================
# Insurance Renewal Flow Helpers
# ============================================================================

def store_insurance_lead(user_id: str, initial_action: str, claim_last_year: str, insurance_preference: str, addon_preference: str):
    """
    Update insurance lead data in Google Sheets (Insurance_Leads sheet).
    Attempts to update existing row, falls back to appending new row via sheets_manager if not found or sheet is empty.
    """
    import gspread
    from google.oauth2.service_account import Credentials
    from sheet import sheets_manager, get_spreadsheet_id_for_form_type

    if user_id and '_' in user_id:
        phone = user_id.split('_')[0]
        logger.info(f"✅ Extracted phone: {phone}")
    else:
        phone = user_id
        logger.info(f"⚠️ No user_id with underscore, using fallback: {phone}")

    # Lookup customer details
    customer_details = sheets_manager.lookup_insurance_customer(phone)
    customer_name = ""
    vehicle_reg = ""
    
    if customer_details:
        customer_name = customer_details.get("name", "")
        vehicle_reg = customer_details.get("reg_no", "")
        logger.info(f"✅ Enriched Insurance Lead for {phone}: {customer_name}, {vehicle_reg}")
    
    # Define form data first as it's used in fallback
    form_data = {
        'phone_number': phone,
        'customer_name': customer_name,
        'vehicle_registration': vehicle_reg,
        'initial_action': initial_action or 'N/A',
        'claim_last_year': claim_last_year or 'N/A',
        'insurance_preference': insurance_preference or 'N/A',
        'addon_preference': addon_preference or 'N/A',
        'status': 'Pending' if initial_action == 'Renew Now-USER_CLICK_0' else 'Responded'
    }
    
    try:
        # Setup Google Sheets information
        spreadsheet_id = get_spreadsheet_id_for_form_type('insurance_lead')
        
        # Check explicit environment variable first
        cred_path = os.getenv("GOOGLE_CREDENTIALS_PATH", "credentials.json")
        
        if not os.path.exists(cred_path) or not spreadsheet_id:
            logger.error("❌ Google Sheets credentials or ID not configured")
            return False
        
        scopes = [
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive"
        ]
        credentials = Credentials.from_service_account_file(cred_path, scopes=scopes)
        gc = gspread.authorize(credentials)
        
        try:
            # Try to open sheet - if fails, fallback to append via managers (which handles creation)
            spreadsheet = gc.open_by_key(spreadsheet_id)
            try:
                sheet = spreadsheet.worksheet("Insurance_Leads")
            except gspread.exceptions.WorksheetNotFound:
                # Sheet doesn't exist, create it via append
                logger.info("📋 Insurance_Leads sheet not found, creating via append...")
                return sheets_manager.append_form_data('Insurance_Leads', form_data, 'insurance_lead', spreadsheet_id)
            
            # Get all values to find the row by Mobile Number
            all_values = sheet.get_all_values()
            
            # If empty, just append
            if not all_values:
                 logger.info("📋 Insurance_Leads sheet is empty, appending...")
                 return sheets_manager.append_form_data('Insurance_Leads', form_data, 'insurance_lead', spreadsheet_id)

            headers = all_values[0]
            
            # Find column indices - look for Phone Number specifically as requested
            mobile_col_idx = None
            initial_action_col_idx = None
            claim_col_idx = None
            preference_col_idx = None
            addon_col_idx = None
            status_col_idx = None
            
            for idx, header in enumerate(headers):
                header_lower = header.lower().strip()
                if header_lower in ['phone number', 'phone_number', 'mobile number', 'mobile_number']:
                    mobile_col_idx = idx
                elif header_lower in ['initial action', 'initial_action']:
                    initial_action_col_idx = idx
                elif header_lower in ['claim last year', 'claim_last_year']:
                    claim_col_idx = idx
                elif header_lower in ['insurance preference', 'insurance_preference']:
                    preference_col_idx = idx
                elif header_lower in ['addon preference', 'addon_preference']:
                    addon_col_idx = idx
                elif header_lower == 'status':
                    status_col_idx = idx
            
            if mobile_col_idx is None:
                # If required columns missing, rely on append logic to potentially fix/add
                logger.warning("⚠️ 'Phone Number' column missing in Insurance_Leads sheet, using append fallback")
                return sheets_manager.append_form_data('Insurance_Leads', form_data, 'insurance_lead', spreadsheet_id)
            
            # Normalize user_id for comparison (remove country code prefix if needed)
            search_phone = user_id.strip()
            # Also try without leading '91' for Indian numbers
            search_phone_alt = search_phone[2:] if search_phone.startswith('91') and len(search_phone) > 10 else search_phone
            
            # Find the row with matching phone number
            row_idx = None
            for i, row in enumerate(all_values[1:], start=2):  # Start from row 2 (skip header)
                if mobile_col_idx < len(row):
                    cell_phone = str(row[mobile_col_idx]).strip()
                    # Try both with and without country code
                    if cell_phone == search_phone or cell_phone == search_phone_alt:
                        row_idx = i
                        break
                    # Also check if cell ends with the phone number
                    if cell_phone.endswith(search_phone_alt) or search_phone.endswith(cell_phone):
                        row_idx = i
                        break
            
            if row_idx is None:
                # No existing row found -> Append new row
                logger.info(f"📋 New insurance lead for {user_id}, appending...")
                return sheets_manager.append_form_data('Insurance_Leads', form_data, 'insurance_lead', spreadsheet_id)
            
            # Update the specific cells in the found row
            updates = []
            if initial_action_col_idx is not None and initial_action:
                updates.append((row_idx, initial_action_col_idx + 1, initial_action))
            if claim_col_idx is not None and claim_last_year:
                updates.append((row_idx, claim_col_idx + 1, claim_last_year))
            if preference_col_idx is not None and insurance_preference:
                updates.append((row_idx, preference_col_idx + 1, insurance_preference))
            if addon_col_idx is not None and addon_preference:
                updates.append((row_idx, addon_col_idx + 1, addon_preference or 'N/A'))
            if status_col_idx is not None:
                final_status = 'Pending' if initial_action == 'Renew Now-USER_CLICK_0' else 'Responded'
                updates.append((row_idx, status_col_idx + 1, final_status))
            
            # Apply updates
            for row, col, value in updates:
                sheet.update_cell(row, col, value)
            
            logger.info(f"✅ Insurance lead updated for {user_id} in row {row_idx}: action={initial_action}")
            return True

        except Exception as inner_e:
            logger.warning(f"⚠️ Direct sheet update failed ({inner_e}), falling back to append manager")
            return sheets_manager.append_form_data('Insurance_Leads', form_data, 'insurance_lead', spreadsheet_id)
            
    except Exception as e:
        logger.error(f"❌ Error updating insurance lead: {e}")
        return False


from datetime import datetime

def handle_insurance_renewal_flow(prompt: str, user_id: str):
    """
    Handle multi-step insurance renewal conversation.
    Natural language (LLM-style). No buttons.
    """
    global INSURANCE_RENEWAL_FLOW
    prompt_lower = prompt.lower().strip()

    # -----------------------------
    # Match all RENEW intents
    # -----------------------------
    renew_keywords = [
        "renew", 
        "renew now", 
        "renew insurance",
        "renewal",
        "insurance renew",
        "renew my insurance",
        "renew now-user_click_0",
        "renew now-user_clicked_0",
        "renew now-user_click_0",
        "renew now-user_click",
    ]

    if any(k in prompt_lower for k in renew_keywords) or prompt_lower == "1":
        INSURANCE_RENEWAL_FLOW[user_id] = {
            "step": "claim_question",
            "initial_action": "Renew Now-USER_CLICK_0",
            "responses": {}
        }
        logger.info(f"🔔 Insurance renewal flow STARTED for {user_id}")
        return {
            "text": "Great choice! 🚗\n\nI'll suggest you Kia Portal Policy, which gives you Unlimited Claims, Cashless facility across Kia workshops, Tyre & Battery inclusion in Accidental Coverage & Rat bite inclusion as built in policy.\n\nHave you made any claim last year?",
            "buttons": [],
            "tag": "Insurance Renewal"
        }

    # -----------------------------
    # Speak to Executive
    # -----------------------------
    executive_keywords = [
        "talk to executive", "connect to executive","connect executive-user_click_1","Connect Executive","connect executive",
        "speak to your executive", "speak to your executive-user_click_1"
    ]
    if any(p in prompt_lower for p in executive_keywords) or prompt_lower == "2":
        try:
            # Use IST timezone (UTC+5:30) instead of UTC
            ist_timezone = timezone(timedelta(hours=5, minutes=30))
            current_hour = datetime.now(ist_timezone).hour
            logger.info(f"🔔 Executive request from {user_id} at {current_hour} IST")

            if 10 <= current_hour < 18:
                store_insurance_lead(user_id, "speak to your executive", None, None, None)
                return {
                    "text": "Sure! 🤝\n\nI'm informing our Insurance Executive right now. She will connect with you shortly. 📞",
                    "buttons": [],
                    "tag": "Insurance Renewal"
                }
            else:
                store_insurance_lead(user_id, "Speak to Executive (Off-hours)", None, None, None)
                return {
                    "text": "Sure! 🤝\n\nI'm informing our Insurance Executive right now. She will connect with you shortly. 📞",
                    "buttons": [],
                    "tag": "Insurance Renewal"
                }
        except Exception as e:
            logger.error(f"Error in executive time check: {e}")
            store_insurance_lead(user_id, "speak to your executive", None, None, None)
            return {
                "text": "Sure! Our executive will speak with you shortly. 📞",
                "buttons": [],
                "tag": "Insurance Renewal"
            }
    

    # -----------------------------
    # LATER
    # -----------------------------
    if prompt_lower in ["later", "remind me later"]:
        store_insurance_lead(user_id, "Later", None, None, None)
        return {
            "text": "No problem! We'll remind you closer to the renewal date. 📅",
            "buttons": [],
            "tag": "Insurance Renewal"
        }

    # -----------------------------
    # IF USER NOT IN FLOW
    # -----------------------------
    if user_id not in INSURANCE_RENEWAL_FLOW:
        return None

    flow_state = INSURANCE_RENEWAL_FLOW[user_id]

    # -----------------------------
    # GLOBAL ESCAPE HATCH
    # -----------------------------
    # Check for intents that should break out of the flow
    if any(k in prompt_lower for k in ["book service", "test drive", "main menu", "hi", "hello", "restart", "start over", "cancel", "book a service"]):
        logger.info(f"🚫 Breaking out of Insurance Flow for global command: '{prompt}'")
        del INSURANCE_RENEWAL_FLOW[user_id]
        return None

    # -----------------------------
    # CLAIM QUESTION STEP
    # -----------------------------
    if flow_state["step"] == "claim_question":
        is_yes = any(w in prompt_lower for w in ["yes", "yeah", "yep", "did", "have"])
        is_no = any(w in prompt_lower for w in ["no", "nope", "nah", "didn't", "none"])

        if is_yes or is_no:
            answer = "Yes" if is_yes else "No"
            flow_state["responses"]["claim_last_year"] = answer

            logger.info(f"🔔 Claim response for {user_id}: {answer}")

            store_insurance_lead(
                user_id,
                flow_state.get("initial_action"),
                answer,
                "N/A",
                "N/A"
            )

            del INSURANCE_RENEWAL_FLOW[user_id]

            return {
                "text": "Perfect! 📝\n\nI've noted your details. Our insurance expert will check the best plans and contact you shortly. 🙏",
                "buttons": [],
                "tag": "Insurance Renewal"
            }

        return {
            "text": "I didn't catch that. 🤔\n\nDid you make any insurance claims last year? (Yes/No)",
            "buttons": [],
            "tag": "Insurance Renewal"
        }

    return None


# ============================================================================
# Main Generate Endpoint
# ============================================================================
    


@app.post('/generate')
@limiter.limit("30/minute")  # Rate limit: 30 requests per minute per IP
async def generate_text(body: GenerateRequest, request: Request):
    global SESSION_ID, model

    # Track request start time for performance logging
    request_start_time = time.time()
    
    prompt = body.prompt
    user_id = body.user_id
    liveagent_status = body.liveagent_status
    
    # Language detection and preference
    detected_language = language_service.detect_language(prompt)
    user_language = language_service.get_user_language(user_id)
    
    # If language detected is different from current preference, update it
    if detected_language != "english" and detected_language != user_language:
        language_service.set_user_language(user_id, detected_language)
        user_language = detected_language
    
    logger.info(f"🌐 User language: {user_language}, Detected: {detected_language}")
    # Helper to detect greetings
    def is_greeting(prompt):
        greetings = {"hi", "hello", "hey", "hii", "hi!", "hey!", "start", "menu", "reset", "greet", "hi"}
        return any(greetings_word in prompt.lower().split() for greetings_word in greetings)
    
    # Handle language selection requests
    if any(phrase in prompt.lower() for phrase in ["change language", "भाषा बदलें", "ভাষা পরিবর্তন করুন", "select language"]):
        logger.info("🌐 Language selection requested")
        response_data = language_service.get_language_selection_message()
        return JSONResponse(content=response_data)
    
    # Handle language selection (user clicked a language option)
    selected_language = language_service.get_language_code_from_selection(prompt)
    if selected_language:
        language_service.set_user_language(user_id, selected_language)
        lang_name = language_service.SUPPORTED_LANGUAGES[selected_language]["native"]
        
        # Confirmation message in the selected language
        if selected_language == "hindi":
            confirmation = f"भाषा बदली गई: {lang_name} ✅"
        elif selected_language == "bengali":
            confirmation = f"ভাষা পরিবর্তন হয়েছে: {lang_name} ✅"
        else:
            confirmation = f"Language changed to: {lang_name} ✅"
        
        response_data = {
            "text": confirmation,
            "function_response_id": "",
            "functin_response": []
        }
        return JSONResponse(content=response_data)
    
    response_data = {
        "text": "",
        "function_response_id": "",
        "functin_response": [],
        "llm": ""
    }

    # Flag to track if function calls were processed
    function_calls_processed = False

    try:
        prompt = body.prompt
        user_id = body.user_id
        

        if not prompt or not user_id:
            return JSONResponse(content={'error': 'Missing prompt or user_id in request body'}, status_code=400)

        prompt = prompt.strip()
        functin_response = ""

        # Parse user ID for database logging
        actual_user_id, session_id, project_id = user_id.split('_', 2)
        project_id = project_id
        
        # Safe access to liveagent status
        if body.liveagent_status:
            liveagent_status = body.liveagent_status
        else:
            status_response = get_handover_status(project_id, actual_user_id)
            # Default to 0 if key is missing or error occurs
            liveagent_status = status_response.get('liveagent', 0)
            if 'liveagent' not in status_response:
                logger.warning(f"⚠️ 'liveagent' key missing in handover response for {actual_user_id}: {status_response}")

        logger.info(f"🕵️‍♂️ Received prompt from user {actual_user_id} (session: {session_id}, project: {project_id}): '{prompt}'")
        print(f"live agent status{liveagent_status}")
        # Initialize session if needed
        if user_id not in SESSION_ID:
            SESSION_ID[user_id] = {"last_activity": datetime.now(), "history": []}

        # Initialize tagging if needed
        if user_id not in TAGGING:
            init_tagging(user_id)
        
        # Initialize tag for this request
        tag = "Others"  # Default tag
        if liveagent_status == 1:
                print(f"live agent status inside ==1 :{liveagent_status}")
                # Check if it's a greeting when live agent is active - don't respond with LLM
                if is_greeting(prompt):
                    # Just log to DB, no response
                    try:
                        query_token_count = len(prompt)
                        llm_response_text = ""
                        llm_token_count = 0
                        tag = "Greeting"
                        
                        new_message_id = await insert_chat_message(
                            actual_user_id,
                            user_id,
                            project_id if project_id else None,
                            prompt,
                            tag,
                            query_token_count,
                            llm_response_text,
                            llm_token_count
                        )
                        
                        update_status = await insert_liveagentFlag(new_message_id)
                        print(f"Greeting logged during live agent session: {new_message_id}")
                        
                        # Return empty response - no LLM response for greetings during live agent
                        return JSONResponse(content={
                            'generated_text': '',
                            'function_response_id': '',
                            'functin_response': []
                        })
                        
                    except Exception as e:
                        print(f"Error logging greeting during live agent: {e}")
                        return JSONResponse(content={
                            'generated_text': '',
                            'function_response_id': '',
                            'functin_response': []
                        })
                else:
                    # Regular live agent message
                    try:
                        print("Update directly to DB")
                        query_token_count = len(prompt)
                        session_id_full = f"{user_id}_{session_id}"
                        llm_response_text = ""
                        llm_token_count = 0
                        tag = "Live Agent Talk"
                        
                        new_message_id = await insert_chat_message(
                            actual_user_id,
                            user_id,
                            project_id if project_id else None,
                            prompt,
                            tag,
                            query_token_count,
                            llm_response_text,
                            llm_token_count
                        )
                        
                        print("live_agent DB Update ", new_message_id)
                        update_status = await insert_liveagentFlag(new_message_id)
                        print("Live agent flag Updated status= ", update_status)
                        
                        # Return empty response - no LLM response during live agent
                        return JSONResponse(content={
                            'generated_text': '',
                            'function_response_id': '',
                            'functin_response': []
                        })

                    except Exception as e:
                        print(f"Error in live agent block: {e}")
                        # Return empty response even on error
                        return JSONResponse(content={
                            'generated_text': '',
                            'function_response_id': '',
                            'functin_response': []
                        })
        # Main menu trigger: greeting only (not new user)
        elif is_greeting(prompt):
            # Check if user is new
            is_new_user = actual_user_id not in KNOWN_USERS
            
            # Handle new user or greeting
            if is_new_user:
                KNOWN_USERS.add(actual_user_id)
                print(f"[INFO] New user detected: {actual_user_id}")
                
                # Log new user in Google Sheets
                if gs_sheet:
                    try:
                        gs_sheet.append_row([actual_user_id, prompt, datetime.now().strftime('%Y-%m-%d %H:%M:%S')])
                        print(f"[INFO] New user logged to Google Sheets: {actual_user_id}")
                    except Exception as e:
                        print(f"[WARNING] Failed to log new user: {e}")
            
            tag = "Greeting"
            TAGGING[user_id].append({"Tag": "Initial Greeting", "message": prompt})
            SESSION_ID[user_id] = {"last_activity": datetime.now(), "history": []}
            asyncio.create_task(inactivity_monitor(user_id, session_id, project_id, actual_user_id))
            greeting_response = get_whatsapp_response("Main Menu")
            response_data["text"] = greeting_response["message"]
            response_data["llm"] = greeting_response["message"]
            response_data["function_response_id"] = 1
            response_data["functin_response"] = greeting_response.get("buttons", [])

            # Add media_id if present in greeting response
            if "url" in greeting_response:
                response_data["url"] = greeting_response["url"]

        else:
            logger.info(f"🔍 Processing non-greeting prompt: '{prompt}'")

            # Handle Meta form submission
            try:
                raw_form_data = json.loads(prompt)

                # Check if this is a form submission
                if isinstance(raw_form_data, dict) and ('flow_token' in raw_form_data or
                    any(field in raw_form_data for field in ['name', 'mobile_number', 'email', 'service_type'])):
                    tag = "Form Submission"
                    TAGGING[user_id].append({"Tag": "Form Submission", "message": prompt})
                    logger.info(f"🔍 Detected form submission: {raw_form_data}")

                    # Normalize form data
                    form_data = {}
                    for key, value in raw_form_data.items():
                        form_data[key] = value

                    # Handle phone and mobile_number
                    if 'phone' in raw_form_data:
                        if 'mobile_number' in raw_form_data:
                            form_data['alternate_number'] = raw_form_data['phone']
                            logger.info(f"🔍 Using phone {raw_form_data['phone']} as alternate number")
                        else:
                            form_data['mobile_number'] = raw_form_data['phone']
                            logger.info(f"🔍 Using phone {raw_form_data['phone']} as mobile number")

                    # Normalize other keys
                    for key, value in raw_form_data.items():
                        if key == 'phone': 
                            continue
                        normalized_key = normalize_field_name(key)
                        if normalized_key not in form_data or key == normalized_key:
                            form_data[normalized_key] = value

                    logger.info(f"🔍 Normalized form data: {form_data}")
                    
                    # CRITICAL FIX: Add user_id to form_data for phone/vehicle extraction
                    form_data['user_id'] = user_id
                    logger.info(f"✅ Added user_id to form_data: {user_id}")

                    # Identify form type
                    form_type = identify_form_type(form_data)
                    logger.info(f"🔍 Form type identified: {form_type}")

                    # Store in Google Sheets
                    success = store_meta_form_data(form_data, form_type, user_id=user_id)
                    
                    # Store in Database (for service bookings)
                    if form_type in ['book_service', 'service_form'] and success:
                        try:
                            # Parse user ID for database operations
                            actual_user_id, session_id, project_id = user_id.split('_', 2)
                            
                            # Helper function to parse date
                            def parse_date(date_str):
                                if not date_str or date_str == 'N/A':
                                    return None
                                try:
                                    from datetime import datetime
                                    # Try different date formats
                                    for fmt in ['%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%m/%d/%Y']:
                                        try:
                                            return datetime.strptime(date_str, fmt).date()
                                        except ValueError:
                                            continue
                                    return None
                                except Exception as e:
                                    logger.debug(f"Date parsing failed: {e}")
                                    return None
                            
                            # Helper function to parse time
                            def parse_time(time_str):
                                if not time_str or time_str == 'N/A':
                                    return None
                                try:
                                    from datetime import datetime
                                    # Try different time formats
                                    for fmt in ['%H:%M', '%H:%M:%S', '%I:%M %p', '%I:%M:%S %p']:
                                        try:
                                            return datetime.strptime(time_str, fmt).time()
                                        except ValueError:
                                            continue
                                    return None
                                except Exception as e:
                                    logger.debug(f"Time parsing failed: {e}")
                                    return None                            
                        except Exception as db_error:
                            logger.error(f"❌ Database error while storing service booking: {db_error}")
                            # Don't fail the entire process if database storage fails
                            pass
                    
                    # Prepare thank-you message
                    if success:
                        name = form_data.get('name', 'Customer')
                        mobile = form_data.get('mobile_number', 'N/A')
                    
                        if form_type == 'Insurance':
                            thank_you_message = (
                                f"🙏 **Thank you {name}!**\n\n"
                                f"📋 We've received your details. Our expert advisor will call you shortly to share your best quote and guide you through the next steps.\n\n"
                                f"💡 We're here to make insurance easy and hassle-free!"
                            )
                        elif form_type == 'complaint_registration':
                             thank_you_message = (
                                f"🙏 **Thank you {name}!**\n\n"
                                f"📋 We've received your complaint details. Our support team will review your concern and get back to you shortly.\n\n"
                                f"💡 We value your feedback and are committed to resolving your issue."
                            )
                        elif form_type in ['Request Call Back', 'request_call_back','Request call back','Request a CallBack']:
                            thank_you_message = (
                                f"🙏 Thank you {name} !\n\n"
                                f"📞 Our team will callback you soon.")

                        elif form_type in ['test drive form','book_test_drive', 'Test Drive Booking','test_drive_booking']:
                            thank_you_message = (
                                f"✅ Thank you {name} ! You are all set.\n\n"
                               f" Our executive will reach out shortly to confirm your test drive schedule."
                            )

                        elif form_type in ['book_service', 'service_form']:
                            # Service form
                            thank_you_message = (
                                f"✅ Thank You {name} !\n\n"
                                f"🛠️ Your service booking request has been generated.\n\n"
                                f"📞 Our service representative will contact you shortly."
                            )
                        elif form_type == 'service_feedback_form':
                            # Feedback form with rating-based messages
                            rating = form_data.get('Choose_one', form_data.get('choose_one', 'N/A'))
                            
                            if rating in ['5', '4']:
                                thank_you_message = (
                                    "🙏 Thank you so much!\n"
                                    "🌟 We're always striving for excellence, and your feedback helps us improve."
                                )
                            elif rating in ['3', '2', '1','0']:
                                thank_you_message = (
                                    "😔 We regret the inconvenience caused.\n\n"
                                    "📞 Our Customer Relations team will get back to you shortly."
                                )
                            else:
                                thank_you_message = (
                                    f"✅ **Feedback Submitted Successfully!**\n\n"
                                    f"🎉 Thank you, {name}!\n\n"
                                    f"📋 **Your Details:**\n• Name: {name}\n• Mobile: {mobile}\n\n"
                                    f"💬 **What's Next:**\n• Our team will review your feedback\n• We'll work to improve your experience\n\n📞 **Need Help?** Call us: +91-XXXXXXXXXX\n\n🙏 Thank you for your valuable feedback!"
                                )
                        elif form_type == 'sales_feedback_form':
                            # Feedback form with rating-based messages
                            rating = form_data.get('Choose_one', form_data.get('choose_one', 'N/A'))
                            
                            if rating in ['5', '4']:
                                thank_you_message = (
                                    "🙏 Thank you so much!\n"
                                    "🌟 We're always striving for excellence, and your feedback helps us improve."
                                )
                            elif rating in ['3', '2', '1','0']:
                                thank_you_message = (
                                    "😔 We regret the inconvenience caused.\n\n"
                                    "📞 Our Customer Relations team will get back to you shortly."
                                )
                            else:
                                thank_you_message = (
                                    f"✅ **Feedback Submitted Successfully!**\n\n"
                                    f"🎉 Thank you, {name}!\n\n"
                                    f"💬 **What's Next:**\n• Our team will review your feedback\n• We'll work to improve your experience\n\n📞 **Need Help?** Call us: +91-XXXXXXXXXX\n\n🙏 Thank you for your valuable feedback!"
                                )
                        elif form_type in ['driving_school']:
                            # Service form
                            addr = os.getenv("SHOWROOM_ADDRESS", "our showroom")
                            contact = os.getenv("SHOWROOM_PHONE", "contact us")
                            thank_you_message = (
                                f"🙏 Thank you for your interest in joining our Driving School!\n\n"
                                f"📞 We will contact you soon.\n\n"
                                f"🏢 Address: {addr}\n\n"
                                f"📱 Contact: {contact}"
                            )
                        elif form_type in ['speak_executive','Speak To Executive']:
                            thank_you_message = (
                                f"🙏 Thank you for your interest in joining our Driving School!\n\n"
                                f"📞 We will contact you soon.\n\n")
                        elif form_type in ['sell_old_car','Sell Old Car']:
                            thank_you_message = (
                                f"🙏 Thank you for your interest in selling your old car!\n\n"
                                f"📞 We will contact you soon.\n\n")
                        elif form_type in ['finance_team','Talk to Finance Team']:
                            thank_you_message = (
                                f"🙏 Thank you for your interest in our Finance Team!\n\n"
                                f"📞 We will contact you soon.\n\n")
                        elif form_type in[ 'apply_car_loan','Apply for Car Loan']:
                            thank_you_message = (
                                f"🙏 Thank you for your interest in applying for a car loan!\n\n"
                                f"📞 We will contact you soon.\n\n") 
                            
                        elif form_type in ['EMI Options', 'emi_options','EMI_Options']:
                            thank_you_message = (
                                f"🙏 Thank you for your interest in EMI Options!\n\n"
                                f"📞 We will contact you soon.\n\n")

                        elif form_type == 'booking_campain':
                            thank_you_message = (
                                f"✅ **Inquiry Submitted Successfully!**\n\n"
                                f"🎉 Thank you, {name}!\n\n"
                                f"📞 **What's Next:**\n• Our team will contact you within 24 hours\n• We'll assist you with your automotive needs\n\n📞 **Need Help?** Call us: +91 6292215449\n\n🙏 Thank you for choosing our Cars!"
                            )
                        else:
                            # Default general inquiry form
                            thank_you_message = (
                                f"✅ **Inquiry Submitted Successfully!**\n\n"
                                f"🎉 Thank you, {name}!\n\n"
                                f"📞 **What's Next:**\n• Our team will contact you within 24 hours\n• We'll assist you with your automotive needs\n\n📞 **Need Help?** Call us: +91 6292215449\n\n🙏 Thank you for choosing our Cars!"
                            )

                        # Set response
                        response_data["text"] = thank_you_message
                        response_data["llm"] = thank_you_message
                        response_data["function_response_id"] = 1
                        response_data["functin_response"] = []

                        logger.info(f"✅ Form submission processed successfully for {name}")

                    else:
                        # Submission failed
                        error_message = (
                            "**Submission Failed**\n\n"
                            "My wires got crossed for a second. Give it another shot!\n\n"
                            f" Or ring us up:📞 {os.getenv('SHOWROOM_PHONE', '+91-XXXXXXXXXX')}."
                        )
                        response_data["text"] = error_message
                        response_data["llm"] = error_message
                        response_data["function_response_id"] = 1
                        response_data["functin_response"] = []
                        logger.error(f"❌ Form submission failed for {form_data.get('name', 'Customer')}")

                    # Return early for form submissions
                    return JSONResponse(content={
                        'generated_text': response_data["text"],
                        "function_response_id": response_data["function_response_id"],
                        'functin_response': response_data["functin_response"]
                    })

            except (json.JSONDecodeError, TypeError):
                # Not a JSON form submission, continue with normal processing
                pass

            # ============================================================
            # Check for Insurance Renewal Flow FIRST (from template buttons)
            # ============================================================
            insurance_flow_response = handle_insurance_renewal_flow(prompt, user_id)
            if insurance_flow_response:
                logger.info(f"🔔 Insurance renewal flow handled for {user_id}")
                tag = insurance_flow_response.get("tag", "Insurance Renewal")
                TAGGING[user_id].append({"Tag": tag, "message": prompt})
                
                response_data["text"] = insurance_flow_response["text"]
                response_data["llm"] = insurance_flow_response["text"]
                if insurance_flow_response.get("buttons"):
                    response_data["function_response_id"] = 1
                    response_data["functin_response"] = insurance_flow_response["buttons"]
                else:
                    response_data["function_response_id"] = ""
                    response_data["functin_response"] = []
                
                # Return early for insurance flow
                return JSONResponse(content={
                    'generated_text': response_data["text"],
                    "function_response_id": response_data["function_response_id"],
                    'functin_response': response_data["functin_response"]
                })

            # Check for live agent requests FIRST (highest priority)
            prompt_lower = prompt.lower()
            live_agent_keywords = ['live agent', 'liveagent', 'handover', 'human agent', 'real agent', 'actual agent','connect me','connect to agent','connect to live agent','connect to liveagent','connect to human agent','connect to real agent','connect to actual agent','connect to connect','connect to transfer','connect to speak','connect to talk']
            connect_keywords = [ 'transfer', 'speak', 'talk']
            
            # Check if it's a live agent request
            is_live_agent_request = (
                any(keyword in prompt_lower for keyword in live_agent_keywords) or
                (any(connect_word in prompt_lower for connect_word in connect_keywords) and 'agent' in prompt_lower)
            )
            
            if is_live_agent_request:
                logger.info(f"🤝 Live agent request detected: '{prompt}'")
                print(f"live agent status iside identifier : {liveagent_status}")
                tag = "Live Agent Request"
                TAGGING[user_id].append({"Tag": "Live Agent Request", "message": prompt})


                try:
                    # Get user language and convert to API code
                    lang_code = language_service.get_language_code_for_api(user_language)
                    updateStatus = update_handover(str(project_id), actual_user_id, True, lang_code)
                    print("updateStatus = ", updateStatus)
                    response_data["text"] = "Agent Handover completed. Kindly wait..."
                    response_data["functin_response"] = ""
                    response_data["llm"] = f"{response_data['text']}"
                except Exception as e:
                    print(f"Error in live agent handover: {e}")

            elif prompt in ['Check menu', 'check menu', 'Check Menu', 'check Menu']:
                # Check if user is new when accessing menu
                is_new_user = actual_user_id not in KNOWN_USERS
                
                if is_new_user:
                    KNOWN_USERS.add(actual_user_id)
                    print(f"[INFO] New user detected via menu access: {actual_user_id}")
                    
                    # Log new user in Google Sheets
                    if gs_sheet:
                        try:
                            gs_sheet.append_row([actual_user_id, prompt, datetime.now().strftime('%Y-%m-%d %H:%M:%S')])
                            print(f"[INFO] New user logged to Google Sheets: {actual_user_id}")
                        except Exception as e:
                            print(f"[WARNING] Failed to log new user: {e}")
                
                tag = "Main Menu"
                SESSION_ID[user_id] = {"last_activity": datetime.now(), "history": []}  # reset session
                greeting_response = get_whatsapp_response("Main Menu")
                response_data["text"] = greeting_response["message"]
                response_data["llm"] = greeting_response["message"]
                response_data["function_response_id"] = 1
                response_data["functin_response"] = greeting_response.get("buttons", [])

                # Add media_id if present in greeting response
                if "url" in greeting_response:
                    response_data["url"] = greeting_response["url"]
                    
            # Check for comparison queries SECOND (high priority)
            elif is_comparison_query(prompt):
                tag = "Comparison Query"
                TAGGING[user_id].append({"Tag": "Comparison Query", "message": prompt})

                # Try to generate detailed comparison using cars data
                detailed_comparison = generate_detailed_comparison_response(prompt)
                if detailed_comparison:
                    response_data["text"] = detailed_comparison
                    response_data["llm"] = detailed_comparison

                    # Add comparison buttons
                    comparison_buttons = generate_comparison_buttons(prompt)
                    if comparison_buttons:
                        response_data["functin_response"] = comparison_buttons
                        response_data["function_response_id"] = 1
                else:
                    response_data["text"] = "I tried comparing those cars, but they drove off before I could catch ’em. Try another pair?"
                    response_data["llm"] = response_data["text"]

            # Check if it's a car-specific action request (format: "CarName|Action")
            elif "|" in prompt:
                logger.info(f"🔧 Detected car-specific action format: '{prompt}'")
                parts = prompt.split("|", 1)
                if len(parts) == 2:
                    car_name = parts[0].strip()
                    action = parts[1].strip()

                    logger.info(f"🚗 Car-specific action: {car_name} -> {action}")

                    # Try to handle car-specific action using new car data system
                    car_response = get_car_response_with_media_id(car_name, action, user_id)

                    if car_response:
                        response_data["text"] = car_response["message"]
                        response_data["llm"] = car_response["message"]
                        response_data["function_response_id"] = 1
                        response_data["functin_response"] = car_response.get("buttons", [])

                        # Add media_id if present
                        if "url" in car_response:
                            response_data["url"] = car_response["url"]

                        logger.info(f"✅ Found car action using new system: {car_name} -> {action}")
                    else:
                        # Fall through to regular flow if car-specific action fails
                        whatsapp_response = check_whatsapp_flow_match(prompt, user_id)
                        if whatsapp_response:
                            response_data["text"] = whatsapp_response["message"]
                            response_data["llm"] = whatsapp_response["message"]
                            response_data["function_response_id"] = 1
                            response_data["functin_response"] = whatsapp_response.get("buttons", [])
                            # Add media_id if present in whatsapp response
                            if "url" in whatsapp_response:
                                response_data["url"] = whatsapp_response["url"]
                else:
                    # Invalid format, fall through to regular flow
                    whatsapp_response = check_whatsapp_flow_match(prompt, user_id)
                    if whatsapp_response:
                        response_data["text"] = whatsapp_response["message"]
                        response_data["llm"] = whatsapp_response["message"]
                        response_data["function_response_id"] = 1
                        response_data["functin_response"] = whatsapp_response.get("buttons", [])
                        # Add media_id if present in whatsapp response
                        if "url" in whatsapp_response:
                            response_data["url"] = whatsapp_response["url"]
            else:
                logger.info(f"🔍 Processing regular prompt (no | format): '{prompt}'")

                # Check for capacity-based queries FIRST (highest priority)
                prompt_lower = prompt.lower()

                # Check for specific vehicle type queries SECOND (high priority)
                if detect_vehicle_type_query(prompt_lower):
                    vehicle_type = detect_vehicle_type_query(prompt_lower)
                    logger.info(f"🚗 {vehicle_type.upper()} query detected: '{prompt}' - using search_cars for {vehicle_type} filtering")
                    tag = f"{vehicle_type.upper()} Query"
                    TAGGING[user_id].append({"Tag": f"{vehicle_type.upper()} Query", "message": prompt})
                    # Use search_cars to filter specific vehicle type
                    result = search_cars(vehicle_type)
                    if result["status"] == "success" and result["cars"]:
                        formatted_response = utility.format_search_results_message(result)
                        response_data["text"] = formatted_response["message"]
                        response_data["llm"] = formatted_response["message"]
                        response_data["function_response_id"] = 1
                        response_data["functin_response"] = formatted_response.get("buttons", [])
                    else:
                        response_data["text"] = f"Uh-oh… our {vehicle_type}s have gone missing. Until they come back, check out our full car lineup!"
                        response_data["llm"] = response_data["text"]
                        # Fallback to all cars
                        all_cars_result = get_all_cars()
                        if all_cars_result["status"] == "success":
                            formatted_response = utility.format_all_cars_message(all_cars_result)
                            response_data["function_response_id"] = 1
                            response_data["functin_response"] = formatted_response.get("buttons", [])

                # Check for service-related queries
                elif any(pattern in prompt_lower for pattern in ['i want to book a service', 'book a service', 'book service for car-user_click_2', 'i need a service', 'i want service', 'need service', 'book service for car', 'user_click-2', 'user_clicked_2', 'book service for car-user_clicked_2']):
                    logger.info(f"🔧 Service query detected: '{prompt}' - routing to Book a Service flow")
                    tag = "Service Query"
                   
                    # Custom payload construction
                    IST = timezone(timedelta(hours=5, minutes=30))
                    date_str = datetime.now(IST).strftime("%Y-%m-%d")
                    func_response = [
                        {
                            "message": "Surely Please fill the below details",
                            "flow_cta": "Book Service",
                            "data": [{"form_id": "1164248048954281"}],
                            "data_type": "form",
                            "flow_action_payload": {
                                "screen": "WELCOME_SCREEN",
                                "data": {
                                    "min_date": date_str
                                }
                            }
                        }
                    ]
                   
                    response_data["text"] = "Surely Please fill the below details"
                    response_data["llm"] = response_data["text"]
                    response_data["function_response_id"] = 1
                    # Use format_payload_to_string if necessary for logging or specific button formats,
                    # but here assigning directly to functin_response as per standard flow structure,
                    # mimicking how the user requested example used 'functin_response'.
                    response_data["functin_response"] = func_response

                # Check for test drive queries
                elif any(pattern in prompt_lower for pattern in ['i want to book a test drive', 'i want test drive', 'i want to test drive']):
                    logger.info(f"🚗 Test drive query detected: '{prompt}' - routing to Book a Test Drive flow")
                    tag = "Test Drive Query"
                    base_response = get_whatsapp_response("Book a Test Drive", user_id)
                    if base_response:
                        response_data["text"] = base_response["message"]
                        response_data["llm"] = base_response["message"]
                        response_data["function_response_id"] = 1
                        response_data["functin_response"] = base_response.get("buttons", [])
                        if "url" in base_response:
                            response_data["url"] = base_response["url"]
                    else:
                        logger.warning("❌ Test drive flow not found, falling back to LLM")

                # Check for call back queries
                elif any(pattern in prompt_lower for pattern in ['i want a call back', 'i need a call back', 'i want call back']):
                    logger.info(f"📞 Call back query detected: '{prompt}' - routing to Request a Call Back flow")
                    tag = "Call Back Query"
                    base_response = get_whatsapp_response("Request a Call Back", user_id)
                    if base_response:
                        response_data["text"] = base_response["message"]
                        response_data["llm"] = base_response["message"]
                        response_data["function_response_id"] = 1
                        response_data["functin_response"] = base_response.get("buttons", [])
                        if "url" in base_response:
                            response_data["url"] = base_response["url"]
                    else:
                        logger.warning("❌ Call back flow not found, falling back to LLM")

                else:
                    # PRIORITY: Check for conversational form triggers first
                    prompt_lower = prompt.lower().strip()

                    # Prevent form looping by detecting post-submission responses
                    post_submission_phrases = [
                        'thank you', 'thanks', 'ok', 'okay', 'got it', 'received', 'submitted',
                        'done', 'completed', 'finished', 'great', 'good', 'perfect', 'excellent',
                        'appreciate', 'wonderful', 'awesome', 'nice', 'cool', 'fine'
                    ]

                    # Skip conversational triggers if user seems to be responding to a form submission
                    if any(phrase in prompt_lower for phrase in post_submission_phrases):
                        logger.info(f"🚫 Skipping conversational triggers - detected post-submission response: '{prompt}'")
                    else:
                        # Conversational triggers
                        buy_used_car_keywords = ["buy", "want", "need", "looking", "purchase"]
                        buy_used_car_targets = ["used car", "old car", "second hand car", "pre owned car"]

                        sell_used_car_keywords = ["sell", "want to sell", "looking to sell", "need to sell"]
                        sell_used_car_targets = ["my car", "my vehicle"]

                        purchase_accessories_keywords = ["buy", "want", "need", "looking", "purchase"]
                        purchase_accessories_targets = ["car accessories", "vehicle accessories", "accessories"]

                        def matches_triggers(prompt: str, keywords: list, targets: list) -> bool:
                            """Check if a user prompt matches conversational triggers."""
                            return any(k in prompt for k in keywords) and any(t in prompt for t in targets)

                        # Sell Used Cars
                        if matches_triggers(prompt_lower, sell_used_car_keywords, sell_used_car_targets):
                            logger.info(f"💰 Exchange used car conversational trigger detected: '{prompt}'")
                            tag = "Exchange Old Car"
                            whatsapp_response = get_whatsapp_response("Exchange Old Car", user_id)
                            if whatsapp_response:
                                response_data["text"] = whatsapp_response.get("message", "")
                                response_data["llm"] = whatsapp_response.get("message", "")
                                response_data["function_response_id"] = 1
                                response_data["functin_response"] = whatsapp_response.get("buttons", [])

                         # Brochure Requests
                        elif any(word in prompt_lower for word in ['brochure', 'brochures', 'pamphlet', 'catalog', 'pdf']):
                            logger.info(f"📄 Brochure request detected: '{prompt}'")
                            
                            # PRIORITY 1: First try to match the exact prompt as a WhatsApp flow step
                            # This handles multi-model brochure menus like "Fortuner SUV's Brochures", "Innova Brochures"
                            exact_brochure_response = get_whatsapp_response(prompt, user_id)
                            if exact_brochure_response and exact_brochure_response.get("status") == "success":
                                logger.info(f"📄 Exact brochure flow match found: '{prompt}'")
                                response_data["text"] = exact_brochure_response.get("message", "")
                                response_data["llm"] = exact_brochure_response.get("message", "")
                                response_data["function_response_id"] = 1
                                response_data["functin_response"] = exact_brochure_response.get("buttons", [])
                                if "url" in exact_brochure_response:
                                    response_data["url"] = exact_brochure_response["url"]
                            else:
                                # PRIORITY 2: Extract car name from the prompt and route to specific brochure
                                car_found = None
                                
                                # First try to match against CAR_NAME_MAPPINGS (handles variants like "creta nline" -> "creta NLine")
                                sorted_mapping_keys = sorted(CAR_NAME_MAPPINGS.keys(), key=len, reverse=True)
                                for mapping_key in sorted_mapping_keys:
                                    if re.search(r'\b' + re.escape(mapping_key) + r'\b', prompt_lower):
                                        car_found = CAR_NAME_MAPPINGS[mapping_key]
                                        logger.info(f"📄 Matched via mapping: '{mapping_key}' -> '{car_found}'")
                                        break
                                
                                # If not found, try canonical car names
                                if not car_found:
                                    sorted_car_names = sorted([name for name in CAR_DATA_REGISTRY.keys() if name != 'Main Menu'], key=len, reverse=True)
                                    for car_name in sorted_car_names:
                                        # Use word boundary matching to avoid substring matches (e.g., "exter" in "exterior")
                                        if re.search(r'\b' + re.escape(car_name.lower()) + r'\b', prompt_lower):
                                            car_found = car_name
                                            break
                                
                                if car_found:
                                    brochure_step = f"{car_found} Brochure"
                                    logger.info(f"📄 Routing to: {brochure_step}")
                                    whatsapp_response = get_whatsapp_response(brochure_step, user_id)
                                    if whatsapp_response:
                                        response_data["text"] = whatsapp_response.get("message", "")
                                        response_data["llm"] = whatsapp_response.get("message", "")
                                        response_data["function_response_id"] = 1
                                        response_data["functin_response"] = whatsapp_response.get("buttons", [])
                                        if "url" in whatsapp_response:
                                            response_data["url"] = whatsapp_response["url"]
                                else:
                                    logger.warning("❌ No car name found in brochure request - showing generic menu")
                                    # Fallback to generic brochure menu
                                    generic_brochure_response = get_whatsapp_response("Sales", user_id)
                                    if generic_brochure_response and generic_brochure_response.get("status") == "success":
                                        # Override the default "Sales" message for this context
                                        custom_message = "Please select a car model to view its brochure:"
                                        response_data["text"] = custom_message
                                        response_data["llm"] = custom_message
                                        response_data["function_response_id"] = 1
                                        response_data["functin_response"] = generic_brochure_response.get("buttons", [])

                        # Gallery/Image Requests  
                        elif any(word in prompt_lower for word in ['gallery', 'galleries', 'image', 'images', 'photo', 'photos', 'picture', 'pictures', 'interior', 'exterior']):
                            logger.info(f"📸 Gallery/Image request detected: '{prompt}'")
                            # Extract car name - use word boundary matching to avoid substring matches
                            car_found = None
                            
                            # First try to match against CAR_NAME_MAPPINGS (handles variants like "creta nline" -> "creta NLine")
                            sorted_mapping_keys = sorted(CAR_NAME_MAPPINGS.keys(), key=len, reverse=True)
                            for mapping_key in sorted_mapping_keys:
                                if re.search(r'\b' + re.escape(mapping_key) + r'\b', prompt_lower):
                                    car_found = CAR_NAME_MAPPINGS[mapping_key]
                                    logger.info(f"📸 Matched via mapping: '{mapping_key}' -> '{car_found}'")
                                    break
                            
                            # If not found, try canonical car names
                            if not car_found:
                                sorted_car_names = sorted([name for name in CAR_DATA_REGISTRY.keys() if name != 'Main Menu'], key=len, reverse=True)
                                for car_name in sorted_car_names:
                                    # Use word boundary matching to avoid substring matches (e.g., "exter" in "exterior")
                                    if re.search(r'\b' + re.escape(car_name.lower()) + r'\b', prompt_lower):
                                        car_found = car_name
                                        break
                            
                            if car_found:
                                # Get car data to find actual keys
                                car_data = get_car_data_by_name(car_found)
                                
                                # Determine which type of images (interior/exterior/gallery)
                                if 'interior' in prompt_lower:
                                    # Find actual interior key
                                    interior_keys = [k for k in car_data.keys() if "interior" in k.lower()]
                                    image_step = interior_keys[0] if interior_keys else f"{car_found} Interior"
                                    logger.info(f"📸 Routing to: {image_step}")
                                elif 'exterior' in prompt_lower:
                                    # Find actual exterior key
                                    exterior_keys = [k for k in car_data.keys() if "exterior" in k.lower()]
                                    image_step = exterior_keys[0] if exterior_keys else f"{car_found} Exterior"
                                    logger.info(f"📸 Routing to: {image_step}")
                                else:
                                    # Find actual gallery key
                                    gallery_keys = [k for k in car_data.keys() if "gallery" in k.lower()]
                                    image_step = gallery_keys[0] if gallery_keys else f"{car_found} Gallery"
                                    logger.info(f"📸 Routing to: {image_step}")
                                
                                
                                # Set car context first
                                set_user_context(user_id, car_found)
                                whatsapp_response = get_whatsapp_response(image_step, user_id)
                                if whatsapp_response:
                                    response_data["text"] = whatsapp_response.get("message", "")
                                    response_data["llm"] = whatsapp_response.get("message", "")
                                    response_data["function_response_id"] = 1
                                    response_data["functin_response"] = whatsapp_response.get("buttons", [])
                                    if "url" in whatsapp_response:
                                        response_data["url"] = whatsapp_response["url"]
                            else:
                                logger.warning("❌ No car name found in gallery request")

                        # Purchase Accessories / Car Loan
                        elif matches_triggers(prompt_lower, purchase_accessories_keywords, purchase_accessories_targets):
                            logger.info(f"🏦 Apply for Car Loan conversational trigger detected: '{prompt}'")
                            tag = "Apply for Car Loan"
                            whatsapp_response = get_whatsapp_response("Apply for Car Loan", user_id)
                            if whatsapp_response:
                                response_data["text"] = whatsapp_response.get("message", "")
                                response_data["llm"] = whatsapp_response.get("message", "")
                                response_data["function_response_id"] = 1
                                response_data["functin_response"] = whatsapp_response.get("buttons", [])

                    # If no conversational triggers matched, continue with other processing
                    if not response_data["text"]:
                        # Check if the prompt matches any WhatsApp flow step directly
                        logger.info(f"🔍 Checking WhatsApp flow match for: '{prompt}'")
                        whatsapp_response = check_whatsapp_flow_match(prompt, user_id)
                        if whatsapp_response:
                            logger.info(f"✅ Found WhatsApp flow match for: '{prompt}'")
                            
                            # Set tag based on prompt - prioritize car queries
                            if tag == "Others" or tag == "Comparison Query":
                                # Check if it's a car name query - use word boundary matching
                                car_names = [name.lower() for name in CAR_DATA_REGISTRY.keys() if name != 'Main Menu']
                                car_mappings = list(CAR_NAME_MAPPINGS.keys())
                                
                                # Use word boundary matching to avoid substring matches
                                is_car_query = any(re.search(r'\b' + re.escape(car) + r'\b', prompt.lower()) for car in car_names) or \
                                              any(re.search(r'\b' + re.escape(mapping) + r'\b', prompt.lower()) for mapping in car_mappings)
                                
                                # Check tag_it first for specific mapping (e.g., glanza -> vehicle_query)
                                mapped_tag = tag_it.get(prompt.lower())
                                
                                if mapped_tag:
                                    tag = mapped_tag
                                elif is_car_query:
                                    # Find which car matched for specific tagging
                                    matched_car = next((car for car in car_names if car in prompt.lower()), None)
                                    if not matched_car:
                                        matched_mapping = next((mapping for mapping in car_mappings if mapping in prompt.lower()), None)
                                        if matched_mapping:
                                           matched_car = CAR_NAME_MAPPINGS.get(matched_mapping)

                                    if matched_car:
                                        tag = f"{matched_car.title()} Query"
                                    else:
                                        tag = "Car Query"
                                else:
                                    tag = "WhatsApp Flow"
                                    
                                # Append to TAGGING to ensure it's recorded and not overwritten by history
                                if user_id not in TAGGING:
                                    init_tagging(user_id)
                                TAGGING[user_id].append({"Tag": tag, "message": prompt})

                            # Enhance WhatsApp responses with explanatory text if missing
                            # Handle both programmatic responses (text/functin_response) and traditional (message/buttons)
                            if "text" in whatsapp_response and "functin_response" in whatsapp_response:
                                # Programmatic response (e.g., service booking with date)
                                response_data["text"] = whatsapp_response.get("text", "")
                                response_data["llm"] = whatsapp_response.get("text", "")
                                response_data["function_response_id"] = whatsapp_response.get("function_response_id", "1")
                                response_data["functin_response"] = whatsapp_response.get("functin_response", [])
                            else:
                                # Traditional response (message/buttons)
                                whatsapp_message = whatsapp_response.get("message", "")
                                response_data["text"] = whatsapp_message
                                response_data["llm"] = whatsapp_message
                                response_data["function_response_id"] = 1
                                response_data["functin_response"] = whatsapp_response.get("buttons", [])
                            
                            # Add media_id if present
                            if "url" in whatsapp_response:
                                response_data["url"] = whatsapp_response["url"]
                        else:
                            logger.info(f"❌ No WhatsApp flow match found for: '{prompt}'")

                            # Check for budget queries first
                            prompt_lower = prompt.lower()

                            # Check for explicit budget keywords
                            explicit_budget = any(phrase in prompt_lower for phrase in ['under', 'from', 'budget', 'starting', 'below', 'above', 'between', 'within', 'maximum', 'minimum']) and any(price_word in prompt_lower for price_word in ['lakh', 'lakhs', 'l'])

                            # Check for implicit budget patterns
                            implicit_budget = any(phrase in prompt_lower for phrase in ['i have', 'my budget is', 'budget of']) and any(price_word in prompt_lower for price_word in ['lakh', 'lakhs', 'l']) and any(vehicle_word in prompt_lower for vehicle_word in ['car', 'suv', 'truck', 'van', 'bus', 'vehicle'])

                            if explicit_budget or implicit_budget:
                                budget_result = handle_universal_budget_query(prompt, user_id)
                                tag = "Budget Query"
                                TAGGING[user_id].append({"Tag": "Budget Query", "message": prompt})

                                if budget_result:
                                    budget_type = "Explicit" if explicit_budget else "Implicit"
                                    logger.info(f"✅ {budget_type} budget query match: '{prompt}'")
                                    response_data["text"] = budget_result["message"]
                                    response_data["llm"] = budget_result["message"]
                                    response_data["function_response_id"] = 1
                                    response_data["functin_response"] = budget_result.get("buttons", [])
                                else:
                                    logger.warning(f"⚠️ Budget query detected but handler returned None: '{prompt}'")
                                    # Fall through to universal vehicle handler
                                    universal_vehicle_response = handle_universal_vehicle_query(prompt, user_id)
                                    if universal_vehicle_response:
                                        logger.info(f"✅ Found universal vehicle match for: '{prompt}'")
                                        response_data["text"] = universal_vehicle_response["message"]
                                        response_data["llm"] = universal_vehicle_response["message"]
                                        response_data["function_response_id"] = 1
                                        response_data["functin_response"] = universal_vehicle_response.get("buttons", [])
                            else:
                                # Use Universal Vehicle Query Handler - works for ALL vehicle types
                                universal_vehicle_response = handle_universal_vehicle_query(prompt, user_id)
                                if universal_vehicle_response:
                                    logger.info(f"✅ Found universal vehicle match for: '{prompt}'")
                                    response_data["text"] = universal_vehicle_response["message"]
                                    response_data["llm"] = universal_vehicle_response["message"]
                                    response_data["function_response_id"] = 1
                                    response_data["functin_response"] = universal_vehicle_response.get("buttons", [])
                                else:
                                    # No specific handlers matched - call AI model for conversational queries
                                    logger.info(f"🤖 No specific handlers matched, calling AI for: '{prompt}'")

                                    if client is None:
                                        response_data["text"] = "Service Temporarily Unavailable \n\n My circuits got tangled. I’ll be back shortly—try again later!"
                                        response_data["llm"] = response_data["text"]
                                    else:
                                        try:
                                            # Create chat session using client.chats.create
                                            # We need to pass system_instruction and tools configuration here
                                            chat = client.chats.create(
                                                model="gemini-2.5-flash",
                                                config=types.GenerateContentConfig(
                                                    system_instruction=system_prompt,
                                                    tools=[types.Tool(function_declarations=TOOL_DEF[0]['function_declarations'])],
                                                    temperature=0.7
                                                ),
                                                history=SESSION_ID[user_id]["history"]
                                            )
                                            response = chat.send_message(prompt)

                                            # Initialize token counts
                                            query_token_count = 0
                                            llm_token_count = 0

                                            # Extract token counts
                                            if response.usage_metadata:
                                                query_token_count = response.usage_metadata.prompt_token_count
                                                llm_token_count = response.usage_metadata.candidates_token_count
                                                total_token_count = response.usage_metadata.total_token_count
                                                logger.info(f"🔢 Token usage - Input: {query_token_count}, Output: {llm_token_count}, Total: {total_token_count}")

                                            # Store the original AI text response first
                                            ai_text_response = response.text if response.text else ""

                                            # Set default response
                                            response_data["text"] = ai_text_response
                                            response_data["llm"] = ai_text_response
                                                
                                            # Set tag for AI response if not already set
                                            if tag == "Others":
                                                tag = "AI Response"

                                            # Process function calls from AI
                                            # New SDK provides function_calls as a list property on the response
                                            function_calls = response.function_calls

                                            if function_calls:
                                                for fc in function_calls:
                                                    fn = fc.name
                                                    args = dict(fc.args) if fc.args else {}
                                                    logger.info(f"🔧 AI function call: {fn} with args: {args}")
                                                    # Process only the first function call for now as per original logic structure
                                                    # (Or loop if multiple supported, but original logic handled one 'part')


                                                    if fn == "get_all_cars":
                                                        logger.info("🚗 Calling get_all_cars() function")
                                                        result = get_all_cars()
                                                        logger.info(f"🚗 get_all_cars() result: status={result.get('status')}, cars_count={len(result.get('cars', []))}")

                                                        if result["status"] == "success" and result["cars"]:
                                                            logger.info("✅ get_all_cars() success - formatting response")
                                                            # Format the response with interactive buttons
                                                            formatted_response = format_all_cars_message(result)
                                                            functin_response = formatted_response["message"]

                                                            # WhatsApp has a 10-item limit, so show categories instead of all cars
                                                            total_cars = len(result["cars"])
                                                            if total_cars > 10:
                                                                logger.info(f"🔧 {total_cars} cars exceed WhatsApp limit (10), showing categories instead")
                                                                # Create category selection buttons
                                                                whatsapp_buttons = [{
                                                                    "data": ["Cars"],
                                                                    "data_type": "list",
                                                                    "message": "Choose a dealership category:"
                                                                }]
                                                            else:
                                                                # Show all cars if within limit
                                                                car_names = [car.get('name', 'Unknown Car') for car in result["cars"]]
                                                                logger.info(f"🔧 Creating WhatsApp buttons for {len(car_names)} cars: {car_names[:3]}...")
                                                                whatsapp_buttons = [{
                                                                    "data": car_names,
                                                                    "data_type": "list",
                                                                    "message": "📋 Select a car for details:"
                                                                }]
                                                            
                                                            # Override the buttons from utility.py
                                                            formatted_response["buttons"] = whatsapp_buttons

                                                            # Combine AI explanation with function response
                                                            if ai_text_response.strip():
                                                                combined_response = f"{ai_text_response}\n\n{functin_response}"
                                                            else:
                                                                combined_response = functin_response

                                                            logger.info(f"🔧 Setting response_data text to: {combined_response[:100]}...")
                                                            response_data["text"] = combined_response
                                                            response_data["llm"] = combined_response
                                                            function_calls_processed = True
                                                            
                                                            # Always show buttons for all cars to ensure WhatsApp flow works
                                                            if formatted_response.get("buttons"):
                                                                logger.info(f"🔧 Setting response_data buttons: {len(formatted_response['buttons'])} buttons")
                                                                response_data["function_response_id"] = 1
                                                                response_data["functin_response"] = formatted_response["buttons"]
                                                                
                                                        else:
                                                            logger.warning(f"❌ get_all_cars() failed: status={result.get('status')}, cars={len(result.get('cars', []))}")
                                                            functin_response = "No cars available right now — they all went for a joyride without us."
                                                            response_data["text"] = functin_response
                                                            response_data["llm"] = functin_response

                                                    elif fn == "search_cars":
                                                        query = args.get("query", "")
                                                        logger.info(f"🔍 AI calling search_cars with query: '{query}'")

                                                        # Use AI-powered search
                                                        result = search_cars(query)

                                                        if result["status"] == "success" and result["cars"]:
                                                            formatted_response = utility.format_search_results_message(result)
                                                            functin_response = formatted_response["message"]

                                                            # Handle WhatsApp 10-item limit for search results
                                                            if formatted_response.get("buttons"):
                                                                buttons = formatted_response["buttons"]
                                                                if buttons and len(buttons) > 0:
                                                                    car_list = buttons[0].get("data", [])
                                                                    if len(car_list) > 10:
                                                                        logger.info(f"🔧 Search results ({len(car_list)} items) exceed WhatsApp limit, showing top 10")
                                                                        # Show top 10 results
                                                                        top_cars = car_list[:10]
                                                                        buttons = [{
                                                                            "data": top_cars,
                                                                            "data_type": "list",
                                                                            "message": f"Top {len(top_cars)} matches (showing first 10):"
                                                                        }]
                                                                        formatted_response["buttons"] = buttons

                                                            # Combine AI explanation with function response
                                                            if ai_text_response.strip():
                                                                combined_response = f"{ai_text_response}\n\n{functin_response}"
                                                            else:
                                                                combined_response = functin_response

                                                            response_data["text"] = combined_response
                                                            response_data["llm"] = combined_response
                                                            function_calls_processed = True
                                                            
                                                            # Always show buttons for search results to ensure WhatsApp flow works
                                                            if formatted_response.get("buttons"):
                                                                response_data["function_response_id"] = 1
                                                                response_data["functin_response"] = formatted_response["buttons"]
                                                        else:
                                                            # Let LLM handle no results naturally with search context
                                                            functin_response = f"No cars found matching '{query}'. Search criteria: {result.get('criteria', {})}"
                                                            if ai_text_response.strip():
                                                                combined_response = f"{ai_text_response}\n\n{functin_response}"
                                                            else:
                                                                combined_response = functin_response
                                                            response_data["text"] = combined_response
                                                            response_data["llm"] = combined_response

                                                    elif fn == "show_car_details":
                                                        car_id = args.get("car_id", "")
                                                        logger.info(f"🚗 AI calling show_car_details for: '{car_id}'")

                                                        # First check if this car exists in WhatsApp flow
                                                        whatsapp_car_response = check_whatsapp_flow_match(car_id, user_id)
                                                        if whatsapp_car_response:
                                                            functin_response = whatsapp_car_response.get("message", "")

                                                            # Combine AI explanation with function response
                                                            if ai_text_response.strip():
                                                                combined_response = f"{ai_text_response}\n\n{functin_response}"
                                                            else:
                                                                combined_response = functin_response

                                                            response_data["text"] = combined_response
                                                            response_data["llm"] = combined_response
                                                            response_data["function_response_id"] = 1
                                                            response_data["functin_response"] = whatsapp_car_response.get("buttons", [])
                                                            function_calls_processed = True
                                                        else:
                                                            # Fallback to car data manager
                                                            result = show_car_details_with_buttons(car_id, user_id)
                                                            functin_response = result.get("message", "")

                                                            # Combine AI explanation with function response
                                                            if ai_text_response.strip():
                                                                combined_response = f"{ai_text_response}\n\n{functin_response}"
                                                            else:
                                                                combined_response = functin_response

                                                            response_data["text"] = combined_response
                                                            response_data["llm"] = combined_response
                                                            function_calls_processed = True
                                                            
                                                            # Always show buttons for car details to ensure WhatsApp flow works
                                                            if result.get("buttons"):
                                                                response_data["function_response_id"] = 1
                                                                response_data["functin_response"] = result["buttons"]

                                                    else:
                                                        logger.warning(f"❌ Unknown AI function call: {fn}")
                                                        # Keep the AI's text response but add a note
                                                        response_data["text"] = ai_text_response + "\n\n(Note: Function call not processed)" if ai_text_response else "We received your request, but we are currently facing issues processing it. Please try again later.\n\nExplore our models by sending 'Hi' 👋"
                                                        response_data["llm"] = response_data["text"]

                                            else:
                                                # If no function calls, check if we have a text response
                                                if ai_text_response and ai_text_response.strip():
                                                    response_data["text"] = ai_text_response
                                                    response_data["llm"] = ai_text_response
                                                else:
                                                    friendly_fallback = "😊 Aww, that's sweet! While I might just be a chatbot, I'm here to help you find your perfect Kia! 🚗✨\n\nHere's what I can do for you:\n• 🚗 Show you our amazing car lineup\n• 💰 Get you the best prices\n• 📄 Send brochures instantly\n• 🚦 Book a test drive\n• 🔧 Schedule a service\n\n*Just type 'Hi' to explore!* 👋"
                                                    response_data["text"] = friendly_fallback
                                                    response_data["llm"] = response_data["text"]
                                                    # Add helpful menu buttons
                                                    response_data["function_response_id"] = 1
                                                    response_data["functin_response"] = [{
                                                        "data": ["Sales", "Service", "Download Brochure", "Book Test Drive", "Call us now"],
                                                        "data_type": "list",
                                                        "message": "What would you like to explore?"
                                                    }]
                                                
                                        except Exception as ai_error:
                                            logger.error(f"❌ Error calling AI model: {ai_error}")
                                            # Friendly error message with helpful alternatives
                                            friendly_error = "🙈 Whoops! My circuits are buzzing a bit too much right now!\n\nBut hey, no worries! Here's what you can do:\n\n🚗 **Explore Our Cars** - Type 'Show me cars'\n💰 **Check Prices** - Ask about any Kia model\n📞 **Call Us** - +91 98300 46046\n🔧 **Book Service** - Type 'Book service'\n\n*Or just say 'Hi' to start fresh!* 👋"
                                            response_data["text"] = friendly_error
                                            response_data["llm"] = response_data["text"]
                                            # Add helpful navigation buttons
                                            response_data["function_response_id"] = 1
                                            response_data["functin_response"] = [{
                                                "data": ["Sales", "Service", "Download Brochure", "Call us now"],
                                                "data_type": "list",
                                                "message": "Let me help you with something else!"
                                            }]

        # Update session history
        try:
            SESSION_ID[user_id]["last_activity"] = datetime.now()
            
            if response_data.get('llm') and user_id in SESSION_ID:
                SESSION_ID[user_id]["history"].append({
                    "role": "user",
                    "parts": [{"text": str(prompt)}]
                })
                SESSION_ID[user_id]["history"].append({
                    "role": "model",
                    "parts": [{"text": str(response_data["llm"])}]
                })
                
        except Exception as e:
            logger.error(f"Error updating session history: {e}")

        # Get tag for logging
        if user_id in TAGGING and TAGGING[user_id]:
            tag = TAGGING[user_id][-1].get("Tag", "") if isinstance(TAGGING[user_id][-1], dict) else ""
        else:
            tag = ""

        logger.info(f"🏷️ Current tag: {tag}")

        # Prepare final response
        final_response = {
            'generated_text': response_data.get("text", ""),
            'function_response_id': response_data.get("function_response_id", ""),
            'functin_response': response_data.get("functin_response", [])
        }
        
        # Add media_id to final response if it exists in response_data
        if "url" in response_data:
            final_response["url"] = response_data["url"]
    
        logger.info(f"🔍 Final response being returned: {final_response}")

        # Map LLM-suggested form JSON to proper WhatsApp flow buttons
        try:
            text_for_form = final_response.get('generated_text', '') or ''
            # Try to extract a JSON object from code fences
            form_json_match = re.search(r'```\s*json\s*(\{[^}]*\})\s*```', text_for_form, re.IGNORECASE | re.DOTALL)
            if not form_json_match:
                # Handle cases where fences are malformed
                form_json_match = re.search(r'```[^`]*(\{[^}]*\})[^`]*```', text_for_form, re.IGNORECASE | re.DOTALL)

            form_obj = None
            if form_json_match:
                raw_form_json = form_json_match.group(1)
                try:
                    form_obj = json.loads(raw_form_json)
                except json.JSONDecodeError as e:
                    logger.warning(f"JSON decode error: {e}")
                    form_obj = None

            # If it's a service form, route to WhatsApp flow
            if form_obj and isinstance(form_obj, dict):
                form_id = str(form_obj.get('form_id', '')).lower().strip()
                form_type = str(form_obj.get('type', '')).lower().strip()

                if form_type == 'form' and form_id in ('book_a_service', 'service_form'):
                    base_response = get_whatsapp_response('Book a Service', user_id)
                    if isinstance(base_response, dict) and base_response.get('status') == 'success':
                        # Replace final_response with WhatsApp flow content
                        final_response['generated_text'] = base_response.get('message', '')
                        final_response['function_response_id'] = 1
                        final_response['functin_response'] = base_response.get('buttons', [])
                        if 'media_id' in base_response:
                            final_response['media_id'] = base_response['media_id']

                        # Remove the code-fenced JSON from the text if any remains
                        final_response['generated_text'] = re.sub(r'```[^`]*```', '', final_response['generated_text']).strip()

                    else:
                        # Fallback: create a minimal button if WhatsApp flow not found
                        final_response['functin_response'] = [{
                            'data': ['Book a Service'],
                            'data_type': 'button',
                            'message': '🛠️ Please tap below to book a service.'
                        }]
                        final_response['function_response_id'] = 1
                        # Clean out JSON fences from text
                        final_response['generated_text'] = re.sub(r'```[^`]*```', '', text_for_form).strip()

        except Exception as form_map_err:
            logger.error(f"Form mapping post-process failed: {form_map_err}")

        # Map LLM-suggested tool_code to proper WhatsApp flow buttons
        try:
            text_for_tool = final_response.get('generated_text', '') or ''
            # Extract contents of ```tool_code ... ```
            tool_code_match = re.search(r'```\s*tool_code\s*([^`]*?)```', text_for_tool, re.IGNORECASE | re.DOTALL)
            if tool_code_match:
                tool_code_body = tool_code_match.group(1) or ''
                tool_code_body_lower = tool_code_body.lower()

                # Map known tool calls to WhatsApp steps
                tool_to_step = {
                    'show_service_options': 'Book a Service',
                    # Extend here if needed:
                    # 'show_test_drive_options': 'Book a Test Drive',
                    # 'request_call_back': 'Request a Call Back',
                }

                mapped_step = None
                for tool_name, step in tool_to_step.items():
                    if tool_name in tool_code_body_lower:
                        mapped_step = step
                        break

                if mapped_step:
                    base_response = get_whatsapp_response(mapped_step, user_id)
                    if isinstance(base_response, dict) and base_response.get('status') == 'success':
                        final_response['generated_text'] = base_response.get('message', '')
                        final_response['function_response_id'] = 1
                        final_response['functin_response'] = base_response.get('buttons', [])
                        if 'media_id' in base_response:
                            final_response['media_id'] = base_response['media_id']
                    else:
                        # Fallback minimal button
                        final_response['functin_response'] = [{
                            'data': [mapped_step],
                            'data_type': 'button',
                            'message': f'Please tap below to proceed: {mapped_step}.'
                        }]
                        final_response['function_response_id'] = 1

                    # Clean out tool_code fences from text
                    final_response['generated_text'] = re.sub(r'```[^`]*```', '', final_response.get('generated_text', '')).strip()

        except Exception as tool_map_err:
            logger.error(f"Tool mapping post-process failed: {tool_map_err}")

        # Fix WhatsApp duplicate content issue
        if (final_response.get('generated_text') and
            final_response.get('functin_response') and
            len(final_response['functin_response']) > 0):
            
            # Get the generated text (main content)
            generated_text = final_response.get('generated_text', '')

            # Remove bracket-only CTA lines like "[Browse All Cars]"
            generated_text = '\n'.join(
                ln for ln in generated_text.splitlines()
                if not re.match(r'^\s*\[.+\]\s*$', ln)
            )


            # Update the first functin_response item's message to include generated_text
            if isinstance(final_response['functin_response'][0], dict):
                original_message = final_response['functin_response'][0].get('message', '')

                # Smart duplication detection
                generated_clean = ' '.join(generated_text.split())
                original_clean = ' '.join(original_message.split())

                # Merge only if the generated text isn't already in the button message
                if generated_clean and generated_clean not in original_clean:
                    if original_message and len(original_clean) > len(generated_clean) * 1.5:
                        # Original message is much longer, likely already contains the content
                        combined_message = original_message
                    else:
                        # Safe to combine
                        combined_message = f"{generated_text}\n\n{original_message}" if generated_text.strip() else original_message
                else:
                    # Use original message if content is already there
                    combined_message = original_message if original_message else generated_text

                # Update the message in functin_response
                final_response['functin_response'][0]['message'] = combined_message

                # Clear generated_text to avoid duplicate rendering in WhatsApp
                final_response['generated_text'] = ""

        # # Log database entry
        # response_time_ms = int((time.time() - request_start_time) * 1000)
        
        # Debug log for tag
        logger.info(f"🏷️ Current tag: {tag}")

        # Extract token counts (if available from LLM response)
        query_token_count = getattr(locals(), 'query_token_count', len(prompt))
        llm_token_count = getattr(locals(), 'llm_token_count', len(response_data.get('text', '')))

        # Determine interaction type and set proper tag
        if is_greeting(prompt):
            tag = "Greeting"
        elif response_data.get('functin_response'):
            func_resp = response_data['functin_response'][0] if response_data['functin_response'] else {}
            data_type = func_resp.get('data_type', '')

            if data_type == 'button':
                tag = "Button Click" if tag == "Others" else tag
            elif data_type == 'image':
                tag = "Gallery View" if tag == "Others" else tag
            elif data_type == 'video_btn':
                tag = "Car View" if tag == "Others" else tag
            else:
                tag = "Response View" if tag == "Others" else tag
        else:
            tag = "Text Query" if tag == "Others" else tag
        
        # Use AI tagging for better accuracy if tag is still generic
        if tag in ["Others", "Text Query", "AI Response", ""]:
             ai_tag = get_ai_tag(user_id, prompt)
             if ai_tag and ai_tag != "Others":
                 tag = ai_tag
                 # Update the last tag in history
                 if user_id in TAGGING and TAGGING[user_id]:
                     TAGGING[user_id][-1]["Tag"] = tag


        # Get current car context if not already determined
        car_name = None
        try:
            car_name = get_user_car_context(actual_user_id)
            if car_name == 'Not specified':
                car_name = None
        except Exception as e:
            logger.debug(f"Error getting user car context: {e}")
            car_name = None

        # Insert chat message into database
        try:
            llm_response_text = response_data.get('text', '')
            if not llm_response_text and response_data.get('functin_response'):
                # If no text but has buttons, use the button message
                try:
                    llm_response_text = response_data['functin_response'][0].get('message', '')
                except Exception as e:
                    logger.debug(f"Error extracting button message: {e}")
                    llm_response_text = "Interactive response with buttons"
            
            backend_response_json = response_data

            # Insert chat message into the database
            # Format function response to string
            functin_resp = response_data.get("functin_response")

            if not isinstance(functin_resp, list):
                functin_resp = []

            formatted_llm_response = ""

            # # Always add generated text
            # gen_text = response_data.get("generated_text") or response_data.get("text")

            # if gen_text:
            #     formatted_llm_response = gen_text.strip() + "\n\n"

            # Add button/list formatting
            if functin_resp:
                formatted_llm_response += format_payload_to_string(functin_resp)

            print("🔥 DEBUG formatted_llm_response:", repr(formatted_llm_response))

            new_message_id = await insert_chat_message(
                    actual_user_id,
                    user_id,
                    project_id if project_id else "whatsapp",
                    prompt,
                    tag,
                    query_token_count,
                    formatted_llm_response,    # <-- FINAL VALUE
                    llm_token_count
                )
            logger.info(f"💾 DB INSERT COMPLETED - message_id: {new_message_id}")

            
        except Exception as db_error:
            logger.error(f"❌ Database insertion failed: {db_error}")

        
        # Translate response if user language is not English
        if user_language != "english" and response_data.get("text"):
            try:
                translated_text = await language_service.translate_text(
                    response_data["text"], 
                    user_language
                )
                response_data["text"] = translated_text
                if response_data.get("llm"):
                    response_data["llm"] = translated_text
                if response_data.get("generated_text"):
                    response_data["generated_text"] = translated_text
                logger.info(f"🌐 Translated final response to {user_language}")
            except Exception as e:
                logger.error(f"❌ Translation failed: {e}")
        
        final_response = {
            'generated_text': response_data.get('text', ''),
            'function_response_id': response_data.get('function_response_id', ''),
            'functin_response': response_data.get('functin_response', []),
            'llm': response_data.get('llm', ''),
            'url': response_data.get('url', '')
        }
        
        # Debug log for final response
        logger.info(f"🔍 Final response being returned: {final_response}")
        
        return JSONResponse(content=final_response)
    
    except Exception as e:
        logger.error(f"❌ Server error: {str(e)}")
        import traceback
        traceback.print_exc()
        return JSONResponse(content={'error': f'Internal server error: {str(e)}'}, status_code=500)

if __name__ == '__main__':
    uvicorn.run(app,host='0.0.0.0', port=8005, log_level="info")