import os
from typing import Dict, Any
import json
from collections import defaultdict

def load_whatsapp_config_with_namespacing():
    """Load WhatsApp bot configuration with per-car namespacing to avoid key conflicts"""
    config = {}
    namespaced_config = defaultdict(dict)  # car_name -> {action -> config}

    # Load main menu first (no namespacing needed)
    try:
        # Use Redis loader
        from dynamic_model_loader import get_main_menu_data
        main_config = get_main_menu_data()
        config.update(main_config)
    except Exception as e:
        print(f"❌ Error loading main menu configuration: {e}")
    except json.JSONDecodeError as e:
        print(f"❌ Error parsing main_menu.json: {e}")
    except Exception as e:
        print(f"❌ Error loading main menu json file: {e}")

    # Load Car files with namespacing
    # Assuming standard directory structure 'JSON/Sales' or configurable
    cars_dir = os.path.join('JSON', 'Sales')
    if os.path.exists(cars_dir):
        for filename in os.listdir(cars_dir):
            if filename.endswith('.json'):
                try:
                    file_path = os.path.join(cars_dir, filename)
                    with open(file_path, 'r', encoding='utf-8') as f:
                        car_config = json.load(f)

                        # Extract car name from filename
                        car_name = filename.replace('.json', '')

                        # Process each key in the car config
                        for key, value in car_config.items():
                            if key == car_name:
                                # Main car entry - keep as is
                                config[key] = value
                            else:
                                # Namespace other keys under the car name
                                namespaced_key = f"{car_name}::{key}"
                                config[namespaced_key] = value

                                # Also store in structured format
                                namespaced_config[car_name][key] = value

                except Exception as e:
                    print(f"❌ Error loading car file {filename}: {e}")


    return config, dict(namespaced_config)

# Load namespaced configuration
WHATSAPP_CONFIG, NAMESPACED_CONFIG = load_whatsapp_config_with_namespacing()

def get_car_action(car_name: str, action: str) -> Dict[str, Any]:
    """
    Get a specific action for a car using namespacing

    Args:
        car_name (str): Name of the car (e.g., "Swift", "Brezza")
        action (str): Action name (e.g., "Ex-showroom Price", "LXI")

    Returns:
        dict: Configuration for the action, or None if not found
    """
    # Try namespaced key first
    namespaced_key = f"{car_name}::{action}"
    if namespaced_key in WHATSAPP_CONFIG:
        return {
            "status": "success",
            "source": "namespaced",
            "key": namespaced_key,
            "config": WHATSAPP_CONFIG[namespaced_key]
        }

    # Try structured format
    if car_name in NAMESPACED_CONFIG and action in NAMESPACED_CONFIG[car_name]:
        return {
            "status": "success",
            "source": "structured",
            "key": f"{car_name}.{action}",
            "config": NAMESPACED_CONFIG[car_name][action]
        }

    # Fallback to legacy format
    legacy_key = f"{car_name} {action}"
    if legacy_key in WHATSAPP_CONFIG:
        return {
            "status": "success",
            "source": "legacy",
            "key": legacy_key,
            "config": WHATSAPP_CONFIG[legacy_key]
        }

    return {
        "status": "not_found",
        "message": f"Action '{action}' not found for car '{car_name}'"
    }

def get_available_car_actions(car_name: str) -> list:
    """
    Get all available actions for a specific car

    Args:
        car_name (str): Name of the car

    Returns:
        list: List of available actions for the car
    """
    actions = []

    # Get from structured format
    if car_name in NAMESPACED_CONFIG:
        actions.extend(NAMESPACED_CONFIG[car_name].keys())

    # Get from namespaced keys
    namespace_prefix = f"{car_name}::"
    for key in WHATSAPP_CONFIG.keys():
        if key.startswith(namespace_prefix):
            action = key.replace(namespace_prefix, "")
            if action not in actions:
                actions.append(action)

    # Get from legacy format
    for key in WHATSAPP_CONFIG.keys():
        if key.startswith(car_name + " ") and key != car_name:
            action = key.replace(car_name + " ", "")
            if action not in actions:
                actions.append(action)

    return sorted(list(set(actions)))

def list_all_cars_with_actions() -> Dict[str, list]:
    """
    Get a dictionary of all cars and their available actions

    Returns:
        dict: {car_name: [list_of_actions]}
    """
    cars_actions = {}

    # From structured format
    for car_name in NAMESPACED_CONFIG.keys():
        cars_actions[car_name] = get_available_car_actions(car_name)

    # From namespaced keys
    for key in WHATSAPP_CONFIG.keys():
        if "::" in key:
            car_name, action = key.split("::", 1)
            if car_name not in cars_actions:
                cars_actions[car_name] = []
            if action not in cars_actions[car_name]:
                cars_actions[car_name].append(action)

    # Clean up and sort
    for car_name in cars_actions:
        cars_actions[car_name] = sorted(list(set(cars_actions[car_name])))

    return cars_actions

