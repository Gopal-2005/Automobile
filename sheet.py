import os
import json
import logging
import time
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import httplib2
import google_auth_httplib2

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Define request model
class generaterequest(BaseModel):
    prompt: str
    user_id: str
    liveagent_status: int = 0

# Initialize FastAPI app
app = FastAPI()

# Global variables
SESSION_ID = {}
model = None  # This would be your AI model initialization

# Google Sheets integration class
class GoogleSheetsManager:
    """
    Google Sheets integration for storing Meta form submissions
    """
    
    def __init__(self):
        self.service = None
        # Support multiple spreadsheet IDs
        self.spreadsheet_id_sales = os.getenv('GOOGLE_SHEETS_ID_SALES')
        self.spreadsheet_id_service = os.getenv('GOOGLE_SHEETS_ID_SERVICE')
        # Fallback to legacy single sheet ID for backward compatibility
        self.spreadsheet_id = os.getenv('GOOGLE_SHEETS_ID')
        
        # Insurance Contact Sheet ID (Hardcoded as per request)
        self.insurance_contact_sheet_id = "1CFAeuOAQQ3y9rJuJ7tSaoDt1HlSlt7u5bmHMVYgY1zE"
        
        self.credentials_path = os.getenv('GOOGLE_CREDENTIALS_PATH', 'credentials.json')
        self._initialize_service()

    def lookup_insurance_customer(self, phone_number: str) -> Optional[Dict[str, str]]:
        """
        Lookup customer details from the Insurance Contact Names sheet using phone number.
        
        Args:
            phone_number (str): The phone number to search for
            
        Returns:
            Optional[Dict[str, str]]: Dictionary with 'name' and 'reg_no' if found, else None
        """
        try:
            if not self.service or not self.insurance_contact_sheet_id:
                logger.warning("⚠️ Cannot lookup insurance customer: Service or Sheet ID missing")
                return None
            
            # Read the entire sheet (assumption: reasonable size)
            # Adjust range if needed, e.g. "insurance_contact_names!A:C"
            range_name = "insurance_contact_names!A:C"
            
            result = self.service.spreadsheets().values().get(
                spreadsheetId=self.insurance_contact_sheet_id,
                range=range_name
            ).execute()
            
            rows = result.get('values', [])
            
            if not rows:
                logger.warning("⚠️ Insurance contact sheet is empty or not found")
                return None
            
            # Headers are expected to be: Customer Name, Contact Number, Reg. No.
            # We'll normalize phone number search
            phone_to_find = str(phone_number).strip()[-10:] # Match last 10 digits
            
            for row in rows[1:]: # Skip header
                if len(row) >= 2:
                    current_phone = str(row[1]).strip()
                    # simplistic check: matches last 10 digits
                    if current_phone.endswith(phone_to_find):
                        customer_name = row[0] if len(row) > 0 else ""
                        reg_no = row[2] if len(row) > 2 else ""
                        
                        logger.info(f"✅ Found insurance customer: {customer_name} ({reg_no}) for {phone_number}")
                        return {
                            "name": customer_name,
                            "reg_no": reg_no
                        }
            
            logger.info(f"ℹ️ No insurance customer found for {phone_number}")
            return None
            
        except Exception as e:
            logger.error(f"❌ Error looking up insurance customer: {e}")
            return None
    
    def lookup_service_customer(self, phone_number: str) -> Optional[Dict[str, str]]:
        """
        Lookup customer details from the Service Contact Names sheet using phone number.
        Flexible implementation that handles different column orders.
        
        Args:
            phone_number (str): The phone number to search for
            
        Returns:
            Optional[Dict[str, str]]: Dictionary with 'name', 'vehicle_number' and 'service_due_date' if found, else None
        """
        try:
            if not self.service or not self.insurance_contact_sheet_id:
                logger.warning("⚠️ Cannot lookup service customer: Service or Sheet ID missing")
                return None
            
            # Read the entire sheet
            # Sheet format can be either:
            # - Customer Name | Vehicle Number | Service Due Date | Contact Number
            # - Customer Name | Contact Number | Vehicle Number | Service Due Date
            range_name = "service_contact_names!A:D"
            
            result = self.service.spreadsheets().values().get(
                spreadsheetId=self.insurance_contact_sheet_id,
                range=range_name
            ).execute()
            
            rows = result.get('values', [])
            
            if not rows:
                logger.warning("⚠️ Service contact sheet is empty or not found")
                return None
            
            # Normalize phone number for matching (last 10 digits)
            import re
            phone_to_find = re.sub(r'\D', '', str(phone_number))[-10:]
            logger.info(f"🔍 Looking up service customer with phone: {phone_to_find}")
            
            for row in rows[1:]:  # Skip header
                if len(row) >= 2:
                    # Search for phone number in the entire row
                    phone_match_index = -1
                    for idx, cell in enumerate(row):
                        cell_normalized = re.sub(r'\D', '', str(cell))
                        if phone_to_find in cell_normalized:
                            phone_match_index = idx
                            break
                    
                    # Skip if no phone match found
                    if phone_match_index == -1:
                        continue
                    
                    # Extract data based on phone position
                    customer_name = row[0] if len(row) > 0 else ""
                    
                    # If phone is at index 1: Name | Phone | Vehicle | Date
                    if phone_match_index == 1:
                        vehicle_number = row[2] if len(row) > 2 else ""
                        service_due_date = row[3] if len(row) > 3 else ""
                    # If phone is at index 3: Name | Vehicle | Date | Phone
                    elif phone_match_index == 3:
                        vehicle_number = row[1] if len(row) > 1 else ""
                        service_due_date = row[2] if len(row) > 2 else ""
                    # If phone is at index 2: Name | Vehicle | Phone | Date
                    elif phone_match_index == 2:
                        vehicle_number = row[1] if len(row) > 1 else ""
                        service_due_date = row[3] if len(row) > 3 else ""
                    # Default fallback - assume phone is last
                    else:
                        vehicle_number = row[1] if len(row) > 1 else ""
                        service_due_date = row[2] if len(row) > 2 else ""
                    
                    logger.info(f"✅ Found service customer: {customer_name} ({vehicle_number}) Due: {service_due_date} for {phone_number}")
                    return {
                        "name": customer_name,
                        "vehicle_number": vehicle_number,
                        "service_due_date": service_due_date
                    }
            
            logger.info(f"ℹ️ No service customer found for {phone_number}")
            return None
            
        except Exception as e:
            logger.error(f"❌ Error looking up service customer: {e}")
            return None
    
    def _initialize_service(self):
        """Initialize Google Sheets API service"""
        try:
            # Define the scope
            SCOPES = ['https://www.googleapis.com/auth/spreadsheets']
            
            # Load credentials
            if os.path.exists(self.credentials_path):
                credentials = Credentials.from_service_account_file(
                    self.credentials_path, scopes=SCOPES
                )
            else:
                # Try to load from environment variable (JSON string)
                creds_json = os.getenv('GOOGLE_CREDENTIALS_JSON')
                if creds_json:
                    credentials_info = json.loads(creds_json)
                    credentials = Credentials.from_service_account_info(
                        credentials_info, scopes=SCOPES
                    )
                else:
                    logger.error("❌ Google credentials not found")
                    return
            
            # Configure HTTP with timeout
            http = httplib2.Http(timeout=60)
            authorized_http = google_auth_httplib2.AuthorizedHttp(credentials, http=http)

            # Build the service
            self.service = build('sheets', 'v4', http=authorized_http)
            logger.info("✅ Google Sheets service initialized successfully (timeout=60s)")
            
        except Exception as e:
            logger.error(f"❌ Failed to initialize Google Sheets service: {e}")
            self.service = None
    
    def create_sheet_if_not_exists(self, sheet_name: str, spreadsheet_id: str = None) -> bool:
        """
        Create a new sheet if it doesn't exist
        
        Args:
            sheet_name (str): Name of the sheet to create
            
        Returns:
            bool: True if sheet exists or was created successfully
        """
        try:
            if not self.service:
                logger.error("❌ Google Sheets service not initialized")
                return False
            
            # Use provided spreadsheet_id or fallback to default
            sheet_id = spreadsheet_id or self.spreadsheet_id
            if not sheet_id:
                logger.error("❌ Spreadsheet ID missing")
                return False
            
            # Get existing sheets
            spreadsheet = self.service.spreadsheets().get(
                spreadsheetId=sheet_id
            ).execute()
            
            existing_sheets = [sheet['properties']['title'] for sheet in spreadsheet['sheets']]
            
            if sheet_name in existing_sheets:
                logger.info(f"✅ Sheet '{sheet_name}' already exists")
                return True
            
            # Create new sheet
            request_body = {
                'requests': [{
                    'addSheet': {
                        'properties': {
                            'title': sheet_name
                        }
                    }
                }]
            }
            
            self.service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body=request_body
            ).execute()
            
            logger.info(f"✅ Created new sheet: '{sheet_name}'")
            return True
            
        except HttpError as e:
            # Check if error is because sheet already exists
            if "already exists" in str(e):
                logger.info(f"✅ Sheet '{sheet_name}' already exists (caught in exception)")
                return True
            else:
                logger.error(f"❌ Error creating sheet '{sheet_name}': {e}")
                return False
        except Exception as e:
            logger.error(f"❌ Unexpected error creating sheet '{sheet_name}': {e}")
            return False
    
    def setup_sheet_headers(self, sheet_name: str, headers: List[str], spreadsheet_id: str = None) -> bool:
        """
        Setup headers for a sheet if they don't exist
        
        Args:
            sheet_name (str): Name of the sheet
            headers (List[str]): List of header names
            
        Returns:
            bool: True if headers were set up successfully
        """
        try:
            if not self.service:
                return False
            
            # Use provided spreadsheet_id or fallback to default
            sheet_id = spreadsheet_id or self.spreadsheet_id
            if not sheet_id:
                return False
            
            # Check if headers already exist
            range_name = f"{sheet_name}!A1:Z1"
            result = self.service.spreadsheets().values().get(
                spreadsheetId=sheet_id,
                range=range_name
            ).execute()
            
            existing_headers = result.get('values', [[]])
            
            if existing_headers and existing_headers[0]:
                logger.info(f"✅ Headers already exist in sheet '{sheet_name}'")
                return True
            
            # Add headers
            values = [headers]
            body = {
                'values': values
            }
            
            self.service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"{sheet_name}!A1",
                valueInputOption='RAW',
                body=body
            ).execute()
            
            logger.info(f"✅ Headers added to sheet '{sheet_name}': {headers}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Error setting up headers for sheet '{sheet_name}': {e}")
            return False
    
    def append_form_data(self, sheet_name: str, form_data: Dict[str, Any], form_type: str, spreadsheet_id: str = None) -> bool:
        """
        Append form data to the specified sheet
        
        Args:
            sheet_name (str): Name of the sheet to append to
            form_data (Dict[str, Any]): Form data from Meta
            form_type (str): Type of form (e.g., 'contact_form', 'test_drive_form')
            
        Returns:
            bool: True if data was appended successfully
        """
        try:
            if not self.service:
                logger.error("❌ Google Sheets service not initialized")
                return False
            
            # Use provided spreadsheet_id or fallback to default
            sheet_id = spreadsheet_id or self.spreadsheet_id
            if not sheet_id:
                logger.error("❌ Spreadsheet ID missing")
                return False
            
            # Create sheet if it doesn't exist
            if not self.create_sheet_if_not_exists(sheet_name, sheet_id):
                return False
            
            # Define headers based on form type
            headers = self._get_headers_for_form_type(form_type)
            
            # Setup headers if needed
            if not self.setup_sheet_headers(sheet_name, headers, sheet_id):
                return False
            
            # Prepare row data
            row_data = self._prepare_row_data(form_data, form_type, headers)
            
            # Append data
            values = [row_data]
            body = {
                'values': values
            }
            
            range_name = f"{sheet_name}!A:Z"
            
            result = self.service.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=range_name,
                valueInputOption='RAW',
                insertDataOption='INSERT_ROWS',
                body=body
            ).execute()
            
            logger.info(f"✅ Form data appended to sheet '{sheet_name}': {result.get('updates', {}).get('updatedRows', 0)} rows added")
            return True
            
        except Exception as e:
            logger.error(f"❌ Error appending form data to sheet '{sheet_name}': {e}")
            return False
    
    def _get_headers_for_form_type(self, form_type: str) -> List[str]:
        """
        Get appropriate headers based on form type

        Args:
            form_type (str): Type of form

        Returns:
            List[str]: List of header names
        """
        base_headers = [
            'Timestamp',
            'Form Type',
            'Name',
            'Email',
            'Mobile Number',
            'Message'
        ]

        # Test Drive Booking
        if form_type in ['test_drive_booking', 'test_drive_form', 'test_drive']:
            return [
                'Timestamp',
                'Test-Drive Date',
                'Name',
                'Email',
                'Mobile Number',
                'Car Model',
                
            ]

        # General Details Form (used for multiple purposes)
        elif form_type == 'driving_school':
            return base_headers + [
                'Name',
                'Mobile Number',
                'Driving Licence',
                'User ID',
            ]


        # Book a Service
        elif form_type in ['book_service', 'service_booking', 'service_form']:
            return [
                'Timestamp',
                'Phone Number',
                'Name',
                'Vehicle Number',
                'Service Center',
                'Service Date',
                'Service Time',
                'Job Category',
                'Car Pick Up',
                'General Service',
                'Additional Comments'
            ]

        # Request Call Back
        elif form_type in ['request_call_back', 'callback_form']:
            return base_headers + [
                'Inquiry Type',
                'Preferred Contact Time',
                'Source',
                'User ID'
    ]

        # Feedback Form
        elif form_type in ['service_feedback_form']:
            return [
                'Timestamp',
                'Form Type',
                'Vehicle Number',
                'Rating',
                'Feedback message',
                'User ID'
            ]
        elif form_type in ['sales_feedback_form']:
            return [
                'Timestamp',
                'Form Type',
                'Rating',
                'Feedback message',
                'User ID'
            ]

        # EMI Options
        elif form_type in ['EMI_Options', 'emi_options']:
            return base_headers + [
                'Car Model',
                'Loan Amount',
                'EMI Preference',
                'Employment Type',
                'Monthly Income',
                'Loan Term',
                'Source',
                'Additional Info',
                'User ID'
            ]
            
            
        # Speak to Executive
        elif form_type in ['speak_executive']:
            return base_headers + [
                'Enquiry Type',
                'Preferred Contact Method',
                'Best Time to Contact',
                'Car Model',
                'Source',
                'Additional Info',
                'User ID'
            ]
            
        # Insurance Form
        elif form_type in ['insurance_form', 'Insurance', 'insurance']:
            return [
                'Timestamp',
                'Name',
                'Mobile Number',
                'Insurance Type'
            ]
        
        # Sell/Exchange Car Form
        elif form_type in ['sell_car', 'exchange_old_car']:
            return [
                'Timestamp',
                'Name',
                'Mobile Number',
                'Vehicle Registration',
                'Model',
                'VIN',
                'Registration Date'
            ]
        
        # Buy Used Car Form
        elif form_type in ['buy_old_car', 'used_car_enquiry']:
            return [
                'Timestamp',
                'Name',
                'Mobile Number',
                'Model Looking For',
                'Price Range'
            ]
            
        # Complaint Registration
        elif form_type == 'complaint_registration':
            return base_headers + [
                'Complaint Details',
                'Source',
                'User ID'
            ]

        # Insurance Lead (from template button flow)
        elif form_type == 'insurance_lead':
            return [
                'Timestamp',
                'Phone Number',
                'Customer Name',
                'Vehicle Registration',
                'Initial Action',
                'Claim Last Year',
            ]

        # Booking Campaign (New)
        elif form_type == 'booking_campain':
            return [
                'Timestamp',
                'Phone Number',
                'Customer Name',
                'Vehicle Number',
                'Service Due Date',
                'Request Type',
                'Status',
                'Message'
            ]

        else:
            # Generic form headers
            return base_headers + [
                'Additional Info',
                'Source',
                'Campaign',
                'User ID',
                'Status'
            ]
    
    def _prepare_row_data(self, form_data: Dict[str, Any], form_type: str, headers: List[str]) -> List[str]:
        """
        Prepare row data based on headers and form data

        Args:
            form_data (Dict[str, Any]): Form data from Meta
            form_type (str): Type of form
            headers (List[str]): Sheet headers

        Returns:
            List[str]: Row data matching headers
        """
        row_data = []
        
        # 🔍 DEBUG: Log all form_data for service bookings, test drive, AND insurance
        if form_type in ['book_service', 'service_form', 'test_drive_booking', 'test_drive_form', 'test_drive', 'Insurance', 'insurance_form']:
            logger.info(f"🔍 ========== DEBUG START ==========")
            logger.info(f"🔍 form_type: {form_type}")
            logger.info(f"🔍 headers: {headers}")
            logger.info(f"🔍 ALL form_data keys: {list(form_data.keys())}")
            logger.info(f"🔍 user_id value: '{form_data.get('user_id', 'NOT FOUND')}'")
            logger.info(f"🔍 vehicle_registration value: '{form_data.get('vehicle_registration', 'NOT FOUND')}'")
            logger.info(f"🔍 ========== DEBUG END ==========")

        for header in headers:
            if header == 'Timestamp':
                ist_timezone = timezone(timedelta(hours=5, minutes=30))
                row_data.append(datetime.now(ist_timezone).strftime('%Y-%m-%d %H:%M:%S'))
            
            elif header == 'Phone Number':
                # Extract phone number from user_id (format: 916301736775_2026-01-31_AST-1H453M)
                user_id_str = form_data.get('user_id', '')
                logger.info(f"🔍 DEBUG Phone extraction - user_id: '{user_id_str}'")
                
                phone = ""
                if user_id_str and '_' in user_id_str:
                    phone = user_id_str.split('_')[0]
                    logger.info(f"✅ Extracted phone from user_id: {phone}")
                else:
                    phone = form_data.get('phone_number', form_data.get('mobile_number', ''))
                    logger.info(f"⚠️ No user_id with underscore, using fallback: {phone}")
                
                # Special handling for booking_campain to ensure 10 digits
                if form_type == 'booking_campain':
                     # Remove non-digit chars
                     import re
                     digits = re.sub(r'\D', '', str(phone))
                     # Take last 10 digits
                     if len(digits) >= 10:
                         phone = digits[-10:]
                     logger.info(f"📞 Formatted 10-digit phone for booking_campain: {phone}")
                
                row_data.append(str(phone))
            
            elif header == 'Customer Name':
                # For booking_campain, try to lookup from service_contact_names sheet
                customer_name = form_data.get('customer_name', '')
                if form_type == 'booking_campain' and not customer_name:
                    # Extract phone for lookup
                    user_id_str = form_data.get('user_id', '')
                    phone_for_lookup = ""
                    if user_id_str and '_' in user_id_str:
                        phone_for_lookup = user_id_str.split('_')[0]
                    else:
                        phone_for_lookup = form_data.get('phone_number', form_data.get('mobile_number', ''))
                    
                    # Lookup service customer details
                    if phone_for_lookup:
                        service_customer = self.lookup_service_customer(phone_for_lookup)
                        if service_customer:
                            customer_name = service_customer.get('name', '')
                            # Cache the lookup results in form_data for other fields
                            form_data['_service_lookup'] = service_customer
                            logger.info(f"✅ Fetched service customer name: {customer_name}")
                
                row_data.append(customer_name)
            
            elif header == 'Vehicle Number':
                # For booking_campain, try to lookup from service_contact_names sheet
                vehicle_number = form_data.get('vehicle_registration', '')
                if form_type == 'booking_campain' and not vehicle_number:
                    # Check if we already have cached lookup data
                    if '_service_lookup' in form_data:
                        vehicle_number = form_data['_service_lookup'].get('vehicle_number', '')
                    else:
                        # Extract phone for lookup
                        user_id_str = form_data.get('user_id', '')
                        phone_for_lookup = ""
                        if user_id_str and '_' in user_id_str:
                            phone_for_lookup = user_id_str.split('_')[0]
                        else:
                            phone_for_lookup = form_data.get('phone_number', form_data.get('mobile_number', ''))
                        
                        # Lookup service customer details
                        if phone_for_lookup:
                            service_customer = self.lookup_service_customer(phone_for_lookup)
                            if service_customer:
                                vehicle_number = service_customer.get('vehicle_number', '')
                                form_data['_service_lookup'] = service_customer
                                logger.info(f"✅ Fetched vehicle number: {vehicle_number}")
                
                row_data.append(vehicle_number)
            
            elif header == 'Service Due Date':
                # For booking_campain, try to lookup from service_contact_names sheet
                service_due_date = form_data.get('service_due_date', '')
                if form_type == 'booking_campain' and not service_due_date:
                    # Check if we already have cached lookup data
                    if '_service_lookup' in form_data:
                        service_due_date = form_data['_service_lookup'].get('service_due_date', '')
                    else:
                        # Extract phone for lookup
                        user_id_str = form_data.get('user_id', '')
                        phone_for_lookup = ""
                        if user_id_str and '_' in user_id_str:
                            phone_for_lookup = user_id_str.split('_')[0]
                        else:
                            phone_for_lookup = form_data.get('phone_number', form_data.get('mobile_number', ''))
                        
                        # Lookup service customer details
                        if phone_for_lookup:
                            service_customer = self.lookup_service_customer(phone_for_lookup)
                            if service_customer:
                                service_due_date = service_customer.get('service_due_date', '')
                                form_data['_service_lookup'] = service_customer
                                logger.info(f"✅ Fetched service due date: {service_due_date}")
                
                row_data.append(service_due_date)
            
            elif header == 'Vehicle Registration':
                # For sell_car forms
                row_data.append(form_data.get('vehicle_registration', ''))
            
            elif header == 'Model':
                # For sell_car forms
                row_data.append(form_data.get('model', form_data.get('vehicle_model', '')))
            
            elif header == 'VIN':
                # Vehicle Identification Number for sell_car forms
                row_data.append(form_data.get('vin', ''))
            
            elif header == 'Registration Date':
                # For sell_car forms
                row_data.append(form_data.get('registration_date', ''))

            # Buy Old Car specific fields
            elif header == 'Model Looking For':
                row_data.append(form_data.get('model_looking_for', form_data.get('model', '')))
            
            elif header == 'Price Range':
                row_data.append(form_data.get('price_range', form_data.get('budget', '')))

            elif header == 'Form Type':
                row_data.append(form_type)

            elif header == 'Name':
                # Support both 'name' and 'customer_name' (insurance forms use customer_name)
                row_data.append(
                    form_data.get('name') or 
                    form_data.get('customer_name') or 
                    form_data.get('full_name') or 
                    form_data.get('Full Name') or
                    form_data.get('first_name') or
                    ''
                )

            elif header == 'Email':
                email = form_data.get('email') or form_data.get('Email') or form_data.get('email_address') or ''
                # Remove mailto: prefix if present
                if isinstance(email, str) and email.startswith('mailto:'):
                    email = email.replace('mailto:', '')
                row_data.append(str(email))

            elif header == 'Mobile Number':
                # For feedback forms, store user_id in Mobile Number field
                if form_type == 'service_feedback_form':
                    row_data.append(form_data.get('user_id', ''))
                else:
                    row_data.append(
                        form_data.get('Mobile Number') or 
                        form_data.get('mobile_number') or 
                        form_data.get('phone_number') or 
                        form_data.get('phone') or 
                        form_data.get('contact_number') or
                        ''
                    )

            elif header == 'Mobile Number':
                # For feedback forms, store user_id in Mobile Number field
                if form_type == 'sales_feedback_form':
                    row_data.append(form_data.get('user_id', ''))
                else:
                    row_data.append(form_data.get('Mobile Number', form_data.get('mobile_number', '')))

            elif header.strip().lower() in ['alternate_number', 'alternate number', 'alternative number']:
                row_data.append(
                    form_data.get('alternate_number') or
                    form_data.get('alternative_number') or
                    form_data.get('Alternate Number') or
                    form_data.get('Alternative Number') or
                    form_data.get('alt_number') or
                    form_data.get('alt_phone') or
                    form_data.get('phone_alt') or
                    ''
                )

            elif header.lower() == 'message':
                # For feedback forms, leave message empty as per requirements
                if form_type == 'service_feedback_form':
                    row_data.append('')
                else:
                    row_data.append(form_data.get('message', form_data.get('comments', '')))
            elif header.lower() == 'message':
                # For feedback forms, leave message empty as per requirements
                if form_type == 'sales_feedback_form':
                    row_data.append('')
                else:
                    row_data.append(form_data.get('message', form_data.get('comments', '')))

            # Test Drive specific fields
            elif header == 'Car Model':
                row_data.append(
                    form_data.get('car_model') or 
                    form_data.get('vehicle_model') or 
                    form_data.get('car_name') or 
                    form_data.get('model') or 
                    form_data.get('select_car_model') or
                    form_data.get('Select Car Model') or
                    ''
                )
            elif header == 'Preferred Date':
                row_data.append(form_data.get('preferred_date', ''))
            elif header == 'Preferred Time':
                row_data.append(form_data.get('preferred_time', ''))

            # Service specific fields
            elif header == 'Service Type':
                row_data.append(form_data.get('service_type', form_data.get('service_category', '')))
            elif header == 'Vehicle Number':
                row_data.append(form_data.get('registration_number', form_data.get('reg_number', form_data.get('vehicle_number', ''))))
            elif header == 'Service Date':
                row_data.append(form_data.get('service_date', form_data.get('date_of_service', form_data.get('preferred_date', ''))))
            elif header == 'Test-Drive Date':
                row_data.append(
                    form_data.get('service_date') or 
                    form_data.get('date_of_service') or 
                    form_data.get('preferred_date') or 
                    form_data.get('date') or 
                    form_data.get('Date') or 
                    form_data.get('test_drive_date') or 
                    form_data.get('date_of_test_drive') or
                    form_data.get('Date of Test Drive') or
                    ''
                )
            elif header == 'Service Time':
                row_data.append(form_data.get('service_time', form_data.get('time_of_service', form_data.get('preferred_time', ''))))
            elif header == 'Additional Complements':
                row_data.append(form_data.get('additional_complements', form_data.get('complements', form_data.get('additional_services', form_data.get('additional_complement', '')))))
            elif header == 'User ID':
                row_data.append(form_data.get('user_id', ''))
            elif header == 'Service Location':
                row_data.append(form_data.get('service_location', form_data.get('location', '')))
            elif header == 'Issue Description':
                row_data.append(form_data.get('issue_description', form_data.get('problem_description', '')))

            # Callback specific fields
            elif header == 'Inquiry Type':
                # Default to "Callback Request" if inquiry_type missing but Call_Back is present
                inquiry_type = form_data.get('inquiry_type', '')
                if not inquiry_type and ('Call_Back' in form_data or 'call_back' in form_data):
                    inquiry_type = 'Callback Request'
                row_data.append(inquiry_type)

            elif header == 'Preferred Contact Time':
                row_data.append(
                    form_data.get('preferred_contact_time') or
                    form_data.get('Preferred Contact Time') or
                    form_data.get('Call_Back') or
                    form_data.get('call_back') or
                    ''
                )

            # Inside _prepare_row_data
            elif header == 'Vehicle Number':
                row_data.append(form_data.get('Vehicle_Number', form_data.get('vehicle_number', '')))

            elif header == 'Rating':
                row_data.append(form_data.get('Choose_one', form_data.get('rating', '')))

            elif header == 'Feedback message':
                row_data.append(form_data.get('info', form_data.get('Additional_Info', '')))


            # Driving School specific fields
            elif header == 'Course Type':
                row_data.append(form_data.get('course_type', ''))
            elif header == 'Preferred Schedule':
                row_data.append(form_data.get('preferred_schedule', ''))
            # Insurance specific fields
            # elif header == 'Vehicle Registration Number':
            #     row_data.append(
            #         form_data.get('vehicle_number', form_data.get('Vehicle_Number', ''))
            #     )
            elif header == 'Customer Name':
                row_data.append(
                    form_data.get('customer_name', form_data.get('name', form_data.get('Name', '')))
                )
            elif header == 'Mobile Number':
                row_data.append(
                    form_data.get('mobile_number', form_data.get('Mobile_Number', ''))
                )
            elif header == 'Insurance Type':
                row_data.append(
                    form_data.get('insurance_type', form_data.get('Insurance_Type', ''))
                )

            # Insurance Lead specific fields (from template button flow)
            elif header == 'Phone Number':
                # Extract phone number from user_id (format: 916301736775_2026-01-31_AST-1H453M)
                user_id_str = form_data.get('user_id', '')
                logger.info(f"🔍 DEBUG Phone extraction - user_id: '{user_id_str}'")
                if user_id_str and '_' in user_id_str:
                    phone = user_id_str.split('_')[0]
                    logger.info(f"✅ Extracted phone: {phone}")
                    row_data.append(phone)
                else:
                    fallback = form_data.get('phone_number', form_data.get('mobile_number', ''))
                    logger.info(f"⚠️ No user_id with underscore, using fallback: {fallback}")
                    row_data.append(fallback)
            elif header == 'Initial Action':
                action = form_data.get('initial_action', '')
                # Clean up action text
                if 'Renew Now' in action:
                    row_data.append('1. Renew')
                elif 'Speak to Executive' in action:
                    row_data.append('2. Speak to Executive')
                else:
                    # Remove -USER_CLICK suffix if present
                    if '-USER_CLICK' in action:
                        action = action.split('-USER_CLICK')[0]
                    row_data.append(action)
            elif header == 'Claim Last Year':
                row_data.append(
                    form_data.get('claim_last_year', '')
                )
            

            
            elif header == 'Vehicle Registration':
                row_data.append(
                    form_data.get('vehicle_registration', form_data.get('reg_no', ''))
                )
            # elif header == 'Insurance Preference':
            #     row_data.append(
            #         form_data.get('insurance_preference', '')
            #     )
            # elif header == 'Addon Preference':
            #     row_data.append(
            #         form_data.get('addon_preference', '')
            #     )
            # elif header == 'Status':
            #     row_data.append(
            #         form_data.get('status', 'Pending')
            #     )


            # EMI Options specific fields
            elif header == 'Loan Amount':
                row_data.append(form_data.get('loan_amount', form_data.get('emi_amount', '')))
            elif header == 'EMI Preference':
                row_data.append(form_data.get('emi_preference', form_data.get('preferred_emi', '')))
            elif header == 'Employment Type':
                row_data.append(form_data.get('employment_type', form_data.get('occupation', '')))
            elif header == 'Monthly Income':
                row_data.append(form_data.get('monthly_income', form_data.get('income', '')))
            elif header == 'Loan Term':
                row_data.append(form_data.get('loan_term', form_data.get('tenure', '')))

            # Exchange Old Car specific fields
            elif header == 'Current Car':
                row_data.append(form_data.get('current_car', form_data.get('exchange_vehicle', '')))
            elif header == 'Vehicle Year':
                row_data.append(form_data.get('vehicle_year', form_data.get('manufacturing_year', '')))
            elif header == 'Vehicle Details':
                row_data.append(form_data.get('vehicle_details', form_data.get('car_details', '')))
            elif header == 'Vehicle Condition':
                row_data.append(form_data.get('vehicle_condition', form_data.get('condition', '')))

            # Car Loan specific fields
            elif header == 'Loan Requirements':
                row_data.append(form_data.get('loan_requirements', form_data.get('requirements', '')))
            elif header == 'Preferred Bank':
                row_data.append(form_data.get('preferred_bank', form_data.get('bank_preference', '')))
            elif header == 'Down Payment':
                row_data.append(form_data.get('down_payment', form_data.get('initial_payment', '')))

            # Driving School specific fields
            elif header == 'Training Preference':
                row_data.append(form_data.get('training_preference', form_data.get('training_type', '')))
            elif header == 'License Type':
                row_data.append(form_data.get('license_type', form_data.get('license_category', '')))
            elif header == 'Training Location':
                row_data.append(form_data.get('training_location', form_data.get('preferred_location', '')))

            # Speak to Executive specific fields
            elif header == 'Preferred Contact Method':
                row_data.append(form_data.get('preferred_contact_method', form_data.get('contact_preference', '')))
            elif header == 'Enquiry Type':
                row_data.append(form_data.get('enquiry_type', form_data.get('query_type', '')))
            elif header == 'Best Time to Contact':
                row_data.append(form_data.get('best_time_to_contact', form_data.get('contact_time', '')))

            # Insurance specific fields
            # elif header == 'Vehicle Registration Number':
            #     # Insurance forms use 'vehicle_registration' field
            #     vehicle_reg = form_data.get('vehicle_registration', '')
            #     logger.info(f"🔍 DEBUG Insurance Vehicle Reg - value: '{vehicle_reg}', all keys: {list(form_data.keys())}")
            #     row_data.append(vehicle_reg)
            
            elif header == 'Insurance Type':
                row_data.append(form_data.get('insurance_type', form_data.get('coverage_type', '')))
            elif header == 'Current Provider':
                row_data.append(form_data.get('current_provider', form_data.get('insurance_provider', '')))
            elif header == 'Policy Details':
                row_data.append(form_data.get('policy_details', form_data.get('coverage_details', '')))

            # Booking Campaign specific fields
            elif header == 'Request Type':
                row_data.append(form_data.get('request_type', ''))
            elif header == 'Status':
                row_data.append(form_data.get('status', 'Pending'))

            elif header == 'Showroom List':
                row_data.append(form_data.get('showroom_list', ''))

            elif header == 'Full Address':
                row_data.append(form_data.get('full_address', ''))

            # Common fields
            elif header == 'Location':
                row_data.append(form_data.get('location', form_data.get('dealership', '')))
            elif header == 'Source':
                row_data.append(form_data.get('source', 'Meta Form'))
            elif header == 'Additional Info':
                row_data.append(form_data.get('additional_info', ''))
            elif header == 'Campaign':
                row_data.append(form_data.get('campaign', ''))
            elif header == 'Info':
                row_data.append(form_data.get('info', ''))
            # elif header == 'User ID':
            #     row_data.append(form_data.get('user_id', ''))
            elif header == 'Phone Number':
                # Extract phone number from user_id (format: 916301736775_2026-01-31_AST-1H453M)
                user_id_str = form_data.get('user_id', '')
                logger.info(f"🔍 DEBUG Phone extraction - user_id in form_data: '{user_id_str}'")
                if user_id_str and '_' in user_id_str:
                    phone = user_id_str.split('_')[0]
                    logger.info(f"✅ Extracted phone: {phone}")
                    row_data.append(phone)
                else:
                    fallback = form_data.get('phone_number', form_data.get('mobile_number', ''))
                    logger.info(f"⚠️ No user_id with underscore, using fallback: {fallback}")
                    row_data.append(fallback)

            elif header == 'Vehicle Number':
                vehicle_reg = form_data.get('vehicle_registration')
                logger.info(f"🔍 DEBUG Vehicle extraction - vehicle_registration in form_data: '{vehicle_reg}'")
                row_data.append(
                    form_data.get('vehicle_registration') or
                    form_data.get('Vehicle_number') or
                    form_data.get('vehicle_number') or
                    ''
                )

            elif header == 'Service Center':
                row_data.append(
                    form_data.get('service_centre') or
                    form_data.get('Service_Center') or
                    form_data.get('service_center') or
                    ''
                )

            elif header == 'Service Date':
                row_data.append(
                    form_data.get('service_date') or
                    form_data.get('Select_Date') or
                    ''
                )

            elif header == 'Service Time':
                row_data.append(
                    form_data.get('service_time') or
                    form_data.get('Service_Time') or
                    ''
                )

            elif header == 'Job Category':
                row_data.append(
                    form_data.get('job_category') or
                    form_data.get('Job_Category') or
                    ''
                )

            elif header == 'Car Pick Up':
                row_data.append(
                    form_data.get('Car_Pick_Up') or
                    form_data.get('car_pick_up') or
                    'No'
                )

            elif header == 'General Service':
                row_data.append(
                    form_data.get('general_service') or
                    form_data.get('General_Service') or
                    ''
                )

            elif header == 'Additional Comments':
                row_data.append(
                    form_data.get('additional_comments') or
                    form_data.get('Additional_Comments') or
                    form_data.get('comments') or
                    ''
                )
            elif header == 'Driving Licence':
                row_data.append(
                    form_data.get('License', form_data.get('license', form_data.get('driving_license', '')))
                )




            else:
                # Try to find matching field in form_data
                row_data.append(form_data.get(header.lower().replace(' ', '_'), ''))

        return row_data


