# ============================================================================
# REDIS CLIENT MANAGER - Common Loading Logic
# ============================================================================

import os
import json
import redis
from datetime import time
import time as time_module

def load_text_file(filename: str) -> str:
    """
    Loads text content from a specified file.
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

# Initialize Redis connection
try:
    # Optimize Redis connection with connection pooling and timeouts
    redis_client = redis.Redis(
        host=os.getenv('REDIS_HOST', 'localhost'),
        port=int(os.getenv('REDIS_PORT', 6379)),
        db=int(os.getenv('REDIS_DB', 0)),
        password=os.getenv('REDIS_PASSWORD', None),
        # decode_responses=True,
        socket_connect_timeout=2,  # 2 second connection timeout
        socket_timeout=2,          # 2 second socket timeout
        retry_on_timeout=True,
        health_check_interval=30,  # Health check every 30 seconds
        max_connections=10         # Connection pool size
    )
    # Test connection with timeout
    redis_client.ping()
    print("✅ Connected to Redis successfully with optimized settings")
except Exception as e:
    print(f"❌ Redis connection failed: {e}")
    redis_client = None

def load_car_json(file_path):
    """Load a car JSON file and return its content (fallback method)"""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"Warning: Car file not found: {file_path}")
        return {}
    except json.JSONDecodeError as e:
        print(f"Error parsing JSON file {file_path}: {e}")
        return {}

def load_car_data_from_redis(redis_key):
    """Load car data from Redis using the provided key with timeout optimization and retries"""
    if not redis_client:
        print(f"❌ Redis not available, cannot fetch data for key: {redis_key}")
        return {}

    max_retries = 3
    for attempt in range(max_retries):
        try:
            # Use pipeline for better performance if multiple keys needed
            data = redis_client.get(redis_key)
            if data:
                json_data = json.loads(data.decode('utf-8'))
                # print(f"✅ Successfully loaded data from Redis for key: {redis_key}")
                return json_data
            else:
                if attempt == max_retries - 1:
                    print(f"❌ Key '{redis_key}' not found in Redis after {max_retries} attempts")
                # Wait briefly before retrying if key not found (might be syncing)
                time_module.sleep(0.1)
                
        except redis.TimeoutError:
            print(f"⏰ Redis timeout for key '{redis_key}' (Attempt {attempt+1}/{max_retries})")
            if attempt == max_retries - 1:
                return {}
            time_module.sleep(0.2)
        except Exception as e:
             if attempt == max_retries - 1:
                print(f"❌ Error fetching data from Redis for key '{redis_key}': {e}")
                return {}
             time_module.sleep(0.1)
    
    return {}