def load_text_file(filename: str) -> str:
    """
    Loads text content from a specified file.

    Args:
        filename (str): The path to the text file.

    Returns:
        str: The content of the file, or an empty string if not found/error.
    """
    try:
        if os.path.exists(filename):
            with open(filename, 'r', encoding='utf-8') as file:
                return file.read().strip()
        else:
            print(f"Warning: File {filename} not found")
            return ""
    except Exception as e:
        print(f"Error loading file {filename}: {e}")
        return ""


def format_search_results_message(search_result: Dict[str, Any]) -> Dict[str, Any]:
    """Format search results with WhatsApp-friendly format and intelligent explanations"""
    query = search_result.get('query', '').lower()
    criteria = search_result.get('criteria', {})
    total_found = search_result['total_found']

    # Create intelligent response based on query and results
    cars_text = ""

    # Check if this is a budget + category query
    budget = criteria.get('price_range', {}).get('max')
    categories = criteria.get('categories', [])

    if budget and categories:
        category_name = categories[0] if categories else "cars"
        if total_found > 0:
            cars_text = f"✅ *YES! We have {category_name}s under ₹{budget:.0f}L*\n\n"
            cars_text += f"🔍 *PERFECT MATCHES FOR YOU*\n"
            cars_text += "━━━━━━━━━━━━━━━━━━━━━\n"
            cars_text += f"Found {total_found} {category_name.lower()}(s) within your budget:\n\n"
        else:
            cars_text = f"❌ *Sorry, no {category_name}s available under ₹{budget:.0f}L*\n\n"
            cars_text += f"💡 *ALTERNATIVE SUGGESTIONS*\n"
            cars_text += "━━━━━━━━━━━━━━━━━━━━━\n"
            cars_text += f"Here are our closest options:\n\n"
    elif categories and not budget:
        category_name = categories[0]
        if total_found > 0:
            cars_text = f"🚗 *{category_name.upper()} COLLECTION*\n"
            cars_text += "━━━━━━━━━━━━━━━━━━━━━\n"
            cars_text += f"We have {total_found} amazing {category_name.lower()}(s):\n\n"
        else:
            cars_text = f"❌ *No {category_name}s available*\n\n"
    else:
        # Generic search results
        cars_text = f"🔍 *SEARCH RESULTS*\n"
        cars_text += "━━━━━━━━━━━━━━━━━━━━━\n"
        cars_text += f"Found {total_found} matching car(s):\n\n"

    for i, car in enumerate(search_result["cars"][:10], 1):  # Limit to 10 results for WhatsApp compatibility
        dealership_type = car.get('dealership_type', 'Unknown')
        category = car.get('category', '')
        cars_text += f"{i}. *{car['name']}*"
        if category:
            cars_text += f" - {category}"
        cars_text += "\n"

    if total_found > 10:
        cars_text += f"\n📋 Total: {total_found} models available\n"
        cars_text += "*Showing top 10 matches*\n"
    
    if total_found > 0:
        cars_text += "\n👇 *Select a car for detailed information:*"
    else:
        cars_text += "\n💬 *Would you like to see our complete car collection instead?*"

    # Create WhatsApp-style buttons with car names (limit to 10 for WhatsApp compatibility)
    if total_found > 0:
        car_names = [car.get('name', 'Unknown Car') for car in search_result["cars"][:10]]
        buttons = [{
            "data": car_names,
            "data_type": "list",
            # "message": "Select a car for details:"
        }]
    else:
        # No results found - show alternative options
        buttons = [{
            "data": [ "All Cars"],
            "data_type": "list",
            "message": "Explore our car collection:"
        }]

    return {
        "status": "success",
        "message": cars_text,
        "buttons": buttons,
        "hasButtons": True,
        "whatsapp_friendly": True
    }