# Global instance
sheets_manager = GoogleSheetsManager()

def get_spreadsheet_id_for_form_type(form_type: str) -> str:
    """
    Determine which spreadsheet ID to use based on form type
    
    Args:
        form_type (str): Type of form
    
    Returns:
        str: Appropriate spreadsheet ID (sales or service)
    """
    # Service-related form types
    service_forms = [
        'book_service',
        'service_booking', # Added this
        'service_form',
        'service_feedback_form',
        'complaint_registration'
    ]
    
    # Sales-related form types (everything else)
    sales_forms = [
        'test_drive_booking',
        'test_drive_form',
        'test_drive',
        'sales_feedback_form',
        'request_call_back',
        'callback_form',
        'speak_executive',
        'EMI_Options',
        'emi_options',
        'apply_car_loan',
        'car_loan',
        'finance',
        'exchange_old_car',
        'old_car',
        'exchange',
        'driving_school',
        'driving_school_form',
        'insurance_form',
        'Insurance',
        'insurance',
        'insurance_lead',
        'sell_car',
        'buy_old_car',
        'booking_campain'
    ]
    
    # Determine which spreadsheet to use
    if form_type in service_forms:
        # Use service sheet if available, otherwise fallback
        spreadsheet_id = sheets_manager.spreadsheet_id_service or sheets_manager.spreadsheet_id
        logger.info(f"📋 Routing {form_type} to SERVICE sheet")
    elif form_type in sales_forms:
        # Use sales sheet if available, otherwise fallback
        spreadsheet_id = sheets_manager.spreadsheet_id_sales or sheets_manager.spreadsheet_id
        logger.info(f"📋 Routing {form_type} to SALES sheet")
    else:
        # Default to sales sheet for unknown forms
        spreadsheet_id = sheets_manager.spreadsheet_id_sales or sheets_manager.spreadsheet_id
        logger.info(f"⚠️ Unknown form type {form_type}, defaulting to SALES sheet")
    
    return spreadsheet_id

