import os
import asyncpg
from typing import Optional
import logging
import time
from fastapi import HTTPException
import requests
import json

EXTERNAL_API_TIMEOUT = 10
MAX_RETRIES = 3
RETRY_BACKOFF_FACTOR = 1
KIKSY_ASSISTANT_ID = os.getenv("KIKSY_ASSISTANT_ID", "your_assistant_id")

SERVICE_URLS = {
    "update-handover": "https://llm.kiksy.live/update-handover",
    "check_liveagentFlag": "https://llm.kiksy.live/check_liveagentFlag"
}

def get_external_service_url(service_name: str) -> str:
    return SERVICE_URLS.get(service_name, "")


logger = logging.getLogger(__name__)

DB_HOST = os.getenv("DB_HOST", "localhost")
DB_NAME = os.getenv("DB_NAME", "your_database_name")
DB_USER = os.getenv("DB_USER", "your_db_user")
DB_PASSWORD = os.getenv("DB_PASSWORD", "your_db_password")
DB_PORT = os.getenv("DB_PORT", "5432")
db_pool: Optional[asyncpg.Pool] = None

async def initialize_db_resources():
    """Initializes the asyncpg connection pool."""
    global db_pool
    if db_pool is None:
        try:
            db_pool = await asyncpg.create_pool(
                user=DB_USER,
                password=DB_PASSWORD,
                database=DB_NAME,
                host=DB_HOST,
                port=DB_PORT,
                min_size=1,
                max_size=10,
                timeout=60,
                command_timeout=30
            )
            print("Database connection pool initialized successfully using asyncpg.")
        except Exception as e:
            print(f"⚠️ Warning: Database connection failed: {e}. Running without database.")
            db_pool = None


async def close_db_resources():
    """Closes the asyncpg connection pool."""
    global db_pool
    if db_pool:
        await db_pool.close()
        print("Database connection pool closed.")
        db_pool = None

async def insert_chat_message(
    user_id: str,
    session_id: str,
    project_id: str | None,
    user_query: str,
    tag: str,
    query_token: int | None,
    llm_response: str,
    llm_token: int | None
) -> int | None:


    logger.info(f"📝 DB INSERT - user_id: {user_id}, session_id: {session_id}, project_id: {project_id}")
    logger.info(f"📝 DB INSERT - tag: {tag}, query_token: {query_token}, llm_token: {llm_token}")
    logger.info(f"📝 DB INSERT - user_query: {user_query[:100]}...")
    logger.info(f"📝 DB INSERT - llm_response: {llm_response[:100]}...")

    if db_pool is None:
        logger.warning("⚠️ Database not available. Skipping chat insertion.")
        return None


    try:
        async with db_pool.acquire() as conn:
            new_message_id = await conn.fetchval(
                """
                INSERT INTO chat_history (
                    user_id, session_id, project_id, user_query, tag,
                    query_token, llm_response, llm_token, timestamp, channel
                )
                VALUES (
                    $1, $2, $3, $4, $5,
                    $6, $7, $8, NOW(), 'whatsapp'
                )
                RETURNING message_id;
                """,
                user_id, session_id, project_id, user_query, tag,
                query_token, llm_response, llm_token
            )


            logger.info(f"✅ DB INSERT SUCCESS - message_id: {new_message_id}")
            return new_message_id

    except Exception as e:
        logger.error(f"❌ DB INSERT FAILED: {e}")
        return None


async def get_chat_history(
    user_id: str,
    session_id: str,
    limit: int = 100,
    offset: int = 0
    ) -> list[dict]:
    if db_pool is None:
        logger.warning("⚠️ Database not available. Returning empty history.")
        return []

    try:
        async with db_pool.acquire() as conn:
            records = await conn.fetch(
                """
                SELECT
                    message_id, user_id, session_id, project_id,
                    user_query, query_token, llm_response, llm_token, timestamp
                FROM
                    chat_history
                WHERE
                    user_id = $1 AND session_id = $2
                ORDER BY
                    timestamp ASC
                LIMIT $3 OFFSET $4;
                """,
                user_id, session_id, limit, offset
            )
            return [dict(record) for record in records]
    except Exception as e:
        print(f"Database error during history retrieval: {e}")
        return []

