"""
Standalone OAuth2 Authentication helper for YouTube API.
"""
import os
import sys
from google_auth_oauthlib.flow import InstalledAppFlow
from config import CREDENTIALS_FILE, TOKEN_FILE

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/drive.readonly"
]

def main():
    if not os.path.exists(CREDENTIALS_FILE):
        print(f"[-] Missing credentials file: {CREDENTIALS_FILE}")
        sys.exit(1)

    print("=" * 80)
    print("           YOUTUBE OAUTH2 AUTHENTICATION")
    print("=" * 80)
    print("[*] Setting up authorization flow...")

    flow = InstalledAppFlow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=SCOPES
    )

    # Use run_local_server
    try:
        creds = flow.run_local_server(
            port=0,
            prompt='consent',
            authorization_prompt_message="\nPlease visit this URL to authorize this application: {url}\n"
        )
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
        print("\n[+] SUCCESS! Authentication credentials saved to token.json.")
    except Exception as e:
        print(f"\n[-] Authentication failed: {e}")
        if "access_denied" in str(e):
            print("\n[!] NOTE: 'access_denied' usually happens if:")
            print("    1. You clicked 'Cancel' or 'Back to safety' instead of 'Advanced' -> 'Go to ... (unsafe)'")
            print("    2. Or your Google Account is not added as a 'Test user' in Google Cloud Console.")
        sys.exit(1)

if __name__ == "__main__":
    main()
