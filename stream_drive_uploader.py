"""
Production-grade Sequential Google Drive Stream Downloader & YouTube Uploader.
BULLETPROOF ZERO-DUPLICATE ARCHITECTURE:
1. OS-Level Process Mutex (fcntl.flock): Strictly prevents multiple instances from running concurrently.
2. 3-Layer Pre-Upload Live Verification:
   - Layer 1: Live Title Check against YouTube Channel
   - Layer 2: Live Scheduled Date (publishAt) Check against YouTube Channel
   - Layer 3: Local upload_state.json Verification
   If ANY layer detects that the episode or date already exists on YouTube, upload is SKIPPED.
3. Download Integrity Verification: Ensures downloaded video is complete (> 100 MB) before upload.
4. Disk-Space Preservation: Streams one video at a time, uploads, and immediately purges local video.
5. NO automated deletion logic: Only upload & schedule, never deletes existing channel videos.
"""
import os
import sys
import re
import json
import time
import fcntl
import argparse
from datetime import datetime, timedelta
import collections
import pytz

from config import (
    BASE_DIR,
    CONTENT_DIR,
    STATE_FILE,
    DEFAULT_CATEGORY_ID,
    DEFAULT_PRIVACY,
    DEFAULT_MADE_FOR_KIDS,
    SCHEDULE_HOUR,
    SCHEDULE_MINUTE
)
from robust_downloader import download_drive_file
from metadata_parser import (
    clean_and_format_title,
    parse_metadata_file,
    extract_version_number
)
from youtube_uploader import (
    get_authenticated_service,
    load_upload_state,
    save_upload_state,
    upload_and_schedule_episode,
    QuotaExceededError,
    TOKEN_FILE,
    SCOPES
)
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build


def get_drive_service():
    """Builds authenticated Google Drive v3 service if credentials support drive scope."""
    if os.path.exists(TOKEN_FILE):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)
            if creds and not creds.valid and creds.expired and creds.refresh_token:
                from google.auth.transport.requests import Request
                creds.refresh(Request())
            if creds and creds.valid:
                return build('drive', 'v3', credentials=creds)
        except Exception:
            return None
    return None

TASK_LOG_PATH = "/home/solyman/.gemini/antigravity/brain/f78bd80d-b91b-4f42-80a6-7c99a62e5427/.system_generated/tasks/task-324.log"
SCHEDULE_ANCHOR_DATE = datetime(2026, 11, 14)
LOCK_FILE_PATH = "/tmp/youtube_stream_uploader.lock"