def get_sheet_name_for_form_type(form_type: str) -> str:
    """
    Get the appropriate sheet name based on form type

    Args:
        form_type (str): Type of form

    Returns:
        str: Sheet name to use
    """
    sheet_mapping = {
        # Test Drive Related
        'test_drive_booking': 'Test_Drive_Bookings',
        'test_drive_form': 'Test_Drive_Bookings',
        'test_drive': 'Test_Drive_Bookings',
        
        # Service Related
        'book_service': 'Service_Bookings',
        'service_booking': 'Service_Bookings', # Added this
        'service_form': 'Service_Bookings',
        
        # Communication Related
        'request_call_back': 'Callback_Requests',
        'callback_form': 'Callback_Requests',
        'speak_executive': 'Speak_Executive',
        
        # Feedback Related
        'service_feedback_form': 'Feedback_Submissions',
        'sales_feedback_form': 'Feedback_Submissions',
        
        # Finance Related
        'EMI_Options': 'EMI_Enquiries',
        'emi_options': 'EMI_Enquiries',
        'apply_car_loan': 'Car_Loan_Applications',
        'car_loan': 'Car_Loan_Applications',
        'finance': 'Car_Loan_Applications',
        
        # Car Exchange Related
        # Car Exchange Related
        'exchange_old_car': 'Used_Car_Sales',
        'old_car': 'Used_Car_Sales',
        'exchange': 'Used_Car_Sales',
        'sell_car': 'Used_Car_Sales',
        
        # Buy Used Car
        'buy_old_car': 'Used_Car_Purchase_Enquiries',
        'used_car_enquiry': 'Used_Car_Purchase_Enquiries',
        
        # Training Related
        'driving_school': 'Driving_School_Enquiries',
        'driving_school_form': 'Driving_School_Enquiries',
        
        # Insurance Related
        'insurance_form': 'Insurance_Enquiries',
        'Insurance': 'Insurance_Enquiries',
        'insurance': 'Insurance_Enquiries',
        'insurance_lead': 'Insurance_Leads',
        
        # Complaint Related
        'complaint_registration': 'Complaint',

        # Booking Campaign
        'booking_campain': 'booking_campain',

        # Other
        'Other_Submissions': 'Other_Submissions'
    }

    return sheet_mapping.get(form_type, 'Other_Submissions')

