"""
Production-grade YouTube Uploader and Scheduler using YouTube Data API v3.
Features:
- OAuth2 token management with auto-refresh
- Resumable chunked video upload with progress monitoring
- Scheduling at exact publishAt UTC timestamp (privacyStatus='private' + publishAt)
- Automated custom thumbnail upload
- Persistent state tracking (idempotency, prevents duplicate uploads)
"""
import os
import sys
import json
import time
from datetime import datetime
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from config import (
    CREDENTIALS_FILE,
    TOKEN_FILE,
    STATE_FILE,
    DEFAULT_CATEGORY_ID,
    DEFAULT_MADE_FOR_KIDS
)

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/drive.readonly"
]

def load_upload_state() -> dict:
    """Loads state of previously uploaded episodes to avoid duplicate uploads."""
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_upload_state(state: dict):
    """Saves updated state."""
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, ensure_ascii=False)

def get_authenticated_service():
    """
    Authenticates with YouTube Data API v3.
    Uses cached token if available; otherwise prompts OAuth2 consent.
    """
    creds = None
    if os.path.exists(TOKEN_FILE):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
        except Exception as e:
            print(f"[*] Invalid token file, re-authenticating: {e}")
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("[*] Refreshing expired OAuth token...")
            try:
                creds.refresh(Request())
            except Exception as e:
                print(f"[-] Token refresh failed: {e}. Re-authenticating...")
                creds = None

        if not creds:
            if not os.path.exists(CREDENTIALS_FILE):
                raise FileNotFoundError(
                    f"Google API credentials file '{CREDENTIALS_FILE}' not found!\n"
                    "Please download OAuth 2.0 Client Secret JSON from Google Cloud Console "
                    "and place it as 'client_secret.json' in this directory."
                )

            print("[*] Launching browser OAuth2 authorization flow...")
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
        print("[+] Authentication credentials saved successfully.")

    return build("youtube", "v3", credentials=creds)

class QuotaExceededError(Exception):
    """Raised when YouTube API quota (daily upload limit) is exceeded."""
    pass


def upload_and_schedule_episode(youtube, episode_data: dict, state: dict) -> bool:
    """
    Uploads a single episode video, schedules it, and uploads thumbnail.
    """
    ep_key = f"Episode_{episode_data['episode_number']}"
    if ep_key in state and state[ep_key].get("status") == "SCHEDULED":
        print(f"[!] {ep_key} is already uploaded & scheduled (Video ID: {state[ep_key].get('videoId')}). Skipping.")
        return True

    title = episode_data["title"][:100]  # YouTube title limit: 100 chars
    description = episode_data["description"][:5000]  # YouTube desc limit: 5000 chars
    tags = episode_data["tags"]
    publish_at = episode_data["scheduled_publish_at"]
    local_time_str = episode_data["local_scheduled_time"]
    video_path = episode_data["video_path"]
    thumbnail_path = episode_data["thumbnail_path"]

    print("\n" + "=" * 60)
    print(f"[*] Processing: {ep_key}")
    print(f"    Title: {title}")
    print(f"    Scheduled for: {local_time_str} (UTC: {publish_at})")
    print(f"    Video: {video_path}")
    print(f"    Thumbnail: {thumbnail_path or 'None'}")
    print(f"    Tags ({len(tags)}): {', '.join(tags[:5])}...")
    print("=" * 60)

    # Handle future scheduling vs past publish dates
    status_dict = {
        "selfDeclaredMadeForKids": DEFAULT_MADE_FOR_KIDS
    }
    from datetime import timezone
    now_utc = datetime.now(timezone.utc)
    target_dt = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
    if target_dt > now_utc:
        status_dict["privacyStatus"] = "private"
        status_dict["publishAt"] = publish_at
    else:
        status_dict["privacyStatus"] = "public"

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": DEFAULT_CATEGORY_ID
        },
        "status": status_dict
    }

    # Resumable upload in 10MB chunks
    chunk_size = 10 * 1024 * 1024
    media = MediaFileUpload(video_path, chunksize=chunk_size, resumable=True)

    try:
        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media
        )

        response = None
        print("[*] Uploading video in chunks...")
        last_pct = -1
        retry_count = 0
        max_chunk_retries = 10

        while response is None:
            try:
                status, response = request.next_chunk()
                if status:
                    pct = int(status.progress() * 100)
                    if pct != last_pct and pct % 10 == 0:
                        print(f"    Progress: {pct}%")
                        last_pct = pct
                retry_count = 0  # Reset retry counter on successful chunk
            except HttpError as err:
                if err.resp.status == 403 and "quotaExceeded" in str(err):
                    raise err
                if err.resp.status in [500, 502, 503, 504]:
                    retry_count += 1
                    if retry_count > max_chunk_retries:
                        raise err
                    wait_sec = min(5 * (2 ** (retry_count - 1)), 60)
                    print(f"[!] Server error {err.resp.status}. Retrying chunk in {wait_sec}s... ({retry_count}/{max_chunk_retries})")
                    time.sleep(wait_sec)
                else:
                    raise err
            except Exception as err:
                # Catch network timeout, socket drop, SSL error, etc.
                retry_count += 1
                if retry_count > max_chunk_retries:
                    raise err
                wait_sec = min(5 * (2 ** (retry_count - 1)), 60)
                print(f"[!] Network error during chunk upload ({err}). Retrying in {wait_sec}s... ({retry_count}/{max_chunk_retries})")
                time.sleep(wait_sec)

        video_id = response.get("id")
        print(f"[+] Video successfully uploaded! Video ID: {video_id}")
        print(f"    Watch URL: https://youtu.be/{video_id}")
        print(f"    Status: Scheduled for {local_time_str}")

        # Upload thumbnail if provided (with retries)
        if thumbnail_path and os.path.exists(thumbnail_path):
            print("[*] Uploading custom thumbnail...")
            for thumb_attempt in range(1, 4):
                try:
                    thumb_media = MediaFileUpload(thumbnail_path)
                    youtube.thumbnails().set(
                        videoId=video_id,
                        media_body=thumb_media
                    ).execute()
                    print("[+] Thumbnail uploaded successfully!")
                    break
                except Exception as te:
                    print(f"[!] Thumbnail upload attempt {thumb_attempt} failed: {te}")
                    if thumb_attempt < 3:
                        time.sleep(3)

        # Update persistent state
        state[ep_key] = {
            "videoId": video_id,
            "title": title,
            "scheduledPublishAt": publish_at,
            "localScheduledTime": local_time_str,
            "status": "SCHEDULED",
            "uploadedAt": datetime.now().isoformat(),
            "url": f"https://youtu.be/{video_id}"
        }
        save_upload_state(state)
        return True

    except HttpError as e:
        print(f"[-] HTTP Error uploading {ep_key}: {e}")
        err_str = str(e).lower()
        if "uploadlimitexceeded" in err_str or (e.resp.status in [403, 429] and ("quota" in err_str or "ratelimit" in err_str)):
            print("\n[!] CRITICAL: YouTube daily upload limit reached!")
            print("    YouTube channel or API has reached the maximum allowed video uploads for this 24-hour period.")
            print("    The upload script has saved state and can safely resume when the 24-hour rolling limit resets.")
            raise QuotaExceededError(f"YouTube daily upload limit reached: {e}")
        return False
    except Exception as e:
        print(f"[-] Unexpected error uploading {ep_key}: {e}")
        return False

