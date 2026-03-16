import os
import json
from dotenv import load_dotenv
from redis_client_manager import load_car_data_from_redis, load_text_file

load_dotenv()

# --- Configuration & Mappings ---

# Get Brand/Showroom info from env
BRAND_NAME = os.getenv('BRAND_NAME', 'Kia')
SHOWROOM_NAME = os.getenv('SHOWROOM_NAME', 'Gajraj Kia')
MAIN_MENU_KEY = os.getenv('MAIN_MENU_KEY', 'gajraj_kia')

# Valid Car Names Mapping (could be moved to a config file/DB later)
CAR_NAME_MAPPINGS = {
    # Sonet variants
    'sonet': 'Sonet',
    'kia sonet': 'Sonet',
    
    # Syros variants
    'syros': 'Syros',
    'kia syros': 'Syros',
    
    # Seltos variants
    'seltos': 'Seltos',
    'kia seltos': 'Seltos',
    
    # Carens variants
    'carens': 'Carens',
    'kia carens': 'Carens',
    'carens ev': 'Carens EV',
    'kia carens ev': 'Carens EV',
    
    # Carnival variants
    'carnival': 'Carnival',
    'kia carnival': 'Carnival',
    'carnival limousine': 'Carnival',
    
    # EV6 variants
    'ev6': 'EV6 Standard',
    'kia ev6': 'EV6 Standard',
    'ev6 standard': 'EV6 Standard',

    
    # EV9 variants
    'ev9': 'EV9',
    'kia ev9': 'EV9',
    'ev9 gt line': 'EV9',
    'ev9 gt-line': 'EV9',
}

# Mapping of Car Names to Redis Keys (must match actual JSON file names)
CAR_REDIS_KEY_MAPPING = {
    'Sonet': 'sonet',
    'Syros': 'syros',
    'Seltos': 'seltos',
    'Carens': 'carens',
    'Carnival': 'carnival',
    'EV6 Standard': 'ev6_standard',

    'EV9': 'ev9',
    'Carens EV': 'carens_ev',
    'Main Menu': MAIN_MENU_KEY
}

# --- Lazy Loading Classes ---

class DynamicCarRegistry(dict):
    """
    A dictionary-like class that fetches car data from Redis only when accessed.
    No local caching is performed to ensure freshness.
    """
    def __getitem__(self, key):
        # Determine accessible keys
        if key in CAR_REDIS_KEY_MAPPING:
             redis_key = CAR_REDIS_KEY_MAPPING[key]
             # Fetch fresh every time
             return load_car_data_from_redis(redis_key)
        
        # Fallback for keys not in explicit mapping but generic logic?
        # For now, strict mapping or return empty dict
        return {}

    def get(self, key, default=None):
        try:
            if key in CAR_REDIS_KEY_MAPPING:
                return self[key]
            return default
        except KeyError:
            return default

    def keys(self):
        return CAR_REDIS_KEY_MAPPING.keys()
        
    def __contains__(self, key):
        return key in CAR_REDIS_KEY_MAPPING

    def __iter__(self):
        return iter(CAR_REDIS_KEY_MAPPING.keys())

    def items(self):
        for key in self.keys():
            yield key, self[key]

    def values(self):
        for key in self.keys():
            yield self[key]

class DynamicMainMenu(dict):
    """
    Auto-fetches main menu data when accessed.
    """
    def __getitem__(self, key):
        # We need to fetch the WHOLE main menu data because it's usually requested as a whole or checked
        # However, to behave like a dict of actions, we fetch the main menu JSON
        data = self._fetch_data()
        return data.get(key)
        
    def _fetch_data(self):
        data = load_car_data_from_redis(MAIN_MENU_KEY)
        # Unwrap the outer key (e.g., "karuna_Hyundai") to get the actual menu data
        if data and MAIN_MENU_KEY in data:
            return data[MAIN_MENU_KEY]
        return data if data else {}

    def get(self, key, default=None):
        data = self._fetch_data()
        return data.get(key, default)

    def __contains__(self, key):
        data = self._fetch_data()
        return key in data

    def __iter__(self):
        data = self._fetch_data()
        return iter(data)

    def keys(self):
        data = self._fetch_data()
        return data.keys()

    def items(self):
        data = self._fetch_data()
        return data.items()

    def values(self):
        data = self._fetch_data()
        return data.values()

# --- Instantiation ---

CAR_DATA_REGISTRY = DynamicCarRegistry()
MAIN_MENU_DATA = DynamicMainMenu()


# --- Helper Functions ---

def get_car_data_from_redis_by_name(car_name):
    """
    Dynamically get car data locally via Registry (which hits Redis).
    """
    # Check mappings first
    if car_name in CAR_NAME_MAPPINGS:
        car_name = CAR_NAME_MAPPINGS[car_name]
        
    return CAR_DATA_REGISTRY.get(car_name, {})

def get_main_menu_data():
    """Fetch main menu data manually if needed"""
    return MAIN_MENU_DATA._fetch_data()

# --- Prompt & Knowledge Base Loading ---

def load_system_prompt():
    """Load system prompt from txt file"""
    return load_text_file('system_prompt.txt')

def load_information_file():
    """Load knowledge base from txt file"""
    return load_text_file('knowledge_base.txt')

def create_enhanced_system_prompt(base_prompt, knowledge_base_content):
    """
    Combine base prompt with knowledge base and inject brand details.
    """
    # Inject Brand/Showroom info
    enhanced_prompt = base_prompt.replace("Kia", BRAND_NAME)
    
    # Append Knowledge Base
    if knowledge_base_content:
        enhanced_prompt += f"\n\n### {BRAND_NAME} Knowledge Base\n{knowledge_base_content}"
        
    return enhanced_prompt