def format_car_details_from_data(car_data, dealership_info=None):
    """
    Format car data into a clean WhatsApp-friendly message.
    Safe, readable, consistent formatting.
    """

    car_name = car_data.get("name", "Unknown Car")
    category = car_data.get("category", "Car")

    # ---------------------------
    # HEADER
    # ---------------------------
    message = (
        f"🚗 *{car_name.upper()}*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🏷️ *Category:* {category}\n\n"
    )

    # ---------------------------
    # FUEL TYPES
    # ---------------------------
    fuel_types = car_data.get("fuel_types", [])
    if fuel_types:
        fuel_list = ", ".join(fuel_types)
        message += f"⛽ *Available Fuel Types:* {fuel_list}\n\n"

    # ---------------------------
    # ENGINE DETAILS
    # ---------------------------
    engine_info = car_data.get("engine", {})
    if engine_info:
        message += "🔧 *ENGINE SPECIFICATIONS*\n"
        message += "─────────────────────────\n"

        for fuel_type, engine_data in engine_info.items():
            fuel_display = fuel_type.replace("_", " ").title()
            displacement = engine_data.get("displacement", "N/A")
            power = engine_data.get("max_power", "N/A")
            torque = engine_data.get("max_torque", "N/A")

            message += (
                f"• *{fuel_display}*\n"
                f"  Displacement: {displacement}\n"
                f"  Power: {power}\n"
                f"  Torque: {torque}\n"
            )
        message += "\n"

    # ---------------------------
    # MILEAGE
    # ---------------------------
    mileage_info = car_data.get("mileage", {})
    if mileage_info:
        message += "⛽ *FUEL EFFICIENCY*\n"
        message += "──────────────────\n"

        for fuel_variant, mileage in mileage_info.items():
            fuel_display = fuel_variant.replace("_", " ").title()
            message += f"• {fuel_display}: {mileage}\n"

        message += "\n"

    # ---------------------------
    # VARIANTS & PRICES
    # ---------------------------
    variants = car_data.get("variants", [])
    if variants:
        message += "💰 *VARIANTS & PRICING*\n"
        message += "─────────────────────\n"

        for variant in variants[:4]:
            v_name = variant.get("name", "N/A")
            v_fuel = variant.get("fuel", "Petrol")
            v_trans = variant.get("transmission", "Manual")
            v_price = variant.get("price_range", "Price on request")

            message += (
                f"• *{v_name}* ({v_fuel})\n"
                f"  {v_trans} — {v_price}\n"
            )

        if len(variants) > 4:
            message += f"… and *{len(variants) - 4} more variants*\n"

        message += "\n"

    # ---------------------------
    # KEY FEATURES
    # ---------------------------
    features = car_data.get("features", [])
    if features:
        message += "✨ *KEY FEATURES*\n"
        message += "───────────────\n"

        for i, feature in enumerate(features[:6], start=1):
            message += f"{i}. {feature}\n"

        if len(features) > 6:
            message += f"… and *{len(features) - 6} more features*\n"

        message += "\n"

    # ---------------------------
    # CACHE METADATA
    # ---------------------------
    cache_metadata = car_data.get("cache_metadata", {})
    cached_at = cache_metadata.get("cached_at")

    if cached_at:
        message += f"ℹ️ *Data cached on:* {cached_at[:20]}\n"

    # ---------------------------
    # FINAL RESPONSE
    # ---------------------------
    response = {
        "status": "success",
        "step": "car_details",
        "message": message,
        "hasButtons": True,
        "carData": car_data,
        "dealership": {},
        "data_source": "specifications"
    }

    return response


def format_all_cars_message(all_cars_result: Dict[str, Any]) -> Dict[str, Any]:
    """Format all cars listing with WhatsApp-friendly format - Grouped by Dealership"""
    print("🔧 DEBUG: format_all_cars_message called with NEW CODE!")  # Debug print

    # Header section
    cars_text = "🚗 *ALL AVAILABLE CARS*\n"
    cars_text += "━━━━━━━━━━━━━━━━━━━━━━\n"
    cars_text += f"📊 Total: *{all_cars_result['total_found']}* cars available\n\n"

    buttons = []
    
    cars_text += "👇 *Select any car for detailed information*"

    # Create WhatsApp-style buttons with all car names
    car_names = [car.get('name', 'Unknown Car') for car in all_cars_result["cars"]]

    # Create a single button group with all car names (WhatsApp format)
    buttons = [{
        "data": car_names,
        "data_type": "list",
        # "message": "Select a car for details:"
    }]

    return {
        "status": "success",
        "message": cars_text,
        "buttons": buttons,
        "hasButtons": True,
        "whatsapp_friendly": True
    }
def format_cars_message(cars: list, dealership: dict = None, dealership_type: str = None) -> dict:
    """
    Format car list for WhatsApp based on dealership type.
    """
    if dealership_type is None:
        dealership_type = os.getenv('BRAND_NAME', 'Cars').lower()

    buttons = []
    for i, car in enumerate(cars, 1):
        car_name = car.get("name", "Unknown Car")
        message += f"{i}. *{car_name}* - {car.get('category', 'Unknown')}\n"

    message += "\n👇 *Select a car to view details:*"

    return {
        "status": "success",
        "step": f"{dealership_type.lower()}_cars",
        "message": message,
        "buttons": buttons,
        "hasButtons": True,
        "dealership": {},
        "whatsapp_friendly": True
    }