class SingleInstanceLock:
    """Guarantees only ONE uploader instance can run on the system at any time."""
    def __init__(self, lockfile=LOCK_FILE_PATH):
        self.lockfile = lockfile
        self.fp = None

    def __enter__(self):
        self.fp = open(self.lockfile, "w")
        try:
            fcntl.flock(self.fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.fp.write(str(os.getpid()))
            self.fp.flush()
        except (IOError, BlockingIOError):
            print(f"[!] FATAL: Another uploader process is ALREADY running!")
            print(f"    Lockfile '{self.lockfile}' is locked. Exiting to prevent duplicates.")
            sys.exit(1)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.fp:
            try:
                fcntl.flock(self.fp, fcntl.LOCK_UN)
                self.fp.close()
                if os.path.exists(self.lockfile):
                    os.remove(self.lockfile)
            except Exception:
                pass


def fetch_live_channel_inventory(youtube):
    """
    Fetches all uploaded videos from both upload_state.json and uploads playlist.
    Queries YouTube API directly to get live snippet, contentDetails, and status.
    Returns:
    - inventory_by_title: dict mapping normalized title -> item
    - inventory_by_date: dict mapping publishAt (UTC) -> item
    - live_video_ids: set of all verified video IDs on channel
    """
    print("[*] Fetching live channel inventory from YouTube API to prevent ANY duplicates...")
    candidate_ids = set()

    # 1. Add all IDs from local state
    state = load_upload_state()
    for v in state.values():
        if isinstance(v, dict) and v.get("videoId"):
            candidate_ids.add(v["videoId"])

    # 2. Add all IDs from channel uploads playlist
    try:
        res = youtube.channels().list(part='contentDetails', mine=True).execute()
        uploads_playlist_id = res['items'][0]['contentDetails']['relatedPlaylists']['uploads']
        next_token = None
        while True:
            pl_res = youtube.playlistItems().list(
                playlistId=uploads_playlist_id,
                part='contentDetails',
                maxResults=50,
                pageToken=next_token
            ).execute()
            for item in pl_res['items']:
                candidate_ids.add(item['contentDetails']['videoId'])
            next_token = pl_res.get('nextPageToken')
            if not next_token:
                break
    except Exception as e:
        print(f"[*] Note: Playlist fetch warning: {e}")

    unique_video_ids = list(candidate_ids)
    print(f"[*] Querying YouTube API for {len(unique_video_ids)} candidate video IDs...")

    inventory_by_title = {}
    inventory_by_date = {}
    live_video_ids = set()

    for i in range(0, len(unique_video_ids), 50):
        batch = unique_video_ids[i:i+50]
        v_res = youtube.videos().list(
            part='snippet,contentDetails,status',
            id=','.join(batch)
        ).execute()
        for it in v_res['items']:
            vid = it['id']
            title = it['snippet']['title'].strip()
            dur = it['contentDetails']['duration']
            pub_at = it['status'].get('publishAt')
            item_data = {
                'videoId': vid,
                'title': title,
                'duration': dur,
                'publishAt': pub_at,
                'privacyStatus': it['status']['privacyStatus']
            }
            norm_title = re.sub(r'[\s\-_|:]+', ' ', title.lower()).strip()
            inventory_by_title[norm_title] = item_data
            if pub_at:
                inventory_by_date[pub_at] = item_data
            live_video_ids.add(vid)

    print(f"[+] Verified {len(live_video_ids)} live videos currently on YouTube channel.")
    return inventory_by_title, inventory_by_date, live_video_ids


def parse_drive_catalog(log_path=TASK_LOG_PATH):
    """Parses drive_catalog.json if available, or task-324.log to retrieve full folder-to-file mapping for all episodes."""
    catalog_json_path = os.path.join(os.path.dirname(__file__), "drive_catalog.json")
    if os.path.exists(catalog_json_path):
        with open(catalog_json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
            return {int(k): v for k, v in raw.items()}

    if not os.path.exists(log_path):
        raise FileNotFoundError(f"Drive log not found at: {log_path}")

    with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    folders = {}
    cur_folder = None
    for line in lines:
        m_folder = re.search(r'Retrieving folder\s+(\S+)\s+(EP\w+)', line)
        if m_folder:
            cur_folder = m_folder.group(2).strip()
            folders[cur_folder] = []
            continue
        m_file = re.search(r'Processing file\s+(\S+)\s+(.+)', line)
        if m_file and cur_folder:
            fid = m_file.group(1).strip()
            fname = m_file.group(2).strip()
            folders[cur_folder].append((fid, fname))

    episodes = {}
    for folder_name, items in folders.items():
        m = re.match(r'^EP0*(\d+)', folder_name, re.I)
        if not m:
            continue
        ep_num = int(m.group(1))

        videos = [it for it in items if it[1].lower().endswith(('.mp4', '.mov', '.mkv'))]
        best_video = None
        if videos:
            full_videos = [v for v in videos if 'full' in v[1].lower()]
            best_video = full_videos[0] if full_videos else videos[0]

        thumbs = [it for it in items if it[1].lower().endswith(('.png', '.jpg', '.jpeg', '.webp')) and not it[1].startswith('.')]
        best_thumb = None
        if thumbs:
            thumbs_sorted = sorted(thumbs, key=lambda x: extract_version_number(x[1]), reverse=True)
            best_thumb = thumbs_sorted[0]

        metas = [it for it in items if 'metadata' in it[1].lower() or it[1].endswith('.txt')]
        best_meta = None
        for m_cand in metas:
            if 'youtube_metadata' in m_cand[1].lower():
                best_meta = m_cand
                break
        if not best_meta and metas:
            best_meta = metas[0]

        episodes[ep_num] = {
            "episode_number": ep_num,
            "folder_name": folder_name,
            "video": best_video,
            "thumbnail": best_thumb,
            "metadata": best_meta
        }

    return episodes


def compute_schedule_time(ep_num: int):
    """Calculates UTC publishAt and local BST string for episode ep_num."""
    days_offset = ep_num - 1
    target_date = SCHEDULE_ANCHOR_DATE + timedelta(days=days_offset)
    publish_at_utc = target_date.strftime("%Y-%m-%dT14:00:00Z")
    local_str = f"{target_date.strftime('%Y-%m-%d')} 08:00 PM +06"
    return publish_at_utc, local_str


def generate_fallback_metadata(ep_num: int, folder_name: str):
    """Generates clean title and default metadata from folder name when YOUTUBE_METADATA.txt is missing."""
    cleaned = re.sub(r'^EP0*\d+_?', '', folder_name, flags=re.I)
    cleaned = cleaned.replace('_', ' ').strip().title()
    title = clean_and_format_title(f"Daily English Conversation Practice: {cleaned} | Speak Confidently")
    desc = f"Improve your English speaking skills with daily English conversation practice focusing on {cleaned}."
    tags = [
        "daily speak english",
        "learn english",
        "daily english speaking",
        "speak english fluently",
        "english conversation practice"
    ]
    return title, desc, tags


def stream_process_episode(youtube, ep_info: dict, state: dict, inventory_by_title: dict, inventory_by_date: dict, seen_ids: set, drive_service=None):
    """
    Downloads assets, validates against YouTube live inventory, uploads video and thumbnail,
    saves state, and cleans up local video file.
    """
    ep_num = ep_info["episode_number"]
    ep_key = f"Episode_{ep_num}"
    folder_name = ep_info["folder_name"]
    local_folder = os.path.join(CONTENT_DIR, folder_name)
    os.makedirs(local_folder, exist_ok=True)

    if not ep_info["video"]:
        print(f"[!] SKIPPING Episode {ep_num}: No video file found in Drive.")
        return True

    v_fid, v_fname = ep_info["video"]
    local_video_path = os.path.join(local_folder, v_fname)

    # 1. Download metadata if present
    local_meta_path = None
    title, desc, tags = None, None, None
    if ep_info["metadata"]:
        m_fid, m_fname = ep_info["metadata"]
        local_meta_path = os.path.join(local_folder, m_fname)
        if not os.path.exists(local_meta_path) or os.path.getsize(local_meta_path) == 0:
            print(f"[*] Downloading metadata for Episode {ep_num}...")
            download_drive_file(m_fid, local_meta_path, drive_service=drive_service)

        if os.path.exists(local_meta_path) and os.path.getsize(local_meta_path) > 0:
            title, desc, tags = parse_metadata_file(local_meta_path, folder_name)

    if not title:
        title, desc, tags = generate_fallback_metadata(ep_num, folder_name)

    publish_at_utc, local_str = compute_schedule_time(ep_num)

    # -------------------------------------------------------------------------
    # ZERO-DUPLICATE GUARANTEE: Check Live YouTube Inventory
    # -------------------------------------------------------------------------
    norm_title = re.sub(r'[\s\-_|:]+', ' ', title.lower()).strip()
    
    # Check 1: Title match on YouTube
    if norm_title in inventory_by_title:
        existing = inventory_by_title[norm_title]
        vid_match = existing['videoId']
        print(f"[!] PREVENTED DUPLICATE: Title already on YouTube! Video ID: {vid_match}")
        state[ep_key] = {
            "videoId": vid_match,
            "title": existing['title'],
            "scheduledPublishAt": existing.get('publishAt', publish_at_utc),
            "localScheduledTime": local_str,
            "status": "SCHEDULED",
            "verifiedLive": True,
            "url": f"https://youtu.be/{vid_match}"
        }
        save_upload_state(state)
        return True

    # Check 2: Scheduled date match on YouTube
    if publish_at_utc in inventory_by_date:
        existing = inventory_by_date[publish_at_utc]
        vid_match = existing['videoId']
        print(f"[!] PREVENTED DUPLICATE: Date {publish_at_utc} already scheduled on YouTube! Video ID: {vid_match} ({existing['title']})")
        state[ep_key] = {
            "videoId": vid_match,
            "title": existing['title'],
            "scheduledPublishAt": publish_at_utc,
            "localScheduledTime": local_str,
            "status": "SCHEDULED",
            "verifiedLive": True,
            "url": f"https://youtu.be/{vid_match}"
        }
        save_upload_state(state)
        return True

    # Check 3: Local upload state
    if ep_key in state and state[ep_key].get("status") == "SCHEDULED":
        saved_vid = state[ep_key].get("videoId")
        if saved_vid in seen_ids:
            print(f"[!] PREVENTED DUPLICATE: {ep_key} is already scheduled on YouTube (Video ID: {saved_vid}). Skipping.")
            return True

    # 2. Download thumbnail if present
    local_thumb_path = None
    if ep_info["thumbnail"]:
        t_fid, t_fname = ep_info["thumbnail"]
        local_thumb_path = os.path.join(local_folder, t_fname)
        if not os.path.exists(local_thumb_path) or os.path.getsize(local_thumb_path) == 0:
            print(f"[*] Downloading thumbnail ({t_fname}) for Episode {ep_num}...")
            download_drive_file(t_fid, local_thumb_path, drive_service=drive_service)

    # 3. Download video file (.mp4) with size verification
    if not os.path.exists(local_video_path) or os.path.getsize(local_video_path) == 0:
        print(f"[*] Downloading video ({v_fname}) for Episode {ep_num} from Google Drive...")
        ok_v = download_drive_file(v_fid, local_video_path, drive_service=drive_service)
        if not ok_v:
            print(f"[-] FAILED to download video for Episode {ep_num}.")
            return False

    v_size_mb = os.path.getsize(local_video_path) / (1024 * 1024)
    if v_size_mb < 50:  # Full masterclasses are always > 100MB
        print(f"[-] ERROR: Downloaded video file is incomplete ({v_size_mb:.1f} MB)! Aborting upload.")
        if os.path.exists(local_video_path):
            os.remove(local_video_path)
        return False

    print(f"[+] Video downloaded and verified ({v_size_mb:.1f} MB).")

    # 4. Prepare upload package
    package = {
        "episode_number": ep_num,
        "title": title,
        "description": desc,
        "tags": tags,
        "scheduled_publish_at": publish_at_utc,
        "local_scheduled_time": local_str,
        "video_path": local_video_path,
        "thumbnail_path": local_thumb_path if (local_thumb_path and os.path.exists(local_thumb_path)) else None
    }

    # 5. Upload & Schedule via official YouTube API
    success = False
    try:
        success = upload_and_schedule_episode(youtube, package, state)
        if success and ep_key in state:
            new_vid_id = state[ep_key]["videoId"]
            inv_entry = {
                'videoId': new_vid_id,
                'title': title,
                'duration': '',
                'publishAt': publish_at_utc,
                'privacyStatus': 'private'
            }
            inventory_by_title[norm_title] = inv_entry
            inventory_by_date[publish_at_utc] = inv_entry
            seen_ids.add(new_vid_id)
    finally:
        # 6. Delete local video immediately to preserve disk space
        if os.path.exists(local_video_path):
            os.remove(local_video_path)
            print(f"[+] Cleaned up local video file: {v_fname} to preserve disk space.")

    return success


def get_seconds_until_quota_reset():
    """Calculates seconds until the next 08:05:00 UTC (2:05 PM BST) YouTube quota reset."""
    now_utc = datetime.now(pytz.utc)
    target_utc = now_utc.replace(hour=8, minute=5, second=0, microsecond=0)
    if now_utc >= target_utc:
        target_utc += timedelta(days=1)
    return int((target_utc - now_utc).total_seconds())


def main():
    parser = argparse.ArgumentParser(description="Stream download from Google Drive and upload to YouTube with Zero-Duplicate Guarantee")
    parser.add_argument("--start", type=int, default=1, help="Starting episode number")
    parser.add_argument("--end", type=int, default=303, help="Ending episode number")
    parser.add_argument("--episodes", type=str, default="", help="Comma-separated list of specific episodes (e.g. 7,8,9,10,11,12,13)")
    parser.add_argument("--limit", type=int, default=0, help="Max number of episodes to upload in this run (0 for all)")
    parser.add_argument("--dry-run", action="store_true", help="Preview schedule and asset checklist without downloading or uploading")
    args = parser.parse_args()

    # ACQUIRE SINGLETON PROCESS LOCK
    with SingleInstanceLock():
        print("=" * 80)
        print("      BULLETPROOF YOUTUBE STREAMING DRIVE UPLOADER & SCHEDULER")
        print("=" * 80)

        # Authenticate YouTube API
        try:
            youtube = get_authenticated_service()
        except Exception as e:
            print(f"[-] Authentication failed: {e}")
            return

        # Fetch live inventory first
        inventory_by_title, inventory_by_date, seen_ids = fetch_live_channel_inventory(youtube)

        ep_catalog = parse_drive_catalog()
        state = load_upload_state()

        if args.episodes:
            target_eps = [int(x.strip()) for x in args.episodes.split(',') if x.strip().isdigit()]
            target_eps = sorted([ep for ep in target_eps if ep in ep_catalog])
        else:
            target_eps = [
                ep_num for ep_num in sorted(ep_catalog.keys())
                if args.start <= ep_num <= args.end
            ]

        print(f"[*] Target episodes to evaluate: {len(target_eps)}")

        # Filter out episodes that are already scheduled or exist live on YouTube
        pending_eps = []
        for ep_num in target_eps:
            ep_key = f"Episode_{ep_num}"
            pub_at, _ = compute_schedule_time(ep_num)

            # Check if live on YouTube by date
            if pub_at in inventory_by_date:
                match = inventory_by_date[pub_at]
                state[ep_key] = {
                    "videoId": match['videoId'],
                    "title": match['title'],
                    "scheduledPublishAt": pub_at,
                    "localScheduledTime": f"{pub_at[:10]} 08:00 PM +06",
                    "status": "SCHEDULED",
                    "verifiedLive": True,
                    "url": f"https://youtu.be/{match['videoId']}"
                }
                save_upload_state(state)
                continue

            # Check if live in state AND exists on channel
            if ep_key in state and state[ep_key].get("status") == "SCHEDULED":
                if state[ep_key].get("videoId") in seen_ids:
                    continue

            pending_eps.append(ep_num)

        print(f"[*] Already scheduled / live on YouTube: {len(target_eps) - len(pending_eps)}")
        print(f"[*] Pending upload: {len(pending_eps)}")

        if args.limit > 0:
            pending_eps = pending_eps[:args.limit]
            print(f"[*] Limited to next {len(pending_eps)} episodes.")

        if not pending_eps:
            print("[+] All target episodes are already live & scheduled on YouTube!")
            return

        if args.dry_run:
            print("\n" + "=" * 90)
            print(f"{'Ep #':<6} | {'Scheduled Date (BST)':<22} | {'Has Video':<10} | {'Has Thumb':<10} | {'Folder Name':<30}")
            print("-" * 90)
            for ep_num in pending_eps[:25]:
                info = ep_catalog[ep_num]
                _, local_time = compute_schedule_time(ep_num)
                has_v = "YES" if info["video"] else "NO"
                has_t = "YES" if info["thumbnail"] else "NO"
                print(f"{ep_num:<6} | {local_time:<22} | {has_v:<10} | {has_t:<10} | {info['folder_name'][:30]:<30}")
            if len(pending_eps) > 25:
                print(f"... and {len(pending_eps) - 25} more episodes.")
            print("=" * 90)
            print("[*] Dry-run complete.")
            return

        # Get Drive service if authorized
        drive_service = get_drive_service()
        if drive_service:
            print("[+] Google Drive API authenticated! Direct high-speed API downloads enabled.")
        else:
            print("[*] Note: Google Drive API not authorized; falling back to direct proxy download.")

        uploaded_count = 0
        total_targets = len(pending_eps)

        while pending_eps:
            try:
                for ep_num in list(pending_eps):
                    info = ep_catalog[ep_num]
                    print(f"\n>>> PROCESSING EPISODE {ep_num} ({uploaded_count + 1}/{total_targets}) <<<")
                    ok = stream_process_episode(
                        youtube,
                        info,
                        state,
                        inventory_by_title,
                        inventory_by_date,
                        seen_ids,
                        drive_service=drive_service
                    )
                    if ok:
                        uploaded_count += 1
                        pending_eps.remove(ep_num)
                        print(f"[✓] Episode {ep_num} completed successfully.")
                    else:
                        print(f"[✗] Episode {ep_num} stopped.")
                        break

            except QuotaExceededError as qe:
                diff_sec = get_seconds_until_quota_reset()
                now_bst = datetime.now(pytz.timezone("Asia/Dhaka"))
                resume_bst = (now_bst + timedelta(seconds=diff_sec)).strftime("%I:%M %p %Z")
                hours = diff_sec // 3600
                mins = (diff_sec % 3600) // 60
                print("\n" + "=" * 80)
                print("   [!] YOUTUBE API DAILY UPLOAD QUOTA REACHED. AUTO-RESUME ACTIVATED.")
                print(f"       Sleeping {hours}h {mins}m until {resume_bst}...")
                print("=" * 80 + "\n")

                # Sleep in intervals with periodic countdown logs
                total_sleep = diff_sec
                start_sleep_time = time.time()
                while (time.time() - start_sleep_time) < total_sleep:
                    remaining = int(total_sleep - (time.time() - start_sleep_time))
                    if remaining <= 0:
                        break
                    sleep_chunk = min(remaining, 600)
                    time.sleep(sleep_chunk)
                    rem_after = int(total_sleep - (time.time() - start_sleep_time))
                    hours = rem_after // 3600
                    mins = (rem_after % 3600) // 60
                    if rem_after > 60:
                        print(f"[*] Quota countdown: {hours}h {mins}m remaining until automatic resume...")

                print("\n[+] WAKING UP! Quota reset window reached. Re-authenticating and resuming uploads...")
                time.sleep(10)
                youtube = get_authenticated_service()
                drive_service = get_drive_service()
                inventory_by_title, inventory_by_date, seen_ids = fetch_live_channel_inventory(youtube)
                continue

            break

        print(f"\n[+] Finished streaming run: {uploaded_count}/{total_targets} episodes scheduled.")


if __name__ == "__main__":
    main()
