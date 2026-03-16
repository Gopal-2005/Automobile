import logging
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

def get_main_menu_message(action_name: str) -> str:
    """
    Get message from main_menu.json for specific actions
    Uses Redis loader for live updates
    """
    try:
        # Load main menu data from Redis (or fallback)
        from dynamic_model_loader import get_main_menu_data
        main_menu_data = get_main_menu_data()
        # logger.debug(f"type of main_menu_data: {type(main_menu_data)}")

        # Get the message for the specific action
        if action_name in main_menu_data:
            action_data = main_menu_data[action_name]
            if isinstance(action_data, list) and len(action_data) > 0:
                return action_data[0].get('message', f"Thank you for your {action_name.lower()} request.")

        elif 'YES' in action_name.lower() or 'yes' in action_name.lower():
            return "Thank you"
        else:
            return f"Thank you for your {action_name.lower()} request."

    except Exception as e:
        logger.error(f"❌ Error loading main menu message for {action_name}: {e}")
        # Fallback messages
        if 'YES,Call' in action_name.lower() and 'call me back' in action_name.lower():
            return "Thank you for requesting a call back. Our dealer will contact you SOON."
        else:
            return f"Thank you for your {action_name.lower()} request."
