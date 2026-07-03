"""OAuth handling for the Gmail attachment downloader.

Each user supplies their own OAuth client (credentials.json) created in
their own Google Cloud project. Nothing here contains or requires shared
secrets; token.json is generated locally on first run and never committed.
"""
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

# Full mail access is required for the `cleanup` command's permanent-delete
# option (messages.delete); gmail.modify alone only covers archive/trash.
SCOPES = ["https://mail.google.com/"]


def get_gmail_service(credentials_path: Path, token_path: Path):
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not credentials_path.exists():
                raise FileNotFoundError(
                    f"OAuth client file not found at {credentials_path}. Create one in "
                    "Google Cloud Console under APIs & Services > Credentials > "
                    "Create Credentials > OAuth client ID > Desktop app, then download it there."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
            creds = flow.run_local_server(port=0)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json())
    return build("gmail", "v1", credentials=creds)
