"""
Insurance Reminder Service
==========================

Monitors a Google Sheet for insurance expiry dates
and sends WhatsApp reminders at multiple intervals (30, 15, 7 days).
"""
import logging

# Configure logger
logger = logging.getLogger(__name__)


import os
import sys
import time
import asyncio
from datetime import datetime
from typing import Optional, List

import gspread
import httpx
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

# ------------------------------
# 🔐 Load Environment Variables
# ------------------------------
load_dotenv()

# Hardcoded credentials (USER REQUEST)
WHATSAPP_PHONE_ID = "1040319462490684"
WHATSAPP_ACCESS_TOKEN = "EAARAyH6ShBMBQuUYbF2tZCrAWhI7NZAryOr2GrgSOsZBtZBiFIf2FHyNEqVfyXTePbx7IVDQp9Jbvsy1qUZBfFuF3wWiavdqTvWdOzXt0ZBTYmEiubQsfCufq7xlpemj8YCkKXO07hYoe7z5EFnfpW0pZAWTQNUUGZCjmQPxb7MR0xjBOKd642jTa78XndOgKy8KP5urj2sfhErhkkC7TWgTLUlxeRYbuyFMlmbo3bZCXaz546ZCOK4aLcjPMZAA99SpUCPJGKcbdZCdG81eoNyFjU31RzHczQhlO8mUmKXZBLVH88ZAhDeAZDZD"

INSURANCE_SHEET_ID = os.getenv(
    "INSURANCE_REMINDER_SHEET_ID",
    "1MR1zo9lbzwT_B95rGMfFRzz88Sm2IXpQTk9DHdcSZKc",
)
INSURANCE_SHEET_NAME = os.getenv("INSURANCE_REMINDER_SHEET_NAME", "Insurance")
CHECK_INTERVAL = int(os.getenv("INSURANCE_CHECK_INTERVAL", "10"))

# Multiple reminder intervals (in days before expiry)
REMINDER_INTERVALS = [30, 15, 7]  # Send reminders at 30, 15, and 7 days before expiry

if WHATSAPP_PHONE_ID:
    print(f"🔍 DEBUG: Using Hardcoded WHATSAPP_PHONE_ID: '{WHATSAPP_PHONE_ID}'")
else:
    print("❌ ERROR: WHATSAPP_PHONE_ID not set!")

# Determine project root (parent of 'services' dir)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CRED_JSON_PATH = os.getenv("GOOGLE_CREDENTIALS_PATH", os.path.join(BASE_DIR, "credentials.json"))

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

# ------------------------------
# 📊 Google Sheet Connection
# ------------------------------
def get_google_sheet():
    try:
        creds = Credentials.from_service_account_file(
            CRED_JSON_PATH, scopes=SCOPES
        )
        client = gspread.authorize(creds)
        sheet = client.open_by_key(INSURANCE_SHEET_ID).worksheet(
            INSURANCE_SHEET_NAME
        )
        print(f"✅ Connected to Google Sheet: {INSURANCE_SHEET_ID}")
        return sheet
    except Exception as e:
        print(f"❌ Google Sheet connection failed: {e}")
        sys.exit(1)

# ------------------------------
# 📅 Date Utilities
# ------------------------------
def parse_date(date_str: str) -> Optional[datetime]:
    if not date_str:
        return None

    date_str = date_str.strip()
    formats = [
        "%d/%m/%Y",  # DD/MM/YYYY
        "%d-%m-%Y",  # DD-MM-YYYY
        "%Y-%m-%d",  # YYYY-MM-DD
        "%m/%d/%Y",  # MM/DD/YYYY
        "%m-%d-%Y",  # MM-DD-YYYY (added)
        "%d/%m/%y",  # DD/MM/YY
        "%d-%m-%y",  # DD-MM-YY
    ]

    for fmt in formats:
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            pass

    print(f"⚠️ Invalid date format: {date_str}")
    return None

def days_until_expiry(expiry_date: datetime) -> int:
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    expiry = expiry_date.replace(hour=0, minute=0, second=0, microsecond=0)
    return (expiry - today).days

