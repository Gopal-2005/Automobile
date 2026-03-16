
import os
import asyncio
import httpx
from dotenv import load_dotenv

# Force load dotenv
load_dotenv()

# Import config to see what it has
try:
    import config
    print(f"Config Import: Success")
except ImportError as e:
    print(f"Config Import: Failed ({e})")
    config = None

WHATSAPP_PHONE_ID = os.getenv("WHATSAPP_PHONE_ID")
WHATSAPP_ACCESS_TOKEN = os.getenv("WHATSAPP_ACCESS_TOKEN")

print(f"--- Environment Debug ---")
print(f"WHATSAPP_PHONE_ID: {repr(WHATSAPP_PHONE_ID)}")
if WHATSAPP_ACCESS_TOKEN:
    print(f"WHATSAPP_ACCESS_TOKEN: {repr(WHATSAPP_ACCESS_TOKEN[:10])}...")
else:
    print(f"WHATSAPP_ACCESS_TOKEN: None")

if config:
    print(f"--- Config Module Debug ---")
    print(f"config.WHATSAPP_PHONE_ID: {repr(getattr(config, 'WHATSAPP_PHONE_ID', 'Not Found'))}")
    # Check if config has raw or processed
    
async def test_send():
    if not WHATSAPP_PHONE_ID or not WHATSAPP_ACCESS_TOKEN:
        print("Missing credentials, cannot test.")
        return

    url = f"https://graph.facebook.com/v23.0/{WHATSAPP_PHONE_ID.strip()}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_ACCESS_TOKEN.strip()}",
        "Content-Type": "application/json",
    }
    
    # Use the sample payload from user's cURL that worked
    payload = {
        "messaging_product": "whatsapp",
        "to": "916301736775", 
        "type": "template",
        "template": {
          "name": "insurance_followup",
          "language": {
            "code": "en"
          },
          "components": [
            {
              "type": "body",
              "parameters": [
                {
                  "type": "text",
                  "text": "Bhanu Prakash"
                },
                {
                  "type": "text",
                  "text": "Vehicle Insurance"
                },
                {
                  "type": "text",
                  "text": "KA01AB1234"
                },
                {
                  "type": "text",
                  "text": "02-02-2026"
                }
              ]
            }
          ]
        }
    }
    
    print(f"Sending to URL: {url}")
    print(f"Headers: {str(headers)[:50]}...")
    
    async with httpx.AsyncClient() as client:
        response = await client.post(url, headers=headers, json=payload)
        print(f"Response Code: {response.status_code}")
        print(f"Response Body: {response.text}")

if __name__ == "__main__":
    asyncio.run(test_send())
