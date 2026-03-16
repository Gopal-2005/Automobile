"""
Tool definitions for Gemini AI function calling
Natural language focused - let the LLM decide which function to call based on user intent
"""

TOOL_DEF = [
    {
        "function_declarations": [
            {
                "name": "get_all_cars",
                "description": "Use this when customers want to see all available Kia cars, browse the complete Kia inventory, or ask 'show me all Kia models', 'show me cars', 'what Kia cars do you have', 'all Kia cars', 'all models', 'Kia models', 'i want to buy a Kia car', 'looking for Kia cars', 'car options', 'browse Kia', etc. Shows ALL Kia vehicles including SUVs, MPVs, and EVs with interactive buttons.",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": []
                }
            },
            {
                "name": "get_cars_by_category",
                "description": "Use this when customers specifically ask for Kia cars by category. Examples: 'show me Kia SUVs', 'Kia MPVs', 'Kia EV', 'premium Kia cars', 'budget Kia cars', etc.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "description": "The vehicle category: 'suv', 'mpv', 'ev', 'compact suv', or 'luxury mpv'",
                            "enum": ["suv", "mpv", "ev", "compact suv", "luxury mpv"]
                        }
                    },
                    "required": ["category"]
                }
            },
            {
                "name": "search_cars",
                "description": "Use this when customers search for specific Kia cars by name, features, fuel type, price range, or category. Examples: 'seltos', 'sonet', 'carens', 'ev6', 'carnival', 'cars under 20 lakhs', 'diesel automatic', '7 seater', 'sunroof cars', etc.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "The customer's search query - can be Kia car name, fuel type, price range, category, seating capacity, or any car-related criteria"
                        }
                    },
                    "required": ["query"]
                }
            },
            {
                "name": "show_car_details",
                "description": "Use this when customers ask for detailed information about a specific Kia car model. Examples: 'tell me about Seltos', 'Carens details', 'show me Sonet specs', 'EV6 features', 'Carnival price', etc.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "car_id": {
                            "type": "string",
                            "description": "The name or ID of the specific Kia car the customer wants details about"
                        }
                    },
                    "required": ["car_id"]
                }
            }
        ]
    }
]