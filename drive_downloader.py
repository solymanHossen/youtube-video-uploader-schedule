"""
Google Drive content sync and downloader module.
"""
import os
import sys
import subprocess
from config import DRIVE_FOLDER_URL, CONTENT_DIR

def download_drive_folder(folder_url=DRIVE_FOLDER_URL, output_dir=CONTENT_DIR):
    """
    Attempts to download all folder contents from Google Drive using gdown.
    Returns True if successful, False if permission/network error.
    """
    os.makedirs(output_dir, exist_ok=True)
    print(f"[*] Attempting to download from Google Drive: {folder_url}")
    print(f"[*] Destination: {output_dir}")

    venv_gdown = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "bin", "gdown")
    cmd = [venv_gdown if os.path.exists(venv_gdown) else "gdown", "--folder", folder_url, "-O", output_dir]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            print("[+] Successfully downloaded content from Google Drive!")
            return True
        else:
            print(f"[-] Download failed: {proc.stderr.strip() or proc.stdout.strip()}")
            if "status code 401" in (proc.stderr + proc.stdout):
                print("\n[!] IMPORTANT: The Google Drive folder link is currently private/restricted.")
                print("    Please set the Google Drive folder permission to 'Anyone with the link can view' (যেকোনো ব্যক্তি যার কাছে লিংক আছে).")
                print("    Alternatively, you can copy your episode folders directly into:")
                print(f"    {output_dir}")
            return False
    except Exception as e:
        print(f"[-] Error invoking gdown: {e}")
        return False

if __name__ == "__main__":
    download_drive_folder()

