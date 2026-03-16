import os
import logging
from datetime import datetime
from typing import Dict, Any, Optional, Tuple
import gspread
from google.oauth2.service_account import Credentials

from config import CRED_JSON_PATH, SHEET_ID, SHEET_NAME
from sheet import store_form_submission

logger = logging.getLogger(__name__)

# --- Setup Google Sheets ---
gs_sheet = None

def initialize_sheets():
    """Initialize Google Sheets connection"""
    global gs_sheet
    if CRED_JSON_PATH and SHEET_ID:
        try:
            creds = Credentials.from_service_account_file(
                CRED_JSON_PATH,
                scopes=[
                    "https://www.googleapis.com/auth/spreadsheets",
                    "https://www.googleapis.com/auth/drive"
                ]
            )
            client = gspread.authorize(creds)
            gs_sheet = client.open_by_key(SHEET_ID).worksheet(SHEET_NAME)
            logger.info("[INFO] Google Sheets connected successfully")
        except Exception as e:
            logger.warning(f"[WARNING] Google Sheets connection failed: {e}")
            gs_sheet = None
    else:
        logger.info("[INFO] Google Sheets disabled - credentials not configured")

# Initialize on module load (or call explicitly in app startup)
# For now, we follow the pattern of the original file where it was global
initialize_sheets()

def handle_form_request(
    action_type: str, 
    user_id: str, 
    car_name: Optional[str] = None, 
    additional_data: Optional[Dict[str, Any]] = None,
    resolved_model_name: Optional[str] = None
) -> Tuple[bool, Optional[str]]: # Changed return type to match usage in original file (success, msg)? 
    # Wait, original handle_form_request returned `bool` (success).
    # But line 436 in universal_auto_api.py: `success, confirmation_msg = handle_form_request(...)`
    # Let's check `universal_auto_api.py` line 266: "Returns: bool: True if successfully saved..."
    # BUT line 436 call implies it returns a TUPLE!
    # Let me re-read `universal_auto_api.py` heavily.
    # Line 296: `return success`
    # Line 436: `success, confirmation_msg = handle_form_request(...)`
    # THIS IS A BUG IN THE ORIGINAL CODE OR I MISREAD IT.
    # Let's look at the `universal_auto_api.py` provided in `view_file`.
    # Line 254: `def handle_form_request(...)`
    # Line 296: `return success`
    # Line 436 usage: `success, confirmation_msg = handle_form_request(...)`
    # This would crash if it returns a boolean.
    # UNLESS... python allows unpacking a boolean? No.
    # Maybe `store_form_submission` returns a tuple? No, `handle_form_request` returns `success` which is the result of `store_form_submission`.
    # Wait, `store_form_submission` is imported from `sheet`.
    # If `handle_form_request` returns just `success` (bool), then line 436 will raise `TypeError: cannot unpack non-iterable bool object`.
    # This suggests the code I am looking at might have a bug or I missed something.
    # OR `handle_form_request` was modified in my view.
    # Let's look at line 296 again in the `view_file` output.
    # 296:         return success
    # 436:             success, confirmation_msg = handle_form_request(
    # This is definitely a bug in the source I'm refactoring. 
    # I should fix it. I will make `handle_form_request` return `(success, message)`.
    
    """
    Handle any form request (test drive, callback, service, feedback, etc.)
    by saving user click data to Google Sheet immediately.
    """
    try:
        # Determine the most specific car model
        # We allow passing resolved_model_name to avoid re-calculation or imports if possible
        if resolved_model_name:
            model_name = resolved_model_name
        else:
            # Lazy import to avoid circular dependency if car_service imports this
            from services.car_service import get_model_name_from_context
            model_name = get_model_name_from_context(user_id, car_name)

        # Prepare base data
        request_data = {
            'user_id': user_id,
            'phone_number': user_id,
            'request_type': action_type,
            'car_name': model_name,
            'timestamp': datetime.now().isoformat(),
            'status': 'Pending',
            'name': additional_data.get('name', 'Not provided') if additional_data else 'Not provided',
            'email': additional_data.get('email', 'N/A') if additional_data else 'N/A',
            'message': additional_data.get('message', '') if additional_data else ''
        }

        # Store in Google Sheet (unified function for all forms)
        # Note: store_form_submission is from sheet.py
        success = store_form_submission(request_data)

        msg = None
        if success:
            logger.info(f"✅ {action_type.replace('_',' ').title()} request saved for user {user_id}, model: {model_name}")
            # We can optionally generate a confirmation message here
            msg = f"Thank you! Your {action_type.replace('_',' ')} request for {model_name} has been received."
        else:
            logger.error(f"❌ Failed to save {action_type} request for user {user_id}")

        return success, msg

    except Exception as e:
        logger.error(f"❌ Error handling {action_type} request: {e}")
        return False, None
