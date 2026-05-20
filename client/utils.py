"""
utils.py – Shared utility functions for the LAN Chat client.
=============================================================
Keeps client.py and gui.py clean by isolating helpers here.
"""

import datetime
import os
import json
import base64
import re
import threading
import sys

# ──────────────────────────────────────────────
# Timestamp helpers
# ──────────────────────────────────────────────

def now_timestamp() -> str:
    """Return current time as HH:MM:SS string."""
    return datetime.datetime.now().strftime("%H:%M:%S")


def now_date_str() -> str:
    """Return today's date as YYYY-MM-DD string (used for log filenames)."""
    return datetime.datetime.now().strftime("%Y-%m-%d")


# ──────────────────────────────────────────────
# Input validation
# ──────────────────────────────────────────────

def validate_username(username: str) -> tuple[bool, str]:
    """
    Validate a username.
    Returns (True, "") on success or (False, error_message) on failure.
    Rules:
      - 2-20 characters
      - Alphanumeric, underscores, hyphens only
      - No spaces
    """
    username = username.strip()
    if len(username) < 2:
        return False, "Username must be at least 2 characters."
    if len(username) > 20:
        return False, "Username must be 20 characters or fewer."
    if not re.match(r"^[a-zA-Z0-9_\-]+$", username):
        return False, "Username can only contain letters, numbers, _ and -"
    return True, ""


def validate_host(host: str) -> tuple[bool, str]:
    """Basic IPv4 address or hostname validation."""
    host = host.strip()
    if not host:
        return False, "Server IP cannot be empty."
    # Allow 'localhost'
    if host == "localhost":
        return True, ""
    # Simple IPv4 regex
    ipv4 = re.match(r"^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$", host)
    if ipv4:
        octets = [int(x) for x in ipv4.groups()]
        if all(0 <= o <= 255 for o in octets):
            return True, ""
        return False, "Invalid IP address (octets must be 0-255)."
    # Accept hostnames (letters, digits, hyphens, dots)
    if re.match(r"^[a-zA-Z0-9.\-]+$", host):
        return True, ""
    return False, "Invalid server address."


def validate_port(port_str: str) -> tuple[bool, str, int]:
    """
    Validate a port string.
    Returns (True, "", int_port) or (False, error_msg, 0).
    """
    try:
        port = int(port_str.strip())
    except ValueError:
        return False, "Port must be a number.", 0
    if not (1024 <= port <= 65535):
        return False, "Port must be between 1024 and 65535.", 0
    return True, "", port


# ──────────────────────────────────────────────
# Emoji shortcode expansion
# ──────────────────────────────────────────────

EMOJI_MAP = {
    ":smile:"    : "😊",
    ":laugh:"    : "😂",
    ":heart:"    : "❤️",
    ":fire:"     : "🔥",
    ":thumbsup:" : "👍",
    ":thumbsdown:": "👎",
    ":wave:"     : "👋",
    ":check:"    : "✅",
    ":x:"        : "❌",
    ":star:"     : "⭐",
    ":rocket:"   : "🚀",
    ":eyes:"     : "👀",
    ":party:"    : "🎉",
    ":sad:"      : "😢",
    ":angry:"    : "😠",
    ":cool:"     : "😎",
    ":think:"    : "🤔",
    ":zap:"      : "⚡",
    ":sun:"      : "☀️",
    ":moon:"     : "🌙",
}

def expand_emojis(text: str) -> str:
    """Replace :shortcode: patterns with actual emoji characters."""
    for code, emoji in EMOJI_MAP.items():
        text = text.replace(code, emoji)
    return text


def emoji_shortcodes() -> list[str]:
    """Return sorted list of all supported emoji shortcodes."""
    return sorted(EMOJI_MAP.keys())


# ──────────────────────────────────────────────
# Chat history (local file)
# ──────────────────────────────────────────────

HISTORY_DIR = os.path.join(os.path.dirname(__file__), "..", "assets", "history")


def ensure_history_dir():
    """Create history directory if it doesn't exist."""
    os.makedirs(HISTORY_DIR, exist_ok=True)


def history_filepath(room: str = "general") -> str:
    """Return path to today's history file for the given room."""
    ensure_history_dir()
    safe_room = re.sub(r"[^\w\-]", "_", room)
    filename  = f"{safe_room}_{now_date_str()}.jsonl"
    return os.path.join(HISTORY_DIR, filename)


def save_message(msg: dict, room: str = "general"):
    """Append a message dict to the local JSONL history file."""
    try:
        path = history_filepath(room)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(msg) + "\n")
    except OSError:
        pass  # Non-critical; silently ignore


def load_history(room: str = "general", max_lines: int = 200) -> list[dict]:
    """Load the last `max_lines` messages from today's history file."""
    path = history_filepath(room)
    if not os.path.exists(path):
        return []
    messages = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        messages.append(json.loads(line))
                    except json.JSONDecodeError:
                        pass
    except OSError:
        pass
    return messages[-max_lines:]


# ──────────────────────────────────────────────
# File transfer helpers
# ──────────────────────────────────────────────

MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB limit for file transfers


def encode_file(filepath: str) -> tuple[bool, str, str, str]:
    """
    Read a file and base64-encode it.
    Returns (success, filename, encoded_data, error_msg).
    """
    if not os.path.isfile(filepath):
        return False, "", "", "File not found."
    size = os.path.getsize(filepath)
    if size > MAX_FILE_SIZE:
        mb = size / (1024 * 1024)
        return False, "", "", f"File too large ({mb:.1f} MB). Max is 5 MB."
    try:
        with open(filepath, "rb") as f:
            data = base64.b64encode(f.read()).decode("ascii")
        filename = os.path.basename(filepath)
        return True, filename, data, ""
    except OSError as e:
        return False, "", "", str(e)


def decode_and_save_file(filename: str, encoded_data: str, save_dir: str) -> tuple[bool, str]:
    """
    Decode base64 file data and save to `save_dir`.
    Returns (success, saved_filepath_or_error).
    """
    os.makedirs(save_dir, exist_ok=True)
    save_path = os.path.join(save_dir, filename)
    # Avoid overwriting: add suffix if needed
    base, ext = os.path.splitext(save_path)
    counter = 1
    while os.path.exists(save_path):
        save_path = f"{base}_{counter}{ext}"
        counter += 1
    try:
        with open(save_path, "wb") as f:
            f.write(base64.b64decode(encoded_data))
        return True, save_path
    except Exception as e:
        return False, str(e)


# ──────────────────────────────────────────────
# Sound notifications (cross-platform beep)
# ──────────────────────────────────────────────

def play_notification_sound():
    """
    Play a short notification beep in a background thread.
    Uses winsound on Windows, afplay on macOS, paplay/aplay on Linux.
    Silently ignores errors so the app never crashes due to sound.
    """
    def _beep():
        try:
            if sys.platform == "win32":
                import winsound
                winsound.MessageBeep(winsound.MB_OK)
            elif sys.platform == "darwin":
                os.system("afplay /System/Library/Sounds/Pop.aiff &")
            else:
                # Try common Linux audio tools
                for cmd in ["paplay /usr/share/sounds/freedesktop/stereo/message.oga",
                            "aplay /usr/share/sounds/alsa/Front_Center.wav"]:
                    if os.system(cmd + " 2>/dev/null") == 0:
                        break
        except Exception:
            pass

    threading.Thread(target=_beep, daemon=True).start()


# ──────────────────────────────────────────────
# LAN IP detection (for display in GUI)
# ──────────────────────────────────────────────

import socket as _socket


def get_local_ip() -> str:
    """Return the machine's LAN IP address."""
    try:
        s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"
