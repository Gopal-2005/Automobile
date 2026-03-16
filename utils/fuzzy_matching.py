"""
Fuzzy matching utilities for car name searches and typo correction.
"""

import difflib
import logging
from typing import List, Optional

logger = logging.getLogger(__name__)


def find_closest_car_name(query_name: str, car_names: List[str], threshold: float = 0.6) -> Optional[str]:
    """
    Find the closest matching car name using fuzzy matching
    
    Args:
        query_name (str): The potentially misspelled car name
        car_names (List[str]): List of valid car names
        threshold (float): Minimum similarity threshold (0.0 to 1.0)
        
    Returns:
        str or None: The closest matching car name or None if no good match
    """
    if not query_name or not car_names:
        return None
    
    query_name = query_name.lower().strip()
    
    # Try exact match first
    for car_name in car_names:
        if query_name == car_name.lower():
            return car_name
    
    # Use fuzzy matching
    matches = difflib.get_close_matches(
        query_name,
        [name.lower() for name in car_names],
        n=1,
        cutoff=threshold
    )
    
    if matches:
        # Find the original case version
        matched_lower = matches[0]
        for car_name in car_names:
            if car_name.lower() == matched_lower:
                logger.info(f"🔍 Fuzzy matched '{query_name}' to '{car_name}'")
                return car_name
    
    return None


def extract_car_names_with_fuzzy_matching(query: str, all_car_names: List[str]) -> List[str]:
    """
    Extract car names from query with fuzzy matching support
    
    Args:
        query (str): The user query
        all_car_names (List[str]): List of all available car names
        
    Returns:
        list: List of matched car names
    """
    matched_cars = []
    query_lower = query.lower()
    
    # First, try exact substring matches
    for car_name in all_car_names:
        if car_name.lower() in query_lower:
            matched_cars.append(car_name)
    
    # If no exact matches, try fuzzy matching on individual words
    if not matched_cars:
        words = query.split()
        for word in words:
            if len(word) > 3:  # Only match words longer than 3 characters
                match = find_closest_car_name(word, all_car_names, threshold=0.7)
                if match and match not in matched_cars:
                    matched_cars.append(match)
    
    return matched_cars
