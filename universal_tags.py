from google import genai
from google.genai import types
import os

TAGGING = {}

# Initialize TAGGING for users
def init_tagging(user_id):
    if user_id not in TAGGING:
        TAGGING[user_id] = []

tag_it = {
    # General Navigation
    "hi": "greeting",
    "hello": "greeting",
    "main menu": "main_menu",
    "back to main menu": "back_to_main_menu",
    
    # Sales / Vehicle Interest
    "sales": "sales",
    "buy": "opt_for_buying",
    "interested": "interested",
    "choose model": "choose_model",
    "choose variant": "choose_variant",
     
    # Vehicles section removed to allow dynamic tagging
    
    # Forms / Requests → Unified as form_query
    "book a test drive": "form_query",
    "apply for car loan": "form_query",
    "exchange old car": "form_query",
    "talk to finance team": "form_query",
    "speak to executive": "form_query",
    "book a service": "form_query",
    "request a call back": "form_query",
    "driving school": "form_query",
    # Brochures → still vehicle_query (handled as entity)
    "download brochure": "brochure",
    "sonet brochure": "brochure",
    "syros brochure": "brochure",
    "carens brochure": "vehicle_query",
    "seltos brochure": "brochure",
    "carnival brochure": "vehicle_query",
    "ev6 brochure": "vehicle_query",
    "ev9 brochure": "vehicle_query",

    "carens ev brochure": "vehicle_query",
    
    # Services & Support
    "service": "service",
    "road assistance": "road_assistance",
    "customer relations": "customer_relations",
    "driving school": "driving_school",
    "insurance": "insurance",
    
    # Live agent
    "talk with live agent": "live_agent_talk",
    
    # Exit
    "exit": "exit",
    "thank you": "exit"
}

model1_system_prompt = """
You are a classification and summarization assistant.
 
### Your Task
 
You will be provided with a **session history**. Each message in the history will clearly indicate whether it is from the **User** or the **Model**.
 
Your responsibilities are:
 
1. **Focus only on User messages** (ignore Model responses when assigning tags).
2. For each **User query/message**, identify the intent strictly from the predefined tag list.
3. Create a concise **summary** of the overall user conversation.
4. Return the result in **JSON format**.
5. The final JSON must contain three fields:
 
   * `chat_summary`: a short summary of the overall user conversation.
   * `messages`: an ordered list of all user messages exactly as they appeared in the chat history.
   * `tags`: an ordered list of tags corresponding to each user message in `messages`.
 
### Allowed Tags
 
[
  "Greeting",
  "Agent Handover",
  "Opt for Buying",
  "Live Agent Talk",
  "Final Checkout",
  "Contact Us",
  "International Orders",
  "Cancellation Policy",
  "Return & Refund",
  "Shipping & Payments",
  "Order Tracking",
  "Collaborate",
  "WhatsApp Ordering Query",
  "Business Query",
  "Main Menu",
  "Sales",
  "Service",
  "Customer Relations",
  "Download Brochure",
  "Driving School",
  "Insurance",
  "Talk With Live Agent",
  "Interested",
  "Book a Test Drive",
  "Ongoing Offers",
  "No, Go to main menu",
  "Apply for Car Loan",
  "Exchange Old Car",
  "Talk to Finance Team",
  "Speak To Executive",
  "Exit",
  "Book a Service",
  "Road Assistance",
  "Request a Call Back",
  "Others",
  "Feedback Sales",
  "Feedback Service",
  "Sonet Brochure",
  "Syros Brochure",
  "Seltos Brochure",
  "Carens Brochure",
  "Carnival Brochure",
  "EV6 Brochure",

  "EV9 Brochure",
  "Carens EV Brochure",
  "Seltos Brochure Models",
  "Syros Brochure",
  "Sonet Brochure",
  "Carens Brochure",
  "Carnival Brochure",
  "EV6 Brochures",
  "EV9 Brochures",
  "Carens EV Brochures",
  "Choose Model",
  "Choose Variant",
  "🔁Back to main menu"
]
 
 
### Output Format
 
{
"chat_summary": "<short summary of the chat history>",
"messages": ["<user message 1>", "<user message 2>", "<user message 3>", "..."],
"tags": ["<tag for user message 1>", "<tag for user message 2>", "<tag for user message 3>", "..."]
}
 
"""

def get_ai_tag(user_id, prompt):
    """
    Get AI-generated tag using model1
    """
    import json
    try:
        GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')
        if not GEMINI_API_KEY:
            return "Others"
            
        client = genai.Client(api_key=GEMINI_API_KEY)
        
        chat = client.chats.create(
            model="gemini-2.5-flash",
            config=types.GenerateContentConfig(
                system_instruction=model1_system_prompt,
                temperature=0.5
            ),
            history=[]
        )
        
        response = chat.send_message(f"User: {prompt}")
        
        if response.text:
            cleaned_text = response.text.replace('```json', '').replace('```', '').strip()
            data = json.loads(cleaned_text)
            tags = data.get("tags", [])
            if tags:
                return tags[-1] # Return the last tag corresponding to the latest message
                
    except Exception as e:
        print(f"Error in get_ai_tag: {e}")
        
    return "Others"