async def insert_liveagentFlag(message_id: int,) -> int | None:
    logger.info(f"👤 LIVE AGENT FLAG UPDATE - message_id: {message_id}")
    
    if db_pool is None:
        logger.warning("⚠️ Database not available. Skipping live agent flag update.")
        return {"updateStatus": "Skipped (No DB)"}


    try:
        async with db_pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE chat_history
                SET agent_involved = 1
                WHERE message_id = $1;
                """,
                message_id
            )
            logger.info(f"✅ LIVE AGENT FLAG UPDATED - message_id: {message_id}")
            return {"updateStatus": "updated"}
    except Exception as e:
        logger.error(f"❌ LIVE AGENT FLAG UPDATE FAILED: {e}")
        return {"updateStatus": "Failed"}

def sanitize_phone_number(number: str) -> str:
    """Sanitize and validate phone number"""
    if not number:
        return ""
    # Remove common characters and whitespace
    sanitized = number.replace("+", "").replace("-", "").replace(" ", "").strip()
    # Basic validation: should only contain digits
    if not sanitized.isdigit():
        logger.warning(f"Invalid phone number format: {number}")
    return sanitized


def make_external_api_call_with_retry(url: str, payload: dict, operation_name: str) -> dict:
    """Make external API call with retry logic and exponential backoff"""
    headers = {"Content-Type": "application/json"}
    
    for attempt in range(MAX_RETRIES):
        try:
            logger.info(f"🔄 {operation_name} - Attempt {attempt + 1}/{MAX_RETRIES}")
            
            response = requests.post(
                url,
                headers=headers,
                data=json.dumps(payload),
                timeout=EXTERNAL_API_TIMEOUT
            )
            response.raise_for_status()
            
            result = response.json()
            logger.info(f"✅ {operation_name} - Success")
            return result
            
        except requests.exceptions.Timeout:
            logger.warning(f"⏰ {operation_name} - Timeout (Attempt {attempt + 1}/{MAX_RETRIES})")
            if attempt == MAX_RETRIES - 1:
                return {"error": "Request timeout", "operation": operation_name}
                
        except requests.exceptions.RequestException as e:
            logger.error(f"❌ {operation_name} - Request failed: {str(e)} (Attempt {attempt + 1}/{MAX_RETRIES})")
            if attempt == MAX_RETRIES - 1:
                return {"error": str(e), "operation": operation_name}
        
        except json.JSONDecodeError as e:
            logger.error(f"❌ {operation_name} - Invalid JSON response: {str(e)}")
            return {"error": "Invalid response format", "operation": operation_name}
        
        # Exponential backoff before retry
        if attempt < MAX_RETRIES - 1:
            wait_time = RETRY_BACKOFF_FACTOR ** attempt
            logger.info(f"⏳ Waiting {wait_time}s before retry...")
            time.sleep(wait_time)
    
    return {"error": "Max retries exceeded", "operation": operation_name}


def update_handover(assistant_id: str, number: str, handover: bool, language: str = 'en'):
    """
    Update handover status with retry logic
    
    Args:
        assistant_id: Assistant ID
        number: Phone number
        handover: Handover status (True/False)
        language: Language code (en/hi/tel/tl/ben/or) - default 'en'
    """
    logger.info(f"Updating handover status for number: {number} to {handover} with language: {language}")
    
    sanitized_number = sanitize_phone_number(number)
    url = get_external_service_url("update-handover")
    payload = {
        "assistant_id": assistant_id,
        "number": sanitized_number,
        "handover": handover,
        "language": language  # Add language parameter
    }
    
    return make_external_api_call_with_retry(url, payload, "Update Handover")

    
def get_handover_status(assistant_id: str, number: str):
    """Get handover status with retry logic"""
    logger.info(f"Fetching handover status for number: {number}")
    
    sanitized_number = sanitize_phone_number(number)
    url = get_external_service_url("check_liveagentFlag")
    payload = {
        "assistant_id": assistant_id,
        "mobile_number": sanitized_number
    }
    
    return make_external_api_call_with_retry(url, payload, "Get Handover Status")
    
def format_payload_to_string(payload):
    """
    Converts payload into a human-friendly formatted string with numbering.
    """
    all_blocks = []
    global_counter = 1  # <-- numbering added

    for item in payload:
        message = item.get('message', '')
        data_list = item.get('data', [])

        # Start the block with the message
        current_block_parts = [message]

        # Number each button/list item
        for data_point in data_list:
            current_block_parts.append(f"{global_counter}. {data_point}")
            global_counter += 1   # increase numbering

        all_blocks.append("\n".join(current_block_parts))

    return "\n".join(all_blocks)
