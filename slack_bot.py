import os
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from datetime import datetime, timedelta
import requests
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Initialize Slack app
app = App(token=os.environ.get("SLACK_BOT_TOKEN"))

# Trello configuration
TRELLO_API_KEY = os.environ.get("TRELLO_API_KEY")
TRELLO_TOKEN = os.environ.get("TRELLO_TOKEN")
TRELLO_BOARD_ID = os.environ.get("TRELLO_BOARD_ID")
TRELLO_LIST_ID = os.environ.get("TRELLO_LIST_ID")

# Store temporary task data (use database in production)
task_drafts = {}

# Priority options
PRIORITY_OPTIONS = ["High", "Medium", "Low"]

def create_trello_card(task_data):
    """Create a card in Trello with the provided task data"""
    url = "https://api.trello.com/1/cards"
    
    # Build description with all task details
    description = f"""Owner: {task_data['owner']}
Priority: {task_data['priority']}

Description:
{task_data.get('description', 'No description provided')}"""
    
    # Combine date and time for due date (if time provided)
    due_datetime = task_data['deadline']
    if task_data.get('time'):
        # Slack time picker returns time in HH:MM format in user's local timezone
        # Trello expects ISO 8601 format in UTC, but we'll use local time without Z suffix
        # This tells Trello to use the exact time specified without UTC conversion
        due_datetime = f"{task_data['deadline']}T{task_data['time']}:00"
    
    query = {
        'key': TRELLO_API_KEY,
        'token': TRELLO_TOKEN,
        'idList': TRELLO_LIST_ID,
        'name': task_data['task_name'],
        'desc': description,
        'due': due_datetime
    }
    
    response = requests.post(url, params=query)
    return response.json() if response.status_code == 200 else None

def get_modal_view(user_id, existing_data=None):
    """Generate the modal view for task creation"""
    existing_data = existing_data or {}
    
    # Build task name block
    task_name_element = {
        "type": "plain_text_input",
        "action_id": "task_name_input",
        "placeholder": {"type": "plain_text", "text": "Enter task name"}
    }
    if existing_data.get('task_name'):
        task_name_element["initial_value"] = existing_data['task_name']
    
    # Build description block
    description_element = {
        "type": "plain_text_input",
        "action_id": "description_input",
        "placeholder": {"type": "plain_text", "text": "Enter task description (optional)"},
        "multiline": True
    }
    if existing_data.get('description'):
        description_element["initial_value"] = existing_data['description']
    
    # Build owner block
    owner_element = {
        "type": "users_select",
        "action_id": "owner_input",
        "placeholder": {"type": "plain_text", "text": "Select task owner"}
    }
    if existing_data.get('owner'):
        owner_element["initial_user"] = existing_data['owner']
    
    # Build priority block
    priority_element = {
        "type": "static_select",
        "action_id": "priority_input",
        "placeholder": {"type": "plain_text", "text": "Select priority"},
        "options": [
            {"text": {"type": "plain_text", "text": p}, "value": p}
            for p in PRIORITY_OPTIONS
        ]
    }
    if existing_data.get('priority'):
        priority_element["initial_option"] = {
            "text": {"type": "plain_text", "text": existing_data['priority']}, 
            "value": existing_data['priority']
        }
    
    # Build deadline block
    deadline_element = {
        "type": "datepicker",
        "action_id": "deadline_input",
        "placeholder": {"type": "plain_text", "text": "Select deadline"}
    }
    if existing_data.get('deadline'):
        deadline_element["initial_date"] = existing_data['deadline']
    
    # Build time block
    time_element = {
        "type": "timepicker",
        "action_id": "time_input",
        "placeholder": {"type": "plain_text", "text": "Select time (optional)"}
    }
    if existing_data.get('time'):
        time_element["initial_time"] = existing_data['time']
    
    return {
        "type": "modal",
        "callback_id": "task_creation_modal",
        "title": {"type": "plain_text", "text": "Create Task"},
        "submit": {"type": "plain_text", "text": "Create"},
        "close": {"type": "plain_text", "text": "Cancel"},
        "blocks": [
            {
                "type": "input",
                "block_id": "task_name_block",
                "element": task_name_element,
                "label": {"type": "plain_text", "text": "Task Name *"}
            },
            {
                "type": "input",
                "block_id": "description_block",
                "element": description_element,
                "label": {"type": "plain_text", "text": "Description"},
                "optional": True
            },
            {
                "type": "input",
                "block_id": "owner_block",
                "element": owner_element,
                "label": {"type": "plain_text", "text": "Task Owner *"}
            },
            {
                "type": "input",
                "block_id": "priority_block",
                "element": priority_element,
                "label": {"type": "plain_text", "text": "Priority *"}
            },
            {
                "type": "input",
                "block_id": "deadline_block",
                "element": deadline_element,
                "label": {"type": "plain_text", "text": "Deadline Date *"}
            },
            {
                "type": "input",
                "block_id": "time_block",
                "element": time_element,
                "label": {"type": "plain_text", "text": "Deadline Time"},
                "optional": True
            }
        ]
    }

