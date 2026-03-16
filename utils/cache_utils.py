"""
Utility functions for caching responses and managing cache lifecycle.
"""

import time
import asyncio
import hashlib
import logging
from typing import Dict, Tuple

logger = logging.getLogger(__name__)

# Response cache storage
RESPONSE_CACHE: Dict[str, Tuple[str, float]] = {}
CACHE_EXPIRY = 3600  # 1 hour cache expiry
CACHE_LOCK = asyncio.Lock()  # Use asyncio lock instead of threading


def get_cache_key(prompt: str, user_id: str) -> str:
    """
    Generate cache key for responses
    
    Args:
        prompt (str): User prompt
        user_id (str): User ID
        
    Returns:
        str: Cache key
    """
    prompt_hash = hashlib.md5(prompt.lower().encode()).hexdigest()
    return f"{prompt_hash}_{user_id}"


async def clear_expired_cache():
    """Clear expired cache entries"""
    current_time = time.time()
    async with CACHE_LOCK:
        expired_keys = [
            key for key, (_, timestamp) in RESPONSE_CACHE.items()
            if current_time - timestamp >= CACHE_EXPIRY
        ]
        for key in expired_keys:
            del RESPONSE_CACHE[key]
        if expired_keys:
            logger.info(f"🧹 Cleared {len(expired_keys)} expired cache entries")
