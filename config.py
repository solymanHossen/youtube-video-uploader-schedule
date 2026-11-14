"""
Configuration settings for YouTube Automated Scheduler
"""
import os
from datetime import time
import pytz

# Base directories
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONTENT_DIR = os.path.join(BASE_DIR, "content")
CREDENTIALS_FILE = os.path.join(BASE_DIR, "client_secret.json")
TOKEN_FILE = os.path.join(BASE_DIR, "token.json")
STATE_FILE = os.path.join(BASE_DIR, "upload_state.json")

# Scheduling configuration
# Bangladesh Standard Time is UTC+6
TARGET_TIMEZONE = pytz.timezone("Asia/Dhaka")
# 8:00 PM (20:00)
SCHEDULE_HOUR = 20
SCHEDULE_MINUTE = 0

# Google Drive folder ID or URL
DRIVE_FOLDER_URL = "https://drive.google.com/drive/folders/1SRFYpDSuo7U_DoIdBgVSbdSx7AikQd0s"
DRIVE_FOLDER_ID = "1SRFYpDSuo7U_DoIdBgVSbdSx7AikQd0s"

# YouTube default upload category: 24 = Entertainment, 27 = Education, 28 = Science & Tech, 22 = People & Blogs
DEFAULT_CATEGORY_ID = "27"
DEFAULT_PRIVACY = "private"  # Must be private for publishAt scheduling
DEFAULT_MADE_FOR_KIDS = False

