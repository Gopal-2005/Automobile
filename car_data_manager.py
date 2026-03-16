from typing import Dict, Any, List, Optional
from datetime import datetime
import logging
from dynamic_model_loader import CAR_DATA_REGISTRY, CAR_NAME_MAPPINGS

logger = logging.getLogger(__name__)


class CarDataManager:
    def __init__(self, cars_data: Dict[str, Any]):
        self.cars = cars_data # This is DynamicCarRegistry
        self.last_loaded = datetime.now()

    def _normalize(self, value: str) -> str:
        return value.lower().replace(" ", "_").replace("-", "_")

    # Removed _build_indexes as it caches stale data

    def get_car_data(self, car_name: str) -> Optional[Dict[str, Any]]:
        """Fetch fresh car data from Redis via DynamicCarRegistry"""
        if not car_name:
            return None
            
        # 1. Try direct lookup in registry (if name matches key)
        if car_name in self.cars:
            return self.cars[car_name]
            
        # 2. Try normalized name mapping
        normalized_name = self._normalize(car_name)
        
        # Check against mappings
        for map_name, canonical in CAR_NAME_MAPPINGS.items():
            if self._normalize(map_name) == normalized_name:
                 return self.cars.get(canonical)
            if self._normalize(canonical) == normalized_name:
                 return self.cars.get(canonical)

        # 3. Fallback: Iterate keys (DynamicCarRegistry keys are generic)
        # This is fast because it only iterates keys, not full data
        for key in self.cars.keys():
            if self._normalize(key) == normalized_name:
                return self.cars[key]
                
        return None

    def search_cars(self, query: str) -> List[Dict[str, Any]]:
        """Search cars by iterating fresh data from Redis"""
        query = query.lower()
        results = []

        # Iterate specific keys to fetch fresh data
        # Note: This fetches ALL cars from Redis. Might be slow if many cars.
        # But required for "fresh search". 
        for key, car in self.cars.items():
            if not car: continue
            
            # Check name
            if query in car.get("name", "").lower():
                results.append(car)
                continue
                
            # Check category
            if query in car.get("category", "").lower():
                results.append(car)
                continue
                
            # Check fuel
            for fuel in car.get("fuel_types", []):
                if query in fuel.lower():
                    results.append(car)
                    break
                    
        return results

    def get_all_cars(self) -> Dict[str, Any]:
        """Return the dynamic registry which behaves like a dict"""
        return self.cars

    def get_stats(self):
        return {
            "total_cars": len(self.cars.keys()), # Only count keys to avoid fetching all
            "last_loaded": datetime.now().isoformat() # Always fresh
        }

# --- Initialization ---
# Initialize with the Dynamic Registry
car_data_manager = CarDataManager(CAR_DATA_REGISTRY)
get_car_data = car_data_manager.get_car_data