def store_meta_form_data(form_data: Dict[str, Any], form_type: str, sheet_name: str = None, user_id: str = None) -> bool:
    """
    Store Meta form data in Google Sheets with automatic sheet selection

    Args:
        form_data (Dict[str, Any]): Form data from Meta webhook
        form_type (str): Type of form (e.g., 'service_form', 'Insurance')
        sheet_name (str): Optional specific sheet name (if None, auto-determined)
        user_id (str): Optional user ID for tracking

    Returns:
        bool: True if data was stored successfully
    """
    try:
        # For WhatsApp flow follow-up submissions, ensure form type is preserved
        if form_data.get('flow_token') == 'unused' and form_type == 'Other_Submissions':
            # Check if this is an EMI Options follow-up
            if form_data.get('form_type') == 'EMI_Options' or 'EMI_Options' in str(form_data.get('form_name', '')):
                form_type = 'EMI_Options'
                logger.info("✅ Preserved EMI Options form type for follow-up submission")
                
        # Auto-determine sheet name if not provided
        if sheet_name is None:
            sheet_name = get_sheet_name_for_form_type(form_type)
        
        # Add user_id to form_data if provided
        if user_id:
            form_data['user_id'] = user_id
        
        # Add form type to the form data for future reference
        form_data['form_type'] = form_type
        
        # Determine which spreadsheet to use based on form type
        spreadsheet_id = get_spreadsheet_id_for_form_type(form_type)

        logger.info(f"📝 Storing Meta form data: {form_type} -> {sheet_name} (Sheet ID: {spreadsheet_id[:10]}...)")
        return sheets_manager.append_form_data(sheet_name, form_data, form_type, spreadsheet_id)
    except Exception as e:
        logger.error(f"❌ Error storing Meta form data: {e}")
        return False
    