# ------------------------------
# 📋 Reminder Tracking
# ------------------------------
def get_sent_reminders(status: str) -> List[int]:
    """
    Parse the status column to find which reminders have been sent.
    Status format: "30d ✅ | 15d ✅ | 7d ⏳"
    Returns list of intervals that have been sent (e.g., [30, 15])
    """
    sent = []
    for interval in REMINDER_INTERVALS:
        if f"{interval}d ✅" in status or f"{interval}d ❌" in status:
            sent.append(interval)
    return sent

def get_next_reminder(days_left: int, sent_reminders: List[int]) -> Optional[int]:
    """
    Determine if a reminder should be sent based on days left and what's already sent.
    Returns the interval to send, or None if no reminder needed.
    """
    for interval in REMINDER_INTERVALS:
        # Check if this interval hasn't been sent yet and we're at or past its trigger point
        if interval not in sent_reminders and days_left <= interval:
            return interval
    return None

def format_status(sent_reminders: List[int]) -> str:
    """Format the status column showing which reminders have been sent."""
    parts = []
    for interval in REMINDER_INTERVALS:
        if interval in sent_reminders:
            parts.append(f"{interval}d ✅")
        else:
            parts.append(f"{interval}d ⏳")
    return " | ".join(parts)

def get_urgency_message(days_left: int, interval: int) -> str:
    """Get appropriate message based on urgency level."""
    if interval == 7 or days_left <= 7:
        return "⚠️ URGENT: Your insurance expires very soon!"
    elif interval == 15 or days_left <= 15:
        return "📢 Reminder: Your insurance expiry is approaching."
    else:
        return "📋 Advance Notice: Your insurance will expire soon."

# ------------------------------
# 💬 WhatsApp Template Message
# ------------------------------
async def send_dynamic_insurance_message(
    phone: str,
    customer_name: str,
    expiry_date_str: str,
    days_left: int,
    interval: int,
    policy_name: str = "Vehicle Insurance",
    vehicle_number: str = "N/A",
) -> bool:

    if not WHATSAPP_PHONE_ID or not WHATSAPP_ACCESS_TOKEN:
        print("❌ WhatsApp credentials missing")
        return False

    # Sanitize phone number
    phone = phone.strip().replace(" ", "").replace("+", "").replace("-", "")
    if len(phone) == 10:
        phone = "91" + phone  # Default to India if 10 digits
    
    logger.info(f"DEBUG: Sending to {phone} with payload details: Name={customer_name}, Policy={policy_name}, Vehicle={vehicle_number}, Expiry={expiry_date_str}")

    url = f"https://graph.facebook.com/v23.0/{WHATSAPP_PHONE_ID}/messages"

    headers = {
        "Authorization": f"Bearer {WHATSAPP_ACCESS_TOKEN}",
        "Content-Type": "application/json",
    }

    payload = {
        "messaging_product": "whatsapp",
        "to": phone,
        "type": "template",
        "template": {
            "name": "insurance_followup",
            "language": {"code": "en"},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": customer_name},     # {{1}}
                        {"type": "text", "text": policy_name},       # {{2}}
                        {"type": "text", "text": vehicle_number},   # {{3}} - Vehicle Number
                        {"type": "text", "text": expiry_date_str},   # {{4}}
                    ],
                }
            ],
        },
    }

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                url, headers=headers, json=payload
            )

            if response.status_code in (200, 201):
                print(f"✅ {interval}-day reminder sent to {customer_name}")
                return True

            print(f"❌ WhatsApp API error: {response.text}")
            logger.error(f"❌ WhatsApp API error: {response.text}")
            return False

    except Exception as e:
        print(f"⚠️ WhatsApp exception: {e}")
        return False

