"""
LAN Chat Server
================
Central TCP server that manages all client connections.
Handles multiple clients via threading, broadcasts messages,
and notifies users when someone joins or leaves.

Usage:
    python server.py [--host 0.0.0.0] [--port 5555]
"""

import socket
import threading
import json
import datetime
import argparse
import sys
import logging
import os

# ──────────────────────────────────────────────
# Logging setup
# ──────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("LAN-Chat-Server")


# ──────────────────────────────────────────────
# Constants
# ──────────────────────────────────────────────
DEFAULT_HOST = "0.0.0.0"   # Listen on all network interfaces
DEFAULT_PORT = 5555
BUFFER_SIZE  = 8192         # Bytes per recv call
MAX_CLIENTS  = 50


# ──────────────────────────────────────────────
# ChatServer class
# ──────────────────────────────────────────────
class ChatServer:
    """
    TCP Chat Server using sockets + threading.

    Architecture:
      • One main thread accepts new connections.
      • Each connected client gets its own daemon thread
        running `handle_client()`.
      • A shared dict `self.clients` maps socket → username.
      • A `threading.Lock` prevents race conditions when
        modifying the shared state.
    """

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        self.host = host
        self.port = port

        # socket → username mapping
        self.clients: dict[socket.socket, str] = {}

        # Protects shared `clients` dict from concurrent access
        self.lock = threading.Lock()

        # Server socket (TCP, IPv4)
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # Allow quick restart without "Address already in use" error
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        self.running = False

    # ── helpers ────────────────────────────────

    def _build_packet(self, msg_type: str, **kwargs) -> bytes:
        """
        Serialise a message dict to UTF-8 JSON, terminated with newline.
        Having a newline delimiter makes framing simple on the client side.
        """
        payload = {"type": msg_type, **kwargs}
        return (json.dumps(payload) + "\n").encode("utf-8")

    def _timestamp(self) -> str:
        return datetime.datetime.now().strftime("%H:%M:%S")

    def _username_list(self) -> list[str]:
        with self.lock:
            return list(self.clients.values())

    # ── broadcasting ───────────────────────────

    def broadcast(self, packet: bytes, exclude: socket.socket | None = None):
        """
        Send `packet` to every connected client except `exclude`.
        Silently drop dead sockets – they will be cleaned up by
        their own `handle_client` thread.
        """
        with self.lock:
            dead = []
            for sock in self.clients:
                if sock is exclude:
                    continue
                try:
                    sock.sendall(packet)
                except (OSError, BrokenPipeError):
                    dead.append(sock)
            for sock in dead:
                del self.clients[sock]

    def send_to(self, target_socket: socket.socket, packet: bytes):
        """Send a packet to a single client."""
        try:
            target_socket.sendall(packet)
        except OSError:
            pass

    # ── per-client thread ──────────────────────

    def handle_client(self, client_sock: socket.socket, addr: tuple):
        """
        Runs in its own thread for each connected client.
        Reads newline-delimited JSON messages and reacts accordingly.
        """
        username = None
        buffer   = ""

        try:
            while True:
                # Receive raw bytes; may contain multiple or partial messages
                data = client_sock.recv(BUFFER_SIZE)
                if not data:
                    break  # Client closed connection cleanly

                # Append to rolling buffer and split on newline
                buffer += data.decode("utf-8", errors="replace")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue

                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        log.warning("Bad JSON from %s: %s", addr, line[:80])
                        continue

                    msg_type = msg.get("type", "")

                    # ── JOIN ──────────────────────────────────
                    if msg_type == "join":
                        username = msg.get("username", f"User_{addr[1]}")
                        with self.lock:
                            self.clients[client_sock] = username
                        log.info("%s joined as '%s'", addr, username)

                        # Greet the new user with the current user list
                        welcome = self._build_packet(
                            "system",
                            message=f"Welcome to LAN Chat, {username}! 👋",
                            timestamp=self._timestamp(),
                            users=self._username_list(),
                        )
                        self.send_to(client_sock, welcome)

                        # Announce to everyone else
                        announcement = self._build_packet(
                            "system",
                            message=f"🟢 {username} has joined the chat.",
                            timestamp=self._timestamp(),
                            users=self._username_list(),
                        )
                        self.broadcast(announcement, exclude=client_sock)

                    # ── CHAT ──────────────────────────────────
                    elif msg_type == "chat":
                        text = msg.get("message", "").strip()
                        if not text or not username:
                            continue

                        log.info("[%s] %s", username, text)
                        packet = self._build_packet(
                            "chat",
                            username=username,
                            message=text,
                            timestamp=self._timestamp(),
                        )
                        # Send to ALL clients including sender
                        # (client echoes its own msg, but server-confirmed
                        #  delivery is cleaner for history saving)
                        self.broadcast(packet)

                    # ── PRIVATE MESSAGE ───────────────────────
                    elif msg_type == "private":
                        target_name = msg.get("to", "")
                        text        = msg.get("message", "").strip()
                        if not text or not username:
                            continue

                        # Find target socket
                        target_sock = None
                        with self.lock:
                            for s, u in self.clients.items():
                                if u == target_name:
                                    target_sock = s
                                    break

                        if target_sock:
                            pkt = self._build_packet(
                                "private",
                                username=username,
                                to=target_name,
                                message=text,
                                timestamp=self._timestamp(),
                            )
                            self.send_to(target_sock, pkt)
                            # Echo back to sender
                            self.send_to(client_sock, pkt)
                        else:
                            err = self._build_packet(
                                "system",
                                message=f"⚠ '{target_name}' is not online.",
                                timestamp=self._timestamp(),
                                users=self._username_list(),
                            )
                            self.send_to(client_sock, err)

                    # ── TYPING INDICATOR ──────────────────────
                    elif msg_type == "typing":
                        if not username:
                            continue
                        pkt = self._build_packet(
                            "typing",
                            username=username,
                            is_typing=msg.get("is_typing", False),
                        )
                        self.broadcast(pkt, exclude=client_sock)

                    # ── FILE TRANSFER ─────────────────────────
                    elif msg_type == "file":
                        if not username:
                            continue
                        pkt = self._build_packet(
                            "file",
                            username=username,
                            filename=msg.get("filename", "file"),
                            filedata=msg.get("filedata", ""),
                            timestamp=self._timestamp(),
                        )
                        self.broadcast(pkt, exclude=client_sock)

        except (ConnectionResetError, OSError) as e:
            log.warning("Client %s dropped: %s", addr, e)
        finally:
            # Cleanup on disconnect
            with self.lock:
                self.clients.pop(client_sock, None)
            client_sock.close()

            if username:
                log.info("'%s' left the chat.", username)
                departure = self._build_packet(
                    "system",
                    message=f"🔴 {username} has left the chat.",
                    timestamp=self._timestamp(),
                    users=self._username_list(),
                )
                self.broadcast(departure)

    # ── main accept loop ───────────────────────

    def start(self):
        """Bind socket, start listening, and accept connections forever."""
        try:
            self.server_socket.bind((self.host, self.port))
        except OSError as e:
            log.error("Cannot bind to %s:%s – %s", self.host, self.port, e)
            sys.exit(1)

        self.server_socket.listen(MAX_CLIENTS)
        self.running = True

        # Print server info including LAN IP
        lan_ip = self._get_lan_ip()
        print("=" * 55)
        print("  🚀 LAN Chat Server Started")
        print(f"  📡 LAN IP   : {lan_ip}")
        print(f"  🔌 Port     : {self.port}")
        print(f"  👥 Max users: {MAX_CLIENTS}")
        print("  Press Ctrl+C to stop.")
        print("=" * 55)

        try:
            while self.running:
                try:
                    client_sock, addr = self.server_socket.accept()
                except OSError:
                    break  # Server socket closed

                log.info("New connection from %s", addr)
                # Spawn a daemon thread so it doesn't block server shutdown
                t = threading.Thread(
                    target=self.handle_client,
                    args=(client_sock, addr),
                    daemon=True,
                )
                t.start()

        except KeyboardInterrupt:
            log.info("Shutting down server…")
        finally:
            self.stop()

    def stop(self):
        """Gracefully shut down the server."""
        self.running = False
        # Notify all clients
        goodbye = self._build_packet(
            "system",
            message="⚠ Server is shutting down. Goodbye!",
            timestamp=self._timestamp(),
            users=[],
        )
        self.broadcast(goodbye)
        with self.lock:
            for sock in list(self.clients.keys()):
                sock.close()
            self.clients.clear()
        self.server_socket.close()
        log.info("Server stopped.")

    def _get_lan_ip(self) -> str:
        """Return the machine's LAN IP address."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"


# ──────────────────────────────────────────────
# Entry point
# ──────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LAN Chat Server")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Bind address")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Port number")
    args = parser.parse_args()

    server = ChatServer(host=args.host, port=args.port)
    server.start()
