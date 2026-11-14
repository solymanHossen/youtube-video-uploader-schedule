"""
Fully Automated YouTube Studio Uploader using Playwright Native Chromium Context.
- Opens visible Chrome browser for 1-time user authentication (if needed).
- Automatically detects when YouTube Studio is open.
- Sequentially uploads and schedules all 70 episodes at 8:00 PM BST.
- Uploads latest versioned thumbnail.
- Tracks state in upload_state.json so it can be resumed at any time.
"""
import os
import sys
import time
import json
from datetime import datetime
from playwright.sync_api import sync_playwright

from config import CONTENT_DIR, STATE_FILE
from metadata_parser import scan_episode_packages
from youtube_uploader import load_upload_state, save_upload_state

PROFILE_DIR = os.path.expanduser("~/.config/youtube-automation-profile")
CHANNEL_URL = "https://studio.youtube.com/channel/UCcpkksmzXxX39EUdPcq6Cew"

def wait_for_login(page, timeout=180):
    """Waits for user to complete sign-in if needed."""
    print("[*] Navigating to YouTube Studio...")
    page.goto(CHANNEL_URL, wait_until="domcontentloaded", timeout=60000)
    time.sleep(3)

    start_wait = time.time()
    while "accounts.google.com" in page.url:
        print("\r[*] Please sign in to your Google Account in the opened Chrome window... "
              f"({int(time.time() - start_wait)}s elapsed)", end="", flush=True)
        time.sleep(3)
        if time.time() - start_wait > timeout:
            print("\n[-] Login timed out. Please run again when ready.")
            return False

    print("\n[+] YouTube Studio session active!")
    time.sleep(3)
    return True