# ------------------------------
# 🚀 Main Service Loop
# ------------------------------
def monitor_insurance_sheet():
    print("=" * 60)
    print("🔔 Insurance Reminder Service Started")
    print("=" * 60)
    print(f"📅 Reminder Intervals: {REMINDER_INTERVALS} days before expiry")
    print(f"⏰ Check Interval: {CHECK_INTERVAL} seconds")
    print("=" * 60)

    sheet = get_google_sheet()

    try:
        while True:
            print(
                f"\n🔍 Checking... {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
            )

            rows = sheet.get_all_values()
            if len(rows) < 2:
                time.sleep(CHECK_INTERVAL)
                continue

            reminders_sent = 0

            for row_index, row in enumerate(rows[1:], start=2):
                name = row[0].strip() if len(row) > 0 else ""
                phone = (
                    row[1].strip().replace(" ", "").replace("+", "")
                    if len(row) > 1
                    else ""
                )
                date_str = row[2].strip() if len(row) > 2 else ""
                # Column D (index 3) is "start sending" - skip
                # User Format: Name | Phone | Expiry Date | Policy Name | Start Date | Vehicle Number | Status
                # Indices:      0   |   1   |      2      |      3      |     4      |       5        |   6

                vehicle_number = row[5].strip() if len(row) > 5 else "N/A"
                status = row[6].strip() if len(row) > 6 else ""
                policy_name = row[3].strip() if len(row) > 3 else "Vehicle Insurance"
                if not policy_name:
                    policy_name = "Vehicle Insurance"

                if len(row) > 0:
                     print(f"🔍 DEBUG: Parsed Row -> Name='{name}', Phone='{phone}', Date='{date_str}', Vehicle='{vehicle_number}', Policy='{policy_name}'")

                if not name or not phone:
                    print(f"⚠️ Skipping row due to missing Name or Phone: {row}")
                    continue

                expiry_date = parse_date(date_str)
                if not expiry_date:
                    print(f"⚠️ Skipping row due to invalid/missing date: '{date_str}'")
                    continue

                days_left = days_until_expiry(expiry_date)
                
                # Skip if expired
                if days_left < 0:
                    continue

                # Get which reminders have already been sent
                sent_reminders = get_sent_reminders(status)
                
                # Check if we need to send a reminder at this interval
                next_reminder = get_next_reminder(days_left, sent_reminders)
                
                if next_reminder is not None:
                    print(
                        f"📞 Sending {next_reminder}-day reminder to {name} ({phone}) "
                        f"- Expires in {days_left} days"
                    )

                    success = asyncio.run(
                        send_dynamic_insurance_message(
                            phone,
                            name,
                            expiry_date.strftime("%d-%m-%Y"),
                            days_left,
                            next_reminder,
                            policy_name=policy_name,
                            vehicle_number=vehicle_number if vehicle_number else "N/A",
                        )
                    )

                    if success:
                        # Add this interval to sent reminders
                        sent_reminders.append(next_reminder)
                        new_status = format_status(sent_reminders)
                        # Column G is index 6, so we update cell at column 7
                        sheet.update_cell(row_index, 7, new_status)  
                        reminders_sent += 1
                    else:
                        # Mark as failed for this interval
                        sheet.update_cell(
                            row_index, 7,  # Column G indicates status
                            f"{status} | {next_reminder}d ❌ Failed"
                        )

            if reminders_sent > 0:
                print(f"📊 Sent {reminders_sent} reminder(s) this cycle")
            
            print(f"⏰ Sleeping {CHECK_INTERVAL}s...")
            time.sleep(CHECK_INTERVAL)

    except KeyboardInterrupt:
        print("\n🛑 Service stopped by user")

    except Exception as e:
        print(f"❌ Fatal error: {e}")
        import traceback
        traceback.print_exc()
        time.sleep(5)

    finally:
        print("✅ Service stopped")

# ------------------------------
# ▶️ Entry Point
# ------------------------------
if __name__ == "__main__":
    monitor_insurance_sheet()


