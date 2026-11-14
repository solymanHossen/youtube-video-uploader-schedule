"""
Main orchestrator CLI for YouTube Automated Scheduling System.
"""
import os
import sys
import argparse
from config import CONTENT_DIR, STATE_FILE, DRIVE_FOLDER_URL
from metadata_parser import scan_episode_packages
from drive_downloader import download_drive_folder
from youtube_uploader import (
    load_upload_state,
    get_authenticated_service,
    upload_and_schedule_episode
)

def show_schedule_preview(episodes):
    """Prints a beautiful table preview of parsed episodes and their scheduled times."""
    print("\n" + "=" * 90)
    print("                 YOUTUBE AUTOMATED UPLOAD & SCHEDULE PLAN")
    print("=" * 90)
    print(f"{'Ep #':<6} | {'Scheduled Time (BST)':<24} | {'Title':<30} | {'Video File':<20}")
    print("-" * 90)

    for ep in episodes:
        title_disp = (ep['title'][:27] + "...") if len(ep['title']) > 30 else ep['title']
        video_disp = os.path.basename(ep['video_path'])
        if len(video_disp) > 18:
            video_disp = video_disp[:15] + "..."
        print(f"{ep['episode_number']:<6} | {ep['local_scheduled_time']:<24} | {title_disp:<30} | {video_disp:<20}")

    print("=" * 90)
    print(f"Total Episodes Detected: {len(episodes)}")
    print(f"Schedule: 8:00 PM Daily (Bangladesh Standard Time, UTC+6)")
    print("=" * 90 + "\n")

def main():
    parser = argparse.ArgumentParser(description="YouTube Automated Episode Uploader & Scheduler")
    parser.add_argument("--sync-drive", action="store_true", help="Download content from Google Drive")
    parser.add_argument("--dry-run", action="store_true", help="Scan local files and preview schedule without uploading")
    parser.add_argument("--upload", action="store_true", help="Upload and schedule episodes on YouTube via official API")
    parser.add_argument("--studio", action="store_true", help="Upload and schedule episodes directly via YouTube Studio in Chrome (no API limit)")
    parser.add_argument("--status", action="store_true", help="View current upload and schedule status")
    args = parser.parse_args()

    if args.status:
        state = load_upload_state()
        if not state:
            print("[*] No videos uploaded yet.")
            return
        print("\n" + "=" * 80)
        print("                  CURRENT YOUTUBE UPLOAD STATE")
        print("=" * 80)
        for ep_key, info in state.items():
            print(f"{ep_key}:")
            print(f"  Title: {info.get('title')}")
            print(f"  Scheduled: {info.get('localScheduledTime')} ({info.get('scheduledPublishAt')})")
            print(f"  Video URL: {info.get('url')}")
            print(f"  Status: {info.get('status')}")
            print("-" * 80)
        return

    if args.sync_drive:
        download_drive_folder()

    episodes = scan_episode_packages(CONTENT_DIR)

    if not episodes:
        print(f"[!] No episode videos found in: {CONTENT_DIR}")
        print(f"    Please place episode files or folders in: {CONTENT_DIR}")
        print("    Example directory structure:")
        print("      content/")
        print("        ├── Episode 1/")
        print("        │   ├── video.mp4")
        print("        │   ├── thumbnail.jpg")
        print("        │   └── metadata.txt")
        print("        └── Episode 2/")
        print("            ├── video.mp4")
        print("            ├── thumbnail.jpg")
        print("            └── metadata.txt")
        return

    show_schedule_preview(episodes)

    if args.dry_run:
        print("[*] Dry run complete. No videos uploaded.")
        return

    if args.studio:
        from studio_uploader import start_automated_pipeline
        start_automated_pipeline()
        return

    if args.upload:
        state = load_upload_state()
        try:
            youtube = get_authenticated_service()
        except FileNotFoundError as fnf:
            print(f"\n[-] Authentication setup required:\n{fnf}")
            return
        except Exception as e:
            print(f"\n[-] Failed to authenticate: {e}")
            return

        print(f"[*] Starting sequential upload and scheduling for {len(episodes)} episodes...\n")
        success_count = 0
        import time
        for ep in episodes:
            ep_num = ep["episode_number"]
            ok = False
            for attempt in range(1, 4):
                ok = upload_and_schedule_episode(youtube, ep, state)
                if ok:
                    break
                print(f"[!] Episode {ep_num} upload attempt {attempt}/3 failed. Waiting 10s before retry...")
                time.sleep(10)

            if ok:
                success_count += 1
            else:
                print(f"[!] Pausing uploads due to persistent error on Episode {ep_num}.")
                break

        print(f"\n[+] Batch complete: {success_count}/{len(episodes)} episodes scheduled.")

if __name__ == "__main__":
    if len(sys.argv) == 1:
        # Default behavior: run dry-run preview
        sys.argv.append("--dry-run")
    main()

