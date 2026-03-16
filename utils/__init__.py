"""
Utilities package for helper functions.
"""

from .cache_utils import get_cache_key, clear_expired_cache, RESPONSE_CACHE, CACHE_LOCK
from .fuzzy_matching import find_closest_car_name, extract_car_names_with_fuzzy_matching
from .context_manager import set_user_context, get_user_context, get_user_car_context, clear_user_context, USER_CONTEXT

__all__ = [
    'get_cache_key',
    'clear_expired_cache',
    'RESPONSE_CACHE',
    'CACHE_LOCK',
    'find_closest_car_name',
    'extract_car_names_with_fuzzy_matching',
    'set_user_context',
    'get_user_context', 
    'get_user_car_context',
    'clear_user_context',
    'USER_CONTEXT',
]
