import logging
import difflib
from functools import lru_cache
from typing import Dict, Any, List, Optional
from dynamic_model_loader import CAR_DATA_REGISTRY, CAR_NAME_MAPPINGS, get_car_data_from_redis_by_name

# Initialize logger
logger = logging.getLogger(__name__)

# Simple in-memory session storage for tracking user's last viewed car
USER_CAR_CONTEXT = {}

def update_user_car_context(user_id: str, car_name: str):
    """Update the user's car context when they view a car"""
    if user_id and car_name and car_name != 'Not specified':
        USER_CAR_CONTEXT[user_id] = car_name
        logger.info(f"🔄 Updated car context for user {user_id}: {car_name}")

def get_user_car_context(user_id: str) -> str:
    """Get the user's last viewed car"""
    return USER_CAR_CONTEXT.get(user_id, 'Not specified')

def get_price_key_for_car(car_data: Dict[str, Any]) -> Optional[str]:
    """
    Get the correct price key for a car's variant data
    Handles different naming conventions across JSON files
    """
    possible_price_keys = [
        'Ex-showroom Price',      # Most  cars (hyphen)
        'Ex-showroom Price',      # Some cars (en-dash)
        'Ex-Showroom Prices',     # Some  cars (hyphen + plural)
        'Ex-Showroom Prices',     # Variation with en-dash and plural
        'Variants',               # Alternative naming
        'Price List'              # Alternative naming
    ]

    for key in possible_price_keys:
        if key in car_data:
            return key

    return None

def get_car_variants_unified(car_data: Dict[str, Any]) -> List[Any]:
    """
    Get car variants with unified handling of different price key formats
    Works with both old JSON format and new cars_data.py format
    """
    # Try to find variants key in new format (from cars_data.py)
    for key in car_data.keys():
        if key.endswith(' variants'):
            variants = car_data[key]
            if isinstance(variants, list):
                return variants

    # Fallback to old format
    price_key = get_price_key_for_car(car_data)

    if not price_key:
        return []

    price_data = car_data.get(price_key, [])
    if not price_data or len(price_data) == 0:
        return []

    variants = price_data[0].get('data', [])
    return variants

def get_car_data_by_name(car_name: str) -> Dict[str, Any]:
    """Get car data by name with Redis as primary source, fallback to registry and name mappings"""
    # First try to get data from Redis
    redis_data = get_car_data_from_redis_by_name(car_name)
    if redis_data:
        return redis_data

    # Fallback to registry lookup
    if car_name in CAR_DATA_REGISTRY:
        return CAR_DATA_REGISTRY[car_name]

    # Try name mapping
    normalized_name = car_name.lower().strip()
    if normalized_name in CAR_NAME_MAPPINGS:
        mapped_name = CAR_NAME_MAPPINGS[normalized_name]
        # Try Redis first for mapped name
        redis_data = get_car_data_from_redis_by_name(mapped_name)
        if redis_data:
            return redis_data
        # Fallback to registry
        return CAR_DATA_REGISTRY.get(mapped_name, {})

    return {}

def is_specific_model_name(name: str) -> bool:
    """
    Check if a name represents a specific vehicle model (not a category)
    """
    if not name or name == 'Not specified':
        return False

    # Categories that are NOT specific models
    categories = [
        'Main Menu', 'Sales', 'Services', 'Customer Relations',
        'Download Brochure', 'Driving School', 'Insurance',
        'About Cars', 'Book a Test Drive', 'Ongoing Offers', 'Finance/Exchange',
        'Apply for Car Loan', 'Exchange Old Car', 'Talk to Finance Team',
        'Speak To Executive', 'Exit',
        'Book a Service', 'Road Assistance', 'Request a Call Back',
        '🔁Back to main menu', '📈Sales', '🛠️Services', 'Talk With Live Agent'
    ]

    # If it's in the excluded categories, it's not a model
    if name in categories:
        return False
        
    # Check against dynamic registry
    if name in CAR_DATA_REGISTRY or name in CAR_NAME_MAPPINGS:
        return True
        
    return name not in categories

def get_model_name_from_context(user_id: str, fallback_name: Optional[str] = None) -> str:
    """
    Get the most specific model name from user context or current interaction
    """
    try:
        # First check if fallback name is a specific model (from car-specific actions)
        if fallback_name and is_specific_model_name(fallback_name):
            logger.info(f"🎯 Using specific model from action: {fallback_name}")
            return fallback_name

        # Then try to get from user car context
        car_context = get_user_car_context(user_id)
        if car_context and is_specific_model_name(car_context):
            logger.info(f"🎯 Using model from user context: {car_context}")
            return car_context

        # If no specific model found, return fallback or 'Not specified'
        result = fallback_name if fallback_name else 'Not specified'
        logger.info(f"🎯 No specific model found, using: {result}")
        return result

    except Exception as e:
        logger.error(f"❌ Error getting model name from context: {e}")
        return fallback_name or 'Not specified'

def get_all_car_names() -> List[str]:
    """Get all available car names for fuzzy matching"""
    car_names = []

    # Add from CAR_DATA_REGISTRY
    for car_name in CAR_DATA_REGISTRY.keys():
        if car_name != 'Main Menu':
            car_names.append(car_name.lower())

    # Add from CAR_NAME_MAPPINGS
    for mapping, canonical in CAR_NAME_MAPPINGS.items():
        car_names.append(mapping.lower())
        car_names.append(canonical.lower())

    return list(set(car_names))  # Remove duplicates