def identify_form_type(form_data):
    """
    Identify the type of Meta form based on form data (content-based).
    Hardcoded ID mapping removed in favor of dynamic field detection.

    Args:
        form_data (dict): Form data from Meta webhook

    Returns:
        str: Form type identifier
    """
    # Normalize all keys to lowercase for consistent checking
    normalized_data = {k.lower(): v for k, v in form_data.items()}

    form_name = normalized_data.get('form_name', '').lower()
    form_id = normalized_data.get('form_id', '')
    flow_token = normalized_data.get('flow_token', '')

    logger.info(f"🔍 Form identification - form_name: '{form_name}', form_id: '{form_id}', flow_token: '{flow_token}'")
    logger.info(f"🔍 Form data keys: {list(normalized_data.keys())}")

    # 1️⃣ Explicit Form Name Checks
    if form_name == 'complaint_registration':
        logger.info("✅ Form identified by Name: complaint_registration")
        return 'complaint_registration'

    # 1.5 Explicit form_type check (Priority High)
    if normalized_data.get('form_type'):
        logger.info(f"✅ Explicit form_type provided: {normalized_data.get('form_type')}")
        return normalized_data.get('form_type')

    # 2️⃣ Follow-up WhatsApp forms (flow_token == 'unused')
    if flow_token == 'unused' and normalized_data.get('name') and normalized_data.get('mobile_number'):

        # Test Drive
        if any(key in normalized_data for key in ['car_model', 'vehicle_model', 'preferred_date', 'preferred_time', 'car_name', 'request_type', 'model', 'test_drive_date', 'date_of_test_drive', 'select_car_model', 'select car model', 'date of test drive']):
            logger.info("✅ Detected Test Drive follow-up form")
            return 'test_drive_booking'

        # Driving School
        if any(key in normalized_data for key in ['course_type', 'training_preference', 'license']):
            logger.info("✅ Detected Driving School follow-up form")
            return 'driving_school'

        # Insurance Form
        if 'insurance_type' in normalized_data:
            logger.info("✅ Detected Insurance follow-up form")
            return 'Insurance'

        # Exchange Old Car
        if any(key in normalized_data for key in ['vehicle_details', 'current_car', 'vehicle_year']):
            logger.info("✅ Detected Exchange Old Car follow-up form")
            return 'exchange_old_car'

        # Explicit type provided
        if normalized_data.get('form_type'):
            logger.info(f"✅ Explicit form_type provided: {normalized_data.get('form_type')}")
            return normalized_data.get('form_type')

        # Fallback for unknown follow-ups
        logger.info("⚠️ Follow-up form type not identified, defaulting to Other_Submissions")
        return 'Other_Submissions'

    # 3️⃣ Content-based detection for regular submissions

    # Test Drive
    if any(key in normalized_data for key in ['car_model', 'vehicle_model', 'preferred_date', 'preferred_time', 'car_name', 'request_type', 'model', 'test_drive_date', 'date_of_test_drive', 'select_car_model', 'select car model', 'date of test drive']) \
            or any(term in form_name for term in ['test drive', 'test_drive', 'tdr', 'testdrive', 'book_test_drive']):
        logger.info("✅ Form identified as Test Drive based on content")
        return 'test_drive_booking'

    # Feedback (Service)
    if any(key in normalized_data for key in ['vehicle_no']) or 'service_feedback' in form_name:
        logger.info("✅ Form identified as Service Feedback based on content")
        return 'service_feedback_form'
    
    # Feedback (Sales)
    if any(key in normalized_data for key in ['rating', 'feedback_type', 'choose_one', 'info']) or 'sales_feedback' in form_name or 'feedback' in form_name:
        # Note: 'feedback' in form_name falls back here if not caught above. 
        # Ideally specific names like 'service feedback' should be checked first.
        logger.info("✅ Form identified as Feedback based on content")
        return 'sales_feedback_form'

    # Service Booking
    if any(key in normalized_data for key in ['service_type', 'service_date', 'service_time', 'vehicle_number',
                                              'registration_number', 'additional_complements']) \
            or any(term in form_name for term in ['service', 'servicing', 'maintenance']):
        logger.info("✅ Form identified as Service Booking based on content")
        return 'book_service'

    # Callback Request
    if any(key in normalized_data for key in ['preferred_contact_time', 'inquiry_type', 'call_back']) \
            or any(term in form_name for term in ['callback', 'call back', 'call_back', 'contact me']):
        logger.info("✅ Form identified as Callback Request based on content")
        return 'request_call_back'

    # Speak to Executive
    if any(key in normalized_data for key in ['enquiry_type', 'preferred_contact_method', 'best_time_to_contact']) \
            or any(term in form_name for term in ['executive', 'representative', 'consultant', 'agent']):
        logger.info("✅ Form identified as Speak to Executive based on content")
        return 'speak_executive'

    # EMI Options
    if any(key in normalized_data for key in ['loan_amount', 'emi_amount', 'emi_preference', 'monthly_income', 'loan_term']) \
            or any(term in form_name for term in ['emi', 'finance']):
        logger.info("✅ Form identified as EMI Options based on content")
        return 'emi_options'

    # Exchange/Sell Car
    if any(key in normalized_data for key in ['current_car', 'exchange_vehicle', 'vehicle_year', 'vehicle_condition', 'manufacturing_year', 'car_details', 'vin', 'registration_date']) \
            or any(term in form_name for term in ['exchange', 'sell', 'old car', 'sell_car']):
        logger.info("✅ Form identified as Sell/Exchange Car based on content")
        return 'sell_car'
        
    # Buy Used Car
    if any(key in normalized_data for key in ['model_looking_for', 'price_range', 'budget']) \
            or any(term in form_name for term in ['buy_old_car', 'used_car_enquiry']):
        logger.info("✅ Form identified as Buy Used Car based on content")
        return 'buy_old_car'

    # Apply Car Loan
    if any(key in normalized_data for key in ['loan_requirements', 'preferred_bank', 'down_payment', 'bank_preference']) \
            or any(term in form_name for term in ['loan', 'finance application']):
        logger.info("✅ Form identified as Car Loan Application based on content")
        return 'apply_car_loan'
        
    # Insurance
    if any(key in normalized_data for key in ['insurance_type', 'policy_expiry_date', 'current_provider', 'coverage_details']) \
            or any(term in form_name for term in ['insurance', 'policy']):
        logger.info("✅ Form identified as Insurance based on content")
        return 'Insurance'

    # Driving School
    if any(key in normalized_data for key in ['course_type', 'training_preference', 'license_type', 'training_location']) \
            or any(term in form_name for term in ['driving school', 'driving_school', 'learn driving']):
        logger.info("✅ Form identified as Driving School based on content")
        return 'driving_school'

    # 4️⃣ Default fallback
    logger.info("⚠️ Form type defaulted to Other_Submissions (no specific indicators found)")
    return 'Other_Submissions'




