"""
Service Customer Lookup - Simplified Implementation

This module contains a cleaned-up version of the lookup_service_customer function.
Expected sheet format: Customer Name | Contact Number | Vehicle Number | Service Due Date
"""

import logger
    

def lookup_service_customer_fixed(self, phone_number: str):
    """
    Lookup customer details from the Service Contact Names sheet using phone number.
    
    Args:
        phone_number (str): The phone number to search for
        
    Returns:
        Optional[Dict[str, str]]: Dictionary with 'name', 'vehicle_number' and 'service_due_date' if found, else None
    """
    try:
        if not self.service or not self.insurance_contact_sheet_id:
            logger.warning("⚠️ Cannot lookup service customer: Service or Sheet ID missing")
            return None
        
        # Read the service_contact_names sheet
        # Expected format: Customer Name | Contact Number | Vehicle Number | Service Due Date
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
        phone_to_find = str(phone_number).strip()[-10:]
        
        for row in rows[1:]:  # Skip header
            if len(row) >= 2:
                # Search for phone number in the entire row
                phone_match_index = -1
                for idx, cell in enumerate(row):
                    cell_normalized = str(cell).strip().replace(" ", "").replace("+", "").replace("-", "")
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
                # If phone is at index 2: Name | Vehicle | Phone | Date  
                elif phone_match_index == 2:
                    vehicle_number = row[1] if len(row) > 1 else ""
                    service_due_date = row[3] if len(row) > 3 else ""
                # Default fallback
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