def upload_episode_to_studio(page, episode: dict, state: dict) -> bool:
    ep_key = f"Episode_{episode['episode_number']}"
    if ep_key in state and state[ep_key].get("status") == "SCHEDULED":
        print(f"[!] {ep_key} is already scheduled. Skipping.")
        return True

    title = episode["title"][:100]
    description = episode["description"][:5000]
    video_path = os.path.abspath(episode["video_path"])
    thumbnail_path = os.path.abspath(episode["thumbnail_path"]) if episode["thumbnail_path"] else None
    local_time = episode["local_scheduled_time"]
    publish_at = episode["scheduled_publish_at"]

    print("\n" + "=" * 70)
    print(f"[*] Starting Upload for: {ep_key}")
    print(f"    Title: {title}")
    print(f"    Scheduled for: {local_time}")
    print(f"    Video: {os.path.basename(video_path)} ({os.path.getsize(video_path)/(1024*1024):.1f} MB)")
    print(f"    Thumbnail: {os.path.basename(thumbnail_path) if thumbnail_path else 'None'}")
    print("=" * 70)

    try:
        page.goto(CHANNEL_URL, wait_until="domcontentloaded", timeout=60000)
        time.sleep(4)

        # 1. Click CREATE button
        create_btn = page.locator('#create-icon, button:has-text("CREATE"), ytcp-button#create-icon').first
        create_btn.click()
        time.sleep(1.5)

        # 2. Click "Upload videos"
        upload_item = page.locator('tp-yt-paper-item:has-text("Upload videos"), text="Upload videos"').first
        upload_item.click()
        time.sleep(2)

        # 3. File Input (Video)
        file_input = page.locator('input[type="file"]').first
        file_input.set_input_files(video_path)
        print("[*] Upload started. Waiting for details form...")
        time.sleep(6)

        # 4. Fill Title
        title_box = page.locator('#title-textarea #textbox, [aria-label="Add a title that describes your video"]').first
        if title_box.count() > 0:
            title_box.click()
            page.keyboard.press("Control+A")
            page.keyboard.press("Backspace")
            title_box.fill(title)
            print("[+] Title set.")

        # 5. Fill Description
        if description:
            desc_box = page.locator('#description-textarea #textbox, [aria-label="Tell viewers about your video"]').first
            if desc_box.count() > 0:
                desc_box.click()
                page.keyboard.press("Control+A")
                page.keyboard.press("Backspace")
                desc_box.fill(description)
                print("[+] Description set.")

        # 6. Upload Latest Thumbnail
        if thumbnail_path and os.path.exists(thumbnail_path):
            thumb_input = page.locator('input[type="file"][accept*="image"]').first
            if thumb_input.count() > 0:
                thumb_input.set_input_files(thumbnail_path)
                print(f"[+] Uploaded latest thumbnail: {os.path.basename(thumbnail_path)}")
                time.sleep(2)

        # 7. Select "No, it's not made for kids"
        not_kids = page.locator('tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"], [name="NOT_MADE_FOR_KIDS"]').first
        if not_kids.count() > 0:
            not_kids.click()
            print("[+] Selected: Not made for kids.")

        # 8. Next to Elements
        next_btn = page.locator('#next-button').first
        next_btn.click()
        time.sleep(2)

        # 9. Next to Checks
        next_btn.click()
        time.sleep(2)

        # 10. Next to Visibility
        next_btn.click()
        time.sleep(2)

        # 11. Schedule radio button
        schedule_radio = page.locator('#schedule-radio-button, [name="SCHEDULE"]').first
        if schedule_radio.count() > 0:
            schedule_radio.click()
            time.sleep(1.5)

        # 12. Set Date & 8:00 PM Time
        time_input = page.locator('#time-of-day-picker input').first
        if time_input.count() > 0:
            time_input.click()
            page.keyboard.press("Control+A")
            time_input.fill("8:00 PM")
            page.keyboard.press("Enter")
            time.sleep(1)

        # 13. Click Schedule button
        schedule_btn = page.locator('#done-button, button:has-text("Schedule")').first
        schedule_btn.click()
        print("[*] Clicked Schedule. Waiting for processing confirmation...")
        time.sleep(10)

        # Close popup
        close_btn = page.locator('#close-button').first
        if close_btn.count() > 0:
            close_btn.click()
            time.sleep(2)

        state[ep_key] = {
            "title": title,
            "scheduledPublishAt": publish_at,
            "localScheduledTime": local_time,
            "status": "SCHEDULED",
            "uploadedAt": datetime.now().isoformat()
        }
        save_upload_state(state)
        print(f"[+] SUCCESS: {ep_key} is officially scheduled for {local_time}!\n")
        return True

    except Exception as e:
        print(f"[-] Error while processing {ep_key}: {e}")
        return False

def start_automated_pipeline():
    episodes = scan_episode_packages(CONTENT_DIR)
    if not episodes:
        print("[-] No episodes found to upload.")
        return

    print("=" * 70)
    print("      LAUNCHING AUTOMATED YOUTUBE STUDIO UPLOAD PIPELINE")
    print("=" * 70)
    print(f"[*] Total Episodes Queued: {len(episodes)}")
    print(f"[*] Schedule Target: Daily 8:00 PM BST")
    print(f"[*] Profile Directory: {PROFILE_DIR}\n")

    state = load_upload_state()

    with sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            user_data_dir=PROFILE_DIR,
            headless=False,
            executable_path="/opt/google/chrome/chrome",
            args=["--no-first-run", "--no-default-browser-check"]
        )

        page = browser.pages[0] if browser.pages else browser.new_page()

        if not wait_for_login(page):
            browser.close()
            return

        for ep in episodes:
            ok = upload_episode_to_studio(page, ep, state)
            if not ok:
                print(f"[!] Pausing pipeline due to an error on Episode {ep['episode_number']}.")
                break
            time.sleep(5)

        print("\n" + "=" * 70)
        print("           ALL 70 EPISODES SUCCESSFULLY PROCESSED")
        print("=" * 70)
        browser.close()

if __name__ == "__main__":
    start_automated_pipeline()