def normalize_field_name(field_name: str) -> str:
    """
    Normalize field names from Meta forms to consistent format
    
    Args:
        field_name (str): The raw field name from Meta
        
    Returns:
        str: Normalized field name
    """
    field_name = field_name.lower().strip()
    
    # Common field name mappings
    field_mappings = {
        'fullname': 'name',
        'full_name': 'name',
        'fname': 'name',
        'first_name': 'name',
        'lname': 'last_name',
        'lastname': 'last_name',
        'mobile': 'mobile_number',
        'phone': 'mobile_number',
        'phone_number': 'mobile_number',
        'contact_number': 'mobile_number',
        'contact_no': 'mobile_number',
        'alt_phone': 'alternate_number',
        'alternate_phone': 'alternate_number',
        'secondary_phone': 'alternate_number',
        'email_address': 'email',
        'e-mail': 'email',
        'car_model': 'vehicle_model',
        'vehicle': 'vehicle_model',
        'pref_date': 'preferred_date',
        'date': 'preferred_date',
        'pref_time': 'preferred_time',
        'time': 'preferred_time',
        'service_date': 'service_date',
        'date_of_service': 'service_date',
        'service_time': 'service_time',
        'time_of_service': 'service_time',
        'select_date': 'service_date',
        'additional_complements': 'additional_complements',
        'additional_comments': 'additional_complements',
        'complements': 'additional_complements',
        'additional_services': 'additional_complements',
        'extra_services': 'additional_complements',
        'loc': 'location',
        'city': 'location',
        'dealership_location': 'location',
        'msg': 'message',
        'comment': 'message',
        'query': 'message',
        'questions': 'message',
        'preferred_contact_time': 'preferred_contact_time',
        'best_time_to_call': 'preferred_contact_time',
        'callback_time': 'preferred_contact_time',
        'call_back': 'preferred_contact_time',
        'vehicle_registration_number': 'vehicle_registration_number',
        'reg_no': 'vehicle_registration_number',
        'registration_number': 'vehicle_registration_number',
        'car_registration': 'vehicle_registration_number',
        'policy_expiry_date': 'policy_expiry_date',
        'expiry_date': 'policy_expiry_date',
        'insurance_expiry': 'policy_expiry_date',
        'loan_amount': 'loan_amount',
        'finance_amount': 'loan_amount',
        'emi_preference': 'emi_preference',
        'emi_option': 'emi_preference',
        'employment_type': 'employment_type',
        'occupation': 'employment_type',
        'job_type': 'employment_type',
        'monthly_income': 'monthly_income',
        'income': 'monthly_income',
        'salary': 'monthly_income',
        'loan_term': 'loan_term',
        'tenure': 'loan_term',
        'emi_period': 'loan_term',
        'current_car': 'current_car',
        'existing_vehicle': 'current_car',
        'vehicle_year': 'vehicle_year',
        'year_of_manufacture': 'vehicle_year',
        'manufacturing_year': 'vehicle_year',
        'vehicle_details': 'vehicle_details',
        'car_details': 'vehicle_details',
        'vehicle_condition': 'vehicle_condition',
        'car_condition': 'vehicle_condition',
        'course_type': 'course_type',
        'training_type': 'course_type',
        'training_preference': 'training_preference',
        'training_mode': 'training_preference',
        'license_type': 'license_type',
        'license_category': 'license_type',
        'training_location': 'training_location',
        'preferred_location': 'training_location',
        'enquiry_type': 'enquiry_type',
        'query_type': 'enquiry_type',
        'preferred_contact_method': 'preferred_contact_method',
        'contact_method': 'preferred_contact_method',
        'best_time_to_contact': 'best_time_to_contact',
        'contact_time': 'best_time_to_contact',
        'insurance_type': 'insurance_type',
        'coverage_type': 'insurance_type',
        'current_provider': 'current_provider',
        'insurance_company': 'current_provider',
        'policy_details': 'policy_details',
        'coverage_details': 'policy_details',
    }
    
    return field_mappings.get(field_name, field_name)

