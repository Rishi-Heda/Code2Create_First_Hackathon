import os
import base64
import psycopg2
from email.parser import BytesParser
from email.policy import default

from flask import Flask, request, jsonify
from flask_cors import CORS # Import CORS
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# --- Initialize Flask App ---
app = Flask(__name__)
# Enable Cross-Origin Resource Sharing (CORS)
# This allows your frontend (on a different port) to talk to this backend
CORS(app) 

# --- Your existing functions (setup_database, insert_email, get_gmail_service) ---
# --- remain exactly the same. No changes are needed for them. ---

SCOPES = ["INSERT_YOUR_SCOPES_HERE"]  # e.g., ['https://www.googleapis.com/auth/gmail.readonly']
NEON_CONNECTION_STRING = "INSERT_YOUR_NEON_CONNECTION_STRING_HERE"

def setup_database():
    """Connects to Neon and creates an 'emails' table if it doesn't exist."""
    with psycopg2.connect(NEON_CONNECTION_STRING) as conn:
        with conn.cursor() as cur:
            cur.execute("""
            CREATE TABLE IF NOT EXISTS emails (
                id SERIAL PRIMARY KEY,
                message_id TEXT UNIQUE NOT NULL,
                sender TEXT,
                subject TEXT,
                date TEXT,
                body TEXT
            )
            """)
            conn.commit()

def insert_email(message_id, sender, subject, date, body):
    """Inserts a single email into the Neon Postgres database, ignoring duplicates."""
    with psycopg2.connect(NEON_CONNECTION_STRING) as conn:
        with conn.cursor() as cur:
            sql = """
            INSERT INTO emails (message_id, sender, subject, date, body)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (message_id) DO NOTHING
            """
            cur.execute(sql, (message_id, sender, subject, date, body))
            conn.commit()

def get_gmail_service(email_address):
    # This function remains unchanged
    creds = None
    token_file = f"token_{email_address}.json"
    if os.path.exists(token_file):
        creds = Credentials.from_authorized_user_file(token_file, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            creds = flow.run_local_server(port=0)
        with open(token_file, "w") as token:
            token.write(creds.to_json())
    try:
        service = build("gmail", "v1", credentials=creds)
        return service
    except HttpError as error:
        print(f"An error occurred: {error}")
        return None

# --- NEW: Create a Flask API Endpoint ---
@app.route("/fetch-emails", methods=["POST"])
def fetch_emails_route():
    """
    This function is triggered when the frontend sends a request to the /fetch-emails URL.
    """
    # 1. Get the email address sent from the frontend
    data = request.get_json()
    email_address = data.get("email")

    if not email_address:
        return jsonify({"error": "Email address is required"}), 400

    token_file = f"token_{email_address}.json"
    
    try:
        # 2. Run your existing email-fetching logic
        setup_database()
        service = get_gmail_service(email_address)
        
        if not service:
            return jsonify({"error": "Failed to authenticate with Gmail"}), 500
            
        results = service.users().messages().list(userId="me", labelIds=["INBOX"], maxResults=10).execute()
        messages = results.get("messages", [])

        if not messages:
            return jsonify({"message": "No new messages found."}), 200
            
        for message_info in messages:
            msg = service.users().messages().get(userId="me", id=message_info["id"], format="raw").execute()
            raw_email_data = base64.urlsafe_b64decode(msg["raw"].encode("ASCII"))
            email_message = BytesParser(policy=default).parsebytes(raw_email_data)
            
            insert_email(
                message_id=message_info['id'],
                sender=email_message.get("from", "Unknown Sender"),
                subject=email_message.get("subject", "No Subject"),
                date=email_message.get("date", "Unknown Date"),
                body=get_email_body(email_message)
            )
        
        # 3. Send a success response back to the frontend
        return jsonify({"message": f"Successfully processed emails for {email_address}!"}), 200

    except Exception as e:
        # 4. Handle any errors and send an error response
        return jsonify({"error": str(e)}), 500
    finally:
        # Clean up the token file after the operation
        if os.path.exists(token_file):
            os.remove(token_file)

def get_email_body(email_message):
    """Helper function to extract the text body from an email message."""
    body = ""
    if email_message.is_multipart():
        for part in email_message.walk():
            if part.get_content_type() == "text/plain":
                body = part.get_payload(decode=True).decode(errors='ignore')
                break
    else:
        if email_message.get_content_type() == "text/plain":
            body = email_message.get_payload(decode=True).decode(errors='ignore')
    return body.strip()

# --- NEW: Run the Flask Server ---
if __name__ == "__main__":
    # Runs the server on localhost, port 5000
    # debug=True allows the server to auto-reload when you save changes
    app.run(host="0.0.0.0", port=5000, debug=True)