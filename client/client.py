"""
client.py – Networking layer for LAN Chat Client
=================================================
Handles TCP socket connection to the server, sending messages,
and receiving messages in a dedicated background thread.

All GUI updates are routed through a thread-safe callback queue
so tkinter is always touched from the main thread.
"""

import socket
import threading
import json
import queue
import time
import logging

from utils import (
    validate_host, validate_port, validate_username,
    expand_emojis, encode_file, save_message,
    play_notification_sound, now_timestamp,
)

log = logging.getLogger("LAN-Chat-Client")

BUFFER_SIZE = 8192
RECONNECT_DELAY = 3   # seconds between reconnect attempts


class ChatClient:
    """
    Manages the TCP connection to the LAN Chat Server.

    Thread model:
        • Main thread  – runs tkinter GUI
        • recv_thread  – daemon thread that reads from the socket
          and posts events into `event_queue`
        • The GUI polls `event_queue` every ~100 ms via `after()`

    Protocol:
        Newline-delimited JSON packets (UTF-8).
        Each packet has a "type" field:
            "join"    – sent once on connect to register username
            "chat"    – broadcast chat message
            "private" – direct message to one user
            "typing"  – typing indicator pulse
            "file"    – base64-encoded file transfer
        Server replies use the same types plus:
            "system"  – server announcements (join/leave/etc.)
    """

    def __init__(self, event_queue: queue.Queue):
        """
        Parameters
        ----------
        event_queue : queue.Queue
            Thread-safe queue shared with the GUI.
            Events are dicts: {"event": str, ...}
        """
        self.event_queue = event_queue

        self.sock: socket.socket | None = None
        self.username: str = ""
        self.connected: bool = False
        self._recv_thread: threading.Thread | None = None
        self._buffer: str = ""   # Accumulates partial JSON lines

    # ── Connection management ──────────────────────────────────

    def connect(self, host: str, port: int, username: str) -> tuple[bool, str]:
        """
        Connect to the server and register the username.
        Called from the GUI thread; blocks briefly.

        Returns (success: bool, error_message: str).
        """
        # Validate inputs
        ok, err = validate_host(host)
        if not ok:
            return False, err
        ok, err, port = validate_port(str(port))
        if not ok:
            return False, err
        ok, err = validate_username(username)
        if not ok:
            return False, err

        try:
            self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            # 5-second connection timeout
            self.sock.settimeout(5)
            self.sock.connect((host, port))
            # Switch to blocking mode after connect
            self.sock.settimeout(None)

            self.username = username
            self.connected = True

            # Send JOIN packet
            self._send_packet("join", username=username)

            # Start background receive thread
            self._recv_thread = threading.Thread(
                target=self._receive_loop,
                daemon=True,
                name="recv-thread",
            )
            self._recv_thread.start()

            log.info("Connected to %s:%s as '%s'", host, port, username)
            return True, ""

        except socket.timeout:
            return False, f"Connection timed out. Is the server running at {host}:{port}?"
        except ConnectionRefusedError:
            return False, f"Connection refused. Check server IP ({host}) and port ({port})."
        except OSError as e:
            return False, f"Network error: {e}"

    def disconnect(self):
        """Gracefully close the socket."""
        self.connected = False
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        log.info("Disconnected.")

    # ── Sending helpers ────────────────────────────────────────

    def _send_packet(self, msg_type: str, **kwargs):
        """
        Serialise and send a newline-terminated JSON packet.
        Thread-safe (called from both GUI and recv threads).
        """
        if not self.sock:
            return
        payload = json.dumps({"type": msg_type, **kwargs}) + "\n"
        try:
            self.sock.sendall(payload.encode("utf-8"))
        except OSError as e:
            log.warning("Send failed: %s", e)
            self._handle_disconnect()

    def send_message(self, text: str):
        """Send a broadcast chat message (expands emoji shortcodes first)."""
        text = expand_emojis(text.strip())
        if not text:
            return
        self._send_packet("chat", message=text)

    def send_private(self, target_username: str, text: str):
        """Send a private message to a specific user."""
        text = expand_emojis(text.strip())
        if not text:
            return
        self._send_packet("private", to=target_username, message=text)

    def send_typing(self, is_typing: bool):
        """Broadcast a typing-indicator pulse."""
        self._send_packet("typing", is_typing=is_typing)

    def send_file(self, filepath: str) -> tuple[bool, str]:
        """
        Base64-encode a file and send it to all users.
        Returns (success, error_message).
        """
        ok, filename, filedata, err = encode_file(filepath)
        if not ok:
            return False, err
        self._send_packet("file", filename=filename, filedata=filedata)
        return True, ""

    # ── Receive loop (background thread) ──────────────────────

    def _receive_loop(self):
        """
        Runs forever in a daemon thread.
        Reads bytes from the server socket, accumulates them in a buffer,
        and splits on newlines to extract complete JSON messages.
        Each complete message is placed on `event_queue` for the GUI.
        """
        while self.connected and self.sock:
            try:
                data = self.sock.recv(BUFFER_SIZE)
                if not data:
                    # Server closed the connection
                    self._handle_disconnect()
                    break

                self._buffer += data.decode("utf-8", errors="replace")

                # Process all complete lines
                while "\n" in self._buffer:
                    line, self._buffer = self._buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    self._process_message(line)

            except OSError:
                if self.connected:
                    self._handle_disconnect()
                break

    def _process_message(self, raw: str):
        """Parse a JSON line and push an event onto the queue."""
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            log.warning("Bad JSON received: %s", raw[:80])
            return

        msg_type = msg.get("type", "")

        # Play sound for incoming chat / private (not for our own echo)
        if msg_type in ("chat", "private"):
            sender = msg.get("username", "")
            if sender and sender != self.username:
                play_notification_sound()
            # Save to local chat history
            save_message(msg)

        # Push to GUI queue
        self.event_queue.put(msg)

    def _handle_disconnect(self):
        """Called when the server closes the connection unexpectedly."""
        if not self.connected:
            return
        self.connected = False
        log.warning("Lost connection to server.")
        self.event_queue.put({
            "type": "system",
            "message": "⚠ Lost connection to server.",
            "timestamp": now_timestamp(),
            "users": [],
            "disconnected": True,
        })
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