# ------------------------------
# 🔄 Async Background Task (for FastAPI integration)
# ------------------------------
async def start_insurance_reminder_background():
    """
    Async version of the insurance reminder service for running as a background task.
    This is called from the main FastAPI app lifespan.
    """
    import asyncio
    
    print("=" * 60)
    print("🔔 Insurance Reminder Background Service Started")
    print("=" * 60)
    print(f"📅 Reminder Intervals: {REMINDER_INTERVALS} days before expiry")
    print(f"⏰ Check Interval: {CHECK_INTERVAL} seconds")
    print("=" * 60)

    try:
        sheet = get_google_sheet()
    except SystemExit:
        print("⚠️ Insurance Reminder: Could not connect to Google Sheet, service disabled")
        return

    try:
        while True:
            try:
                print(
                    f"\n🔍 [Insurance] Checking... {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
                )

                rows = sheet.get_all_values()
                if len(rows) < 2:
                    await asyncio.sleep(CHECK_INTERVAL)
                    continue

                reminders_sent = 0

                for row_index, row in enumerate(rows[1:], start=2):
                    name = row[0].strip() if len(row) > 0 else ""
                    phone = (
                        row[1].strip().replace(" ", "").replace("+", "")
                        if len(row) > 1
                        else ""
                    )
                    date_str = row[2].strip() if len(row) > 2 else ""
                    # Column D (index 3) is "start sending" - skip
                    # User Format: Name | Phone | Expiry Date | Policy Name | Start Date | Vehicle Number | Status
                    # Indices:      0   |   1   |      2      |      3      |     4      |       5        |   6
                    
                    vehicle_number = row[5].strip() if len(row) > 5 else "N/A"
                    status = row[6].strip() if len(row) > 6 else ""
                    policy_name = row[3].strip() if len(row) > 3 else "Vehicle Insurance"
                    if not policy_name:
                        policy_name = "Vehicle Insurance"

                    if not name or not phone:
                        continue
                    
                    if len(row) > 0:
                        logger.info(f"🔍 DEBUG: Parsed Row -> Name='{name}', Phone='{phone}', Date='{date_str}', Vehicle='{vehicle_number}', Policy='{policy_name}'")

                    if not name or not phone:
                        logger.warning(f"⚠️ Skipping row due to missing Name or Phone: {row}")
                        continue

                    expiry_date = parse_date(date_str)
                    if not expiry_date:
                        logger.warning(f"⚠️ Skipping row due to invalid/missing date: '{date_str}'")
                        continue

                    days_left = days_until_expiry(expiry_date)
                    
                    # Skip if expired
                    if days_left < 0:
                        continue

                    # Get which reminders have already been sent
                    sent_reminders = get_sent_reminders(status)
                    
                    # Check if we need to send a reminder at this interval
                    next_reminder = get_next_reminder(days_left, sent_reminders)
                    
                    if next_reminder is not None:
                        print(
                            f"📞 [Insurance] Sending {next_reminder}-day reminder to {name} ({phone}) "
                            f"- Expires in {days_left} days"
                        )

                        success = await send_dynamic_insurance_message(
                            phone,
                            name,
                            expiry_date.strftime("%d-%m-%Y"),
                            days_left,
                            next_reminder,
                            policy_name=policy_name,
                            vehicle_number=vehicle_number if vehicle_number else "N/A",
                        )

                        if success:
                            # Add this interval to sent reminders
                            sent_reminders.append(next_reminder)
                            new_status = format_status(sent_reminders)
                            sheet.update_cell(row_index, 7, new_status)  # Column G
                            reminders_sent += 1
                        else:
                            # Mark as failed for this interval
                            sheet.update_cell(
                                row_index, 7,  # Column G
                                f"{status} | {next_reminder}d ❌ Failed"
                            )

                if reminders_sent > 0:
                    print(f"📊 [Insurance] Sent {reminders_sent} reminder(s) this cycle")

            except Exception as e:
                print(f"⚠️ [Insurance] Error in check cycle: {e}")

            await asyncio.sleep(CHECK_INTERVAL)

    except asyncio.CancelledError:
        print("🔔 [Insurance] Background service cancelled")
        raise
    except Exception as e:
        print(f"❌ [Insurance] Fatal error: {e}")
        import traceback
        traceback.print_exc()