def store_form_submission(request_data):
    """
    Store any form submission (test drive, callback, service, feedback, etc.)
    in Google Sheets, with sheet selection based on form type.

    Args:
        request_data (dict): Form data containing user_id, request_type, car_name, etc.

    Returns:
        bool: True if stored successfully, False otherwise
    """
    try:
        # CRITICAL FIX: Ensure user_id is in request_data for phone/vehicle extraction
        # If user_id is not in request_data, try to get it from phone_number field (it might be the full user_id)
        if 'user_id' not in request_data and 'phone_number' in request_data:
            # Sometimes phone_number field contains the full user_id (e.g., 916301736775_2026-01-31_AST-1H453M)
            potential_user_id = request_data.get('phone_number', '')
            if '_' in str(potential_user_id):
                request_data['user_id'] = potential_user_id
                logger.info(f"✅ Extracted user_id from phone_number field: {potential_user_id}")
        
        # 1️⃣ Identify form type
        form_type = identify_form_type(request_data)

        # 2️⃣ Map form type to Google Sheet name using centralized function
        sheet_name = get_sheet_name_for_form_type(form_type)
        
        # Get appropriate spreadsheet ID
        spreadsheet_id = get_spreadsheet_id_for_form_type(form_type)

        # 3️⃣ Prepare data for Google Sheet
        # CRITICAL: Use request_data directly (it already has all form fields including user_id and vehicle_registration)
        # Only add missing default fields
        form_data = dict(request_data)  # Copy request_data to avoid modifying the original
        
        # Add default fields only if they don't exist
        if 'service_type' not in form_data:
            form_data['service_type'] = form_type
        if 'location' not in form_data:
            form_data['location'] = 'WhatsApp Bot'
        if 'submission_timestamp' not in form_data:
            form_data['submission_timestamp'] = datetime.now().isoformat()
        if 'status' not in form_data:
            form_data['status'] = 'Pending'

        mobile = form_data.get('mobile_number') or form_data.get('phone_number') or 'N/A'
        logger.info(f"📝 Storing {form_type} submission: {mobile} -> {sheet_name} (ID: {spreadsheet_id})")

        # 4️⃣ Append to Google Sheet
        success = sheets_manager.append_form_data(sheet_name, form_data, form_type, spreadsheet_id=spreadsheet_id)

        if success:
            logger.info(f"✅ {form_type} submission stored successfully")
        else:
            logger.error(f"❌ Failed to store {form_type} submission")

        return success

    except Exception as e:
        logger.error(f"❌ Error storing form submission: {e}")
        return False

    except Exception as e:
        logger.error(f"❌ Error storing test callback data: {e}")
        return False