import os
import httpx
import logging
from config import WHATSAPP_PHONE_ID, WHATSAPP_ACCESS_TOKEN

logger = logging.getLogger(__name__)

async def send_whatsapp_message(user_phone: str, message: str):
    """
    Send a WhatsApp message to a user.
    Uses template for session expiry (required outside 24h window), otherwise sends as text.
    """
    url = f"https://graph.facebook.com/v23.0/{WHATSAPP_PHONE_ID}/messages"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {WHATSAPP_ACCESS_TOKEN}"
    }
    
    # Use template for session expiry, otherwise send as text message
    if message == "👉 Your session has expired due to inactivity. Please restart the conversation by sending a 'Hi' message.":
        payload = {
            "messaging_product": "whatsapp",
            "to": user_phone,
            "type": "template",
            "template": {
                "name": "session_expiry",
                "language": {"code": "en"}
            }
        }
    else:
        payload = {
            "messaging_product": "whatsapp",
            "to": user_phone,
            "type": "text",
            "text": {"body": message}
        }

    async with httpx.AsyncClient() as client:
        response = await client.post(url, headers=headers, json=payload)
    
    # logger.debug(f"WhatsApp response: {response.json()}")
    return response.text