def find_closest_car_name(query_name: str, threshold: float = 0.6) -> Optional[str]:
    """
    Find the closest matching car name using fuzzy matching
    """
    if not query_name:
        return None

    query_lower = query_name.lower().strip()
    all_car_names = get_all_car_names()

    # First try exact match
    if query_lower in all_car_names:
        return query_lower

    # Try fuzzy matching
    matches = difflib.get_close_matches(query_lower, all_car_names, n=1, cutoff=threshold)

    if matches:
        closest_match = matches[0]
        logger.info(f"🔤 Fuzzy match: '{query_name}' -> '{closest_match}'")

        # Convert back to canonical name
        if closest_match in CAR_NAME_MAPPINGS:
            return CAR_NAME_MAPPINGS[closest_match]

        # Find in CAR_DATA_REGISTRY
        for car_name in CAR_DATA_REGISTRY.keys():
            if car_name.lower() == closest_match:
                return car_name

        return closest_match

    return None

def extract_car_names_with_fuzzy_matching(query: str) -> List[str]:
    """
    Extract car names from query with fuzzy matching support
    """
    query_lower = query.lower()
    matched_cars = []

    # Split query into words and check each for car names
    words = query_lower.split()
    
    # Common words to skip
    skip_words = [
        'i', 'me', 'my', 'mine', 'we', 'our', 'ours', 
        'you', 'your', 'yours', 'he', 'she', 'they', 'them', 'it',
        'a', 'an', 'the',
        'want', 'looking', 'searching', 'need', 'buy', 'purchase', 'show',
        'find', 'give', 'tell', 'suggest', 'recommend', 'please',
        'to', 'for', 'about', 'on', 'in', 'at', 'by', 'of', 'from', 'with', 'into',
        'and', 'or', 'vs', 'v/s', 'vs.', 'versus', 
        'compare', 'comapre', 'compar', 'campare',
        'regarding', 'related', 'info', 'information', 'details', 'detail',
        'cost', 'price', 'prices', 'rate', 'rates', 'value',
        'model', 'models', 'version', 'variant', 'variants',
        'new'
    ]

    for word in words:
        if word in skip_words:
            continue

        # Try exact match first
        if word in CAR_NAME_MAPPINGS:
            matched_cars.append(CAR_NAME_MAPPINGS[word])
            continue

        # Try fuzzy matching
        closest_match = find_closest_car_name(word, threshold=0.7)
        if closest_match and closest_match not in matched_cars:
            matched_cars.append(closest_match)

    # Also try multi-word combinations
    for i in range(len(words) - 1):
        two_word = f"{words[i]} {words[i+1]}"
        closest_match = find_closest_car_name(two_word, threshold=0.8)
        if closest_match and closest_match not in matched_cars:
            matched_cars.append(closest_match)

    return matched_cars

def get_car_response_with_media_id(car_name: str, action_key: Optional[str] = None, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Get car response with media support (url or Media_ID) and handle special actions"""
    car_data = get_car_data_by_name(car_name)

    if not car_data:
        return None

    # Get proper car name (handle name mappings)
    proper_car_name = car_name
    normalized_name = car_name.lower().strip()
    if normalized_name in CAR_NAME_MAPPINGS:
        proper_car_name = CAR_NAME_MAPPINGS[normalized_name]

    # Determine response_data
    if action_key and action_key in car_data:
        response_data = car_data[action_key]
    elif proper_car_name in car_data:
        response_data = car_data[proper_car_name]
    else:
        first_key = next(iter(car_data.keys()), None)
        response_data = car_data[first_key] if first_key else None

    if not response_data or not isinstance(response_data, list) or len(response_data) == 0:
        return None

    # Handle multi-item sections
    if len(response_data) > 1:
        first_item = response_data[0]
        second_item = response_data[1] if len(response_data) > 1 else {}

        first_message = first_item.get("message", "")
        first_data = first_item.get("data", [])
        first_data_type = first_item.get("data_type", "button")
        media = first_item.get("url") or ""

        second_message = second_item.get("message", "")
        second_data = second_item.get("data", [])
        second_data_type = second_item.get("data_type", "list")

        combined_message = first_message if proper_car_name != 'Main Menu' else f"{first_message}\n\n{second_message}"

        first_button = {
            "data": first_data,
            "data_type": first_data_type,
            "message": first_message,
            "url": media
        }
        # Include flow_cta if present
        if "flow_cta" in first_item:
            first_button["flow_cta"] = first_item["flow_cta"]

        second_button = {
            "data": second_data,
            "data_type": second_data_type,
            "message": second_message
        }
        # Include flow_cta if present
        if "flow_cta" in second_item:
            second_button["flow_cta"] = second_item["flow_cta"]

        response = {
            "status": "success",
            "car_name": proper_car_name,
            "message": combined_message,
            "data": first_data,
            "data_type": first_data_type,
            "buttons": [first_button, second_button],
            "hasButtons": len(second_data) > 0
        }

        if media:
            response["url"] = media

    else:
        # Single item section
        step_config = response_data[0]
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
            "car_name": proper_car_name,
            "message": message,
            "data": data,
            "data_type": data_type,
            "buttons": [button_entry],
            "hasButtons": len(data) > 0
        }

        if media:
            response["url"] = media

    # Update user's car context
    if proper_car_name and user_id and proper_car_name != 'Not specified':
        update_user_car_context(user_id, proper_car_name)

    # Handle special actions (Call Back / Test Drive)
    if action_key and user_id:
        action_lower = action_key.lower()
        if 'yes,call me back' in action_lower and 'call me back' in action_lower:
            from services.sheet_service import handle_form_request
            from services.redis_service import get_main_menu_message
            
            success, confirmation_msg = handle_form_request(
                'request_call_back', 
                user_id, 
                proper_car_name,
                response.get('form_data', None)
            )
            response["message"] = confirmation_msg or get_main_menu_message("Request a CallBack")

    return response
