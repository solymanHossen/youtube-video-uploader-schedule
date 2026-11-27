"""
Robust Google Drive File Downloader & Verifier.
Downloads all missing thumbnails and YOUTUBE_METADATA.txt files.
"""
import os
import sys
import re
import time
import requests
from bs4 import BeautifulSoup

LOG_PATH = "/home/solyman/.gemini/antigravity/brain/98e7f3a2-fcdd-4833-90d1-7e013b7629e5/.system_generated/tasks/task-151.log"
CONTENT_DIR = "/home/solyman/Documents/Sechudule/content"

def build_file_map_from_log(log_path):
    if not os.path.exists(log_path):
        return {}, {}

    with open(log_path, "r", encoding="utf-8", errors="ignore") as f:
        lines = f.readlines()

    current_folder = None
    folder_file_map = {}
    filename_map = {}

    for line in lines:
        m_folder = re.search(r'Retrieving folder\s+(\S+)\s+(EP\w+)', line)
        if m_folder:
            current_folder = m_folder.group(2).strip()
            continue

        m_file = re.search(r'Processing file\s+(\S+)\s+(.+)', line)
        if m_file and current_folder:
            fid = m_file.group(1).strip()
            fname = m_file.group(2).strip()
            folder_file_map[(current_folder, fname)] = fid
            filename_map[fname] = fid

    return folder_file_map, filename_map

def download_drive_file(file_id: str, dest_path: str, max_retries: int = 3, drive_service=None) -> bool:
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    temp_path = dest_path + ".part"

    # 1. If official Google Drive API service is provided, use official API download
    if drive_service:
        from googleapiclient.http import MediaIoBaseDownload
        import io
        for attempt in range(1, max_retries + 1):
            try:
                request = drive_service.files().get_media(fileId=file_id)
                with open(temp_path, "wb") as f:
                    downloader = MediaIoBaseDownload(f, request, chunksize=10 * 1024 * 1024)
                    done = False
                    while not done:
                        status, done = downloader.next_chunk()
                if os.path.exists(temp_path) and os.path.getsize(temp_path) > 0:
                    os.replace(temp_path, dest_path)
                    return True
            except Exception as e:
                print(f"[!] Drive API download attempt {attempt}/{max_retries} failed for {os.path.basename(dest_path)}: {e}")
                time.sleep(2)
        if os.path.exists(temp_path):
            os.remove(temp_path)
        return False

    # 2. Fallback to direct HTTP proxy download
    for attempt in range(1, max_retries + 1):
        try:
            session = requests.Session()
            url = f"https://drive.usercontent.google.com/download?id={file_id}"
            resp = session.get(url, stream=True, timeout=30)

            if "text/html" in resp.headers.get("Content-Type", ""):
                soup = BeautifulSoup(resp.text, "html.parser")
                form = soup.find("form", id="download-form")
                if form:
                    action = form.get("action")
                    params = {}
                    for inp in form.find_all("input"):
                        name = inp.get("name")
                        val = inp.get("value", "")
                        if name:
                            params[name] = val
                    resp = session.get(action, params=params, stream=True, timeout=30)

            # Check if second response is also HTML (e.g. Quota exceeded page)
            if "text/html" in resp.headers.get("Content-Type", ""):
                soup2 = BeautifulSoup(resp.text, "html.parser")
                title_text = soup2.title.text if soup2.title else ""
                if "quota exceeded" in title_text.lower():
                    print(f"[-] Google Drive quota exceeded for {os.path.basename(dest_path)}")
                    time.sleep(2)
                    continue

            if resp.status_code != 200:
                print(f"[-] HTTP error {resp.status_code} for {os.path.basename(dest_path)}")
                time.sleep(2)
                continue

            with open(temp_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)

            if os.path.exists(temp_path) and os.path.getsize(temp_path) > 0:
                os.replace(temp_path, dest_path)
                return True

        except Exception as e:
            print(f"\n[!] Attempt {attempt}/{max_retries} failed for {os.path.basename(dest_path)}: {e}")
            time.sleep(2)

    if os.path.exists(temp_path):
        os.remove(temp_path)
    return False

def download_all_missing_assets():
    print("=" * 80)
    print("      DOWNLOADING ALL MISSING THUMBNAILS AND METADATA FILES")
    print("=" * 80)

    folder_file_map, filename_map = build_file_map_from_log(LOG_PATH)
    episode_dirs = sorted([d for d in os.listdir(CONTENT_DIR) if d.startswith("EP") and os.path.isdir(os.path.join(CONTENT_DIR, d))])

    missing_items = []

    for (f_folder, f_name), fid in folder_file_map.items():
        if f_folder in episode_dirs:
            # We are interested in thumbnails (.png, .jpg) and YOUTUBE_METADATA.txt
            if f_name.endswith((".png", ".jpg", ".jpeg")) or "metadata" in f_name.lower():
                expected_path = os.path.join(CONTENT_DIR, f_folder, f_name)
                if not os.path.exists(expected_path) or os.path.getsize(expected_path) == 0:
                    missing_items.append((f_folder, f_name, fid, expected_path))

    print(f"[*] Found {len(missing_items)} missing thumbnail/metadata files to download.\n")

    for idx, (folder, fname, fid, dest) in enumerate(missing_items, 1):
        print(f"[{idx}/{len(missing_items)}] Downloading {folder}/{fname}...")
        ok = download_drive_file(fid, dest)
        if ok:
            print(f"    [+] OK ({os.path.getsize(dest)/(1024):.1f} KB)")
        else:
            print(f"    [-] FAILED")
        time.sleep(0.5)

    print("\n" + "=" * 80)
    print("              ALL ASSETS DOWNLOAD COMPLETE")
    print("=" * 80)

if __name__ == "__main__":
    download_all_missing_assets()
