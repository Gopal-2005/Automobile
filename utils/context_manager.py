"""
User context manager for tracking car context per session.
"""

from typing import Optional, Dict
import logging

logger = logging.getLogger(__name__)

# Store user context for each session
USER_CONTEXT: Dict[str, str] = {}


def set_user_context(session_id: str, car_name: str):
    """
    Set the current car context for a user session
    
    Args:
        session_id (str): User session ID
        car_name (str): Name of the car
    """
    USER_CONTEXT[session_id] = car_name
    logger.info(f"🎯 Set user context: {session_id} -> {car_name}")


def get_user_context(session_id: str) -> Optional[str]:
    """
    Get the current car context for a user session
    
    Args:
        session_id (str): User session ID
        
    Returns:
        Optional[str]: Car name or None
    """
    return USER_CONTEXT.get(session_id)


def get_user_car_context(user_id: str) -> str:
    """
    Get user's current car context with fallback
    
    Args:
        user_id (str): User ID
        
    Returns:
        str: Car name or 'Not specified'
    """
    car_name = USER_CONTEXT.get(user_id, 'Not specified')
    if not car_name or car_name == 'None':
        car_name = 'Not specified'
    return car_name


def clear_user_context(session_id: str):
    """
    Clear the car context for a user session
    
    Args:
        session_id (str): User session ID
    """
    if session_id in USER_CONTEXT:
        del USER_CONTEXT[session_id]
        logger.info(f"🗑️ Cleared user context: {session_id}")