@app.command("/create-task")
def open_task_modal(ack, body, client):
    """Handle /create-task slash command"""
    ack()
    
    user_id = body["user_id"]
    
    # Open modal
    client.views_open(
        trigger_id=body["trigger_id"],
        view=get_modal_view(user_id)
    )

@app.view("task_creation_modal")
def handle_task_submission(ack, body, client, view):
    """Handle modal submission"""
    user_id = body["user"]["id"]
    
    # Extract values from modal
    values = view["state"]["values"]
    
    task_name = values["task_name_block"]["task_name_input"]["value"]
    description = values["description_block"]["description_input"].get("value", "")
    owner = values["owner_block"]["owner_input"]["selected_user"]
    priority = values["priority_block"]["priority_input"]["selected_option"]["value"]
    deadline = values["deadline_block"]["deadline_input"]["selected_date"]
    time = values["time_block"]["time_input"].get("selected_time", None)
    
    # Validate all mandatory fields are present
    errors = {}
    if not task_name or task_name.strip() == "":
        errors["task_name_block"] = "Task name is required"
    if not owner:
        errors["owner_block"] = "Task owner is required"
    if not priority:
        errors["priority_block"] = "Priority is required"
    if not deadline:
        errors["deadline_block"] = "Deadline is required"
    
    # If validation fails, return errors
    if errors:
        ack(response_action="errors", errors=errors)
        return
    
    # Acknowledge successful submission
    ack()
    
    # Prepare task data
    task_data = {
        "task_name": task_name,
        "description": description,
        "owner": owner,
        "priority": priority,
        "deadline": deadline,
        "time": time
    }
    
    # Create Trello card
    card = create_trello_card(task_data)
    
    if card:
        # Build confirmation message
        time_str = f" at {time}" if time else ""
        desc_preview = f"\n*Description:* {description[:100]}..." if description else ""
        
        # Send confirmation message
        client.chat_postMessage(
            channel=user_id,
            text=f"✅ Task created successfully!\n\n*Task:* {task_name}\n*Owner:* <@{owner}>\n*Priority:* {priority}\n*Deadline:* {deadline}{time_str}{desc_preview}\n\n<{card['url']}|View in Trello>"
        )
        
        # Notify task owner
        if owner != user_id:
            client.chat_postMessage(
                channel=owner,
                text=f"📋 You've been assigned a new task!\n\n*Task:* {task_name}\n*Priority:* {priority}\n*Deadline:* {deadline}{time_str}{desc_preview}\n*Created by:* <@{user_id}>\n\n<{card['url']}|View in Trello>"
            )
    else:
        client.chat_postMessage(
            channel=user_id,
            text="❌ Failed to create task in Trello. Please try again."
        )

def check_upcoming_deadlines():
    """Check for tasks with upcoming deadlines and send reminders"""
    # Get all cards from Trello board
    url = f"https://api.trello.com/1/lists/{TRELLO_LIST_ID}/cards"
    query = {
        'key': TRELLO_API_KEY,
        'token': TRELLO_TOKEN,
        'fields': 'name,due,desc'
    }
    
    response = requests.get(url, params=query)
    
    if response.status_code == 200:
        cards = response.json()
        today = datetime.now().date()
        
        for card in cards:
            if card.get('due'):
                due_date = datetime.fromisoformat(card['due'].replace('Z', '+00:00')).date()
                days_until_due = (due_date - today).days
                
                # Send reminder if deadline is in 1 day or today
                if days_until_due <= 1 and days_until_due >= 0:
                    # Extract owner from description
                    desc = card.get('desc', '')
                    owner = None
                    for line in desc.split('\n'):
                        if line.startswith('Owner:'):
                            owner_text = line.split(':', 1)[1].strip()
                            # Extract user ID if present
                            if owner_text.startswith('<@') and owner_text.endswith('>'):
                                owner = owner_text[2:-1]
                            break
                    
                    if owner:
                        urgency = "🚨 TODAY" if days_until_due == 0 else "⚠️ TOMORROW"
                        app.client.chat_postMessage(
                            channel=owner,
                            text=f"{urgency} - Task Deadline Reminder\n\n*Task:* {card['name']}\n*Due:* {due_date}\n\n<{card.get('shortUrl', '')}|View in Trello>"
                        )

# Schedule reminder checks
scheduler = BackgroundScheduler()
scheduler.add_job(func=check_upcoming_deadlines, trigger="interval", hours=6)  # Check every 6 hours
scheduler.start()

if __name__ == "__main__":
    # Start the app
    handler = SocketModeHandler(app, os.environ.get("SLACK_APP_TOKEN"))
    handler.start()