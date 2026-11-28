"""
Metadata parser for YouTube Episode packages.
Extracts:
- Exact recommended title from YOUTUBE_METADATA.txt
- Full description
- SEO Tags
- Latest versioned thumbnail
- Sequential daily 8:00 PM BST schedule
"""
import os
import re
from datetime import datetime, timedelta
import pytz
from config import TARGET_TIMEZONE, SCHEDULE_HOUR, SCHEDULE_MINUTE

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

def extract_episode_number(name: str) -> int:
    """Extract numeric episode number from filename or directory name."""
    match = re.search(r'(?:episode|epsod|ep|part)\s*[-_]?\s*(\d+)', name, re.IGNORECASE)
    if match:
        return int(match.group(1))
    match_num = re.search(r'(\d+)', name)
    if match_num:
        return int(match_num.group(1))
    return 999999

def extract_version_number(filename: str) -> int:
    """Extract version number (e.g. -v1, -v2, -v3) for latest thumbnail selection."""
    m = re.search(r'[-_]v(\d+)', filename, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return 1

def clean_and_format_title(raw_title: str) -> str:
    """
    Standardizes title format to match the channel branding:
    'Daily English Conversation Practice: <Topic> | <Hook>'
    Completely removes 'Ep 3', 'Ep 4', 'Episode 41', '_ep164_', etc.
    Guarantees title <= 100 characters for YouTube.
    """
    t = re.sub(r'^[•\-\*\d\.\s]+', '', raw_title).strip()
    
    # Clean raw folder name patterns like EP164_ep164_... or _ep164_...
    t = re.sub(r'^EP\d+[:_\s]*', '', t, flags=re.I)
    t = re.sub(r'[_]+', ' ', t).strip()

    # If already starting with 'Daily English Conversation Practice:' and has no Ep/Episode word, keep it
    if t.startswith('Daily English Conversation Practice:') and not re.search(r'(?:^|\s)(?:ep|episode)\b', t, re.I):
        rest = t[len('Daily English Conversation Practice:'):].strip()
        if not re.search(r'(?:^|\s)(?:ep|episode)\b', rest, re.I) and not rest.startswith('_'):
            return t[:100]

    topic = None
    # Extract topic from known formats
    # 1. Daily Speak English | Ep \d+: <Topic> | ...
    m1 = re.search(r'Daily Speak English\s*\|\s*(?:Ep|Episode)\s*[-_]?\s*\d+\s*:\s*([^|]+)', t, re.I)
    # 2. Daily Speak English - Episode \d+ | <Topic>
    m2 = re.search(r'Daily Speak English\s*-\s*Episode\s*[-_]?\s*\d+\s*\|\s*(.*)', t, re.I)
    # 3. Daily English Conversation Practice: <Topic>
    m3 = re.search(r'Daily English Conversation Practice:\s*([^|]+)', t, re.I)

    if m1:
        topic = m1.group(1).strip()
    elif m2:
        topic = m2.group(1).strip()
    elif m3:
        topic = m3.group(1).strip()
    else:
        cleaned = re.sub(r'Daily Speak English\s*[-|]?\s*', '', t, flags=re.I)
        cleaned = re.sub(r'(?:^|\s)(?:Ep|Episode)\s*[-_]?\s*\d+\s*[:|-]?\s*', ' ', cleaned, flags=re.I)
        parts = [p.strip() for p in cleaned.split('|') if p.strip()]
        topic = parts[0] if parts else cleaned.strip()

    # Clean topic from any remaining Ep/Episode references
    topic = re.sub(r'(?:^|\s)(?:Ep|Episode)\s*[-_]?\s*\d+[:\- ]*', ' ', topic, flags=re.I).strip()
    # Remove speed indicators like (0.90x Speed)
    topic = re.sub(r'\(0\.\d+x\s*Speed\)', '', topic, flags=re.I).strip()
    topic = topic.strip(' |:-')
    if topic.islower():
        topic = topic.title()

    prefix = 'Daily English Conversation Practice: '
    
    # Hook options matching Episodes 1 & 2
    hooks = [
        ' | Speak English Naturally',
        ' | Speak Confidently',
        ' | Speak English',
        ''
    ]

    for h in hooks:
        candidate = f'{prefix}{topic}{h}'
        if len(candidate) <= 100:
            return candidate

    # If prefix + topic exceeds 100 chars, try shortening by subtitle if present
    if ':' in topic:
        main_topic = topic.split(':')[0].strip()
        for h in hooks:
            cand = f'{prefix}{main_topic}{h}'
            if len(cand) <= 100:
                return cand

    # Fallback to word-boundary truncation
    max_topic_len = 100 - len(prefix)
    truncated = topic[:max_topic_len].rsplit(' ', 1)[0]
    return f'{prefix}{truncated}'


def parse_metadata_file(meta_path: str, fallback_title: str):
    """
    Parses YOUTUBE_METADATA.txt to extract:
    - Recommended Title (Option 1 / Recommended), standardized
    - Video Description
    - SEO Tags
    """
    if not os.path.exists(meta_path):
        return clean_and_format_title(fallback_title), "", []

    with open(meta_path, "r", encoding="utf-8", errors="ignore") as f:
        text = f.read()

    # 1. Title: Look for Option 1, (Recommended), Title:, or EPISODE \d+:
    title = fallback_title
    title_m = re.search(r'(?:Option\s*1\s*(?:\([^)]+\))?|\(Recommended\))\s*:\s*\n*([^\n=]+)', text, re.IGNORECASE)
    if title_m:
        title = title_m.group(1).strip()
    else:
        std_title = re.search(r'(?:^|\n)(?:Title|শিরোনাম)\s*:\s*(.+?)(?=\n|$)', text, re.IGNORECASE)
        if std_title:
            title = std_title.group(1).strip()
        else:
            ep_title = re.search(r'(?:^|\n)EPISODE\s*\d+\s*:\s*(.+?)(?=\n|$)', text, re.IGNORECASE)
            if ep_title:
                title = ep_title.group(1).strip()
            else:
                top_line = text.strip().split('\n')[0].strip()
                if top_line and not top_line.startswith('=') and not top_line.startswith('-'):
                    title = top_line

    # Clean title from any leading bullets or markdown and standardize format
    title = clean_and_format_title(title)

    # 2. Description: Look for DESCRIPTION section
    desc = ""
    desc_m = re.search(
        r'(?:YOUTUBE\s+(?:VIDEO\s+)?DESCRIPTION|DESCRIPTION)\s*:?[^\n]*\n[-=]{5,}\s*\n(.*?)(?=\n[-=]{5,}|\n[🏷️#\s]*(?:YOUTUBE\s+)?(?:SEO\s+)?TAGS:?|$)',
        text, re.DOTALL | re.IGNORECASE
    )
    if desc_m:
        desc = desc_m.group(1).strip()
    else:
        std_desc = re.search(r'(?:^|\n)(?:Description|বিবরণ)\s*:\s*(.+?)(?=\n[A-Z\s]+:|$)', text, re.DOTALL | re.IGNORECASE)
        if std_desc:
            desc = std_desc.group(1).strip()
        else:
            desc = text.strip()

    # 3. Tags: Look for TAGS section
    tags = []
    # Format A: TAGS with dashed/equal underline
    tags_m_a = re.search(r'(?:YOUTUBE[^\n]*TAGS|TAGS)\s*:?[^\n]*\n[-=]{5,}\s*\n(.*?)(?=\n[-=]{5,}|$)', text, re.DOTALL | re.IGNORECASE)
    # Format B: TAGS: followed immediately by comma-separated line
    tags_m_b = re.search(r'(?:YOUTUBE[^\n]*TAGS|TAGS)\s*:\s*\n+([^\n=]+)', text, re.IGNORECASE)

    raw_tags = ""
    if tags_m_a:
        raw_tags = tags_m_a.group(1).strip()
    elif tags_m_b:
        raw_tags = tags_m_b.group(1).strip()

    if raw_tags:
        tags = [t.strip().lstrip('#') for t in re.split(r'[,;\n]+', raw_tags) if t.strip()]
    else:
        std_tags = re.search(r'(?:^|\n)(?:Tags|ট্যাগ|Keywords)\s*:\s*(.+?)(?=\n|$)', text, re.IGNORECASE)
        if std_tags:
            tags = [t.strip().lstrip('#') for t in re.split(r'[,;\n]+', std_tags.group(1)) if t.strip()]

    # Fallback to hashtags in description if no tags
    if not tags and desc:
        hashtags = re.findall(r'#([A-Za-z0-9_\u0980-\u09FF]+)', desc)
        if hashtags:
            tags = list(dict.fromkeys(hashtags))

    return title, desc, tags

def get_schedule_time_for_episode(episode_index: int, start_date=None) -> tuple:
    """
    Computes ISO 8601 UTC timestamp and local BST string for YouTube publishAt.
    Episode index is 0-based (0 = today at 8:00 PM BST, 1 = tomorrow 8:00 PM BST).
    """
    now = datetime.now(TARGET_TIMEZONE) if start_date is None else start_date
    target_date = now.date() + timedelta(days=episode_index)
    local_scheduled_time = TARGET_TIMEZONE.localize(
        datetime.combine(target_date, datetime.min.time().replace(hour=SCHEDULE_HOUR, minute=SCHEDULE_MINUTE, second=0))
    )
    utc_time = local_scheduled_time.astimezone(pytz.utc)
    return utc_time.strftime("%Y-%m-%dT%H:%M:%SZ"), local_scheduled_time.strftime("%Y-%m-%d %I:%M %p %Z")

def scan_episode_packages(content_dir: str):
    """
    Scans content_dir for episodes EP01..EP70.
    Selects the valid video, latest thumbnail, and parses YOUTUBE_METADATA.txt.
    """
    if not os.path.exists(content_dir):
        os.makedirs(content_dir, exist_ok=True)
        return []

    episodes = []
    items = sorted(os.listdir(content_dir))
    subdirs = [os.path.join(content_dir, d) for d in items if os.path.isdir(os.path.join(content_dir, d)) and d.startswith("EP")]

    for folder in subdirs:
        dirname = os.path.basename(folder)
        ep_num = extract_episode_number(dirname)

        files = os.listdir(folder)

        # 1. Find Video file
        video_file = None
        mp4_candidates = [
            os.path.join(folder, f) for f in files
            if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS and os.path.getsize(os.path.join(folder, f)) > 1024 * 1024
        ]
        if mp4_candidates:
            mp4_candidates.sort(key=lambda p: (1 if "_FULL" in p else 0, os.path.getsize(p)), reverse=True)
            video_file = mp4_candidates[0]

        # 2. Find Latest Thumbnail
        image_candidates = [
            os.path.join(folder, f) for f in files
            if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS and not f.endswith(".prompt.txt") and os.path.getsize(os.path.join(folder, f)) > 5 * 1024
        ]
        thumbnail_file = None
        if image_candidates:
            image_candidates.sort(
                key=lambda p: (extract_version_number(os.path.basename(p)), os.path.getmtime(p)),
                reverse=True
            )
            thumbnail_file = image_candidates[0]

        # 3. Find Metadata file
        metadata_file = None
        for f in files:
            if "metadata" in f.lower() and f.endswith(".txt"):
                metadata_file = os.path.join(folder, f)
                break
        if not metadata_file:
            for f in files:
                if f.endswith(".txt") and not f.endswith(".prompt.txt") and not "transcript" in f.lower():
                    metadata_file = os.path.join(folder, f)
                    break

        title = f"Episode {ep_num}"
        description = ""
        tags = []

        if metadata_file and os.path.exists(metadata_file):
            title, description, tags = parse_metadata_file(metadata_file, title)

        if video_file:
            episodes.append({
                "episode_number": ep_num,
                "folder": folder,
                "video_path": video_file,
                "thumbnail_path": thumbnail_file,
                "metadata_path": metadata_file,
                "title": title,
                "description": description,
                "tags": tags
            })

    # Sort episodes strictly by episode number (1, 2, 3... 70)
    episodes.sort(key=lambda x: x["episode_number"])

    # Compute daily 8:00 PM BST sequential timestamps
    for idx, ep in enumerate(episodes):
        utc_iso, local_str = get_schedule_time_for_episode(idx)
        ep["scheduled_publish_at"] = utc_iso
        ep["local_scheduled_time"] = local_str

    return episodes
