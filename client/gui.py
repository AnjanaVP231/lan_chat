"""
gui.py – Modern Dark-Theme Tkinter GUI for LAN Chat Client
============================================================
Builds the complete chat interface:
  • Login panel  (username / server IP / port)
  • Chat panel   (message area, online users sidebar, input bar)
  • Typing indicator banner
  • Private-message dialog
  • File-send dialog
  • Emoji picker popup

All server events arrive via a thread-safe Queue that the GUI
polls every 100 ms using tkinter's `after()` mechanism.
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import queue
import os
import sys
import threading
import time
import webbrowser

# Ensure the client/ directory is on sys.path when run directly
sys.path.insert(0, os.path.dirname(__file__))

from client import ChatClient
from utils import (
    validate_host, validate_port, validate_username,
    emoji_shortcodes, get_local_ip,
    decode_and_save_file, now_timestamp,
    EMOJI_MAP,
)

# ═══════════════════════════════════════════════════════════════
# COLOUR PALETTE  (dark-mode messenger)
# ═══════════════════════════════════════════════════════════════
C = {
    "bg_dark"    : "#0f1117",   # window background
    "bg_mid"     : "#1a1d27",   # panels / frames
    "bg_light"   : "#22263a",   # input fields, cards
    "accent"     : "#5b6af0",   # primary accent (indigo)
    "accent_h"   : "#7b8af8",   # hover state
    "accent_d"   : "#3b4ad0",   # pressed state
    "online"     : "#3dd68c",   # green dot
    "offline"    : "#ff5c72",   # red dot
    "warning"    : "#ffc14d",   # amber
    "text_main"  : "#e8eaf6",   # main text
    "text_dim"   : "#6b7280",   # dimmed / timestamps
    "text_system": "#a78bfa",   # system messages (purple)
    "bubble_own" : "#2d3470",   # own message bubble
    "bubble_other": "#1e2235",  # other's bubble
    "bubble_pm"  : "#2a1a3a",   # private message bubble
    "sep"        : "#2a2d3e",   # separator lines
    "scrollbar"  : "#2a2d3e",
    "typing_bg"  : "#1a1d27",
}

FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "Helvetica"

# ═══════════════════════════════════════════════════════════════
# Helper – rounded-rectangle canvas button (pure tkinter)
# ═══════════════════════════════════════════════════════════════

def round_rect(canvas, x1, y1, x2, y2, r=15, **kwargs):
    """Draw a rounded rectangle on a Canvas widget."""
    pts = [
        x1+r, y1,
        x2-r, y1, x2, y1, x2, y1+r,
        x2, y2-r, x2, y2, x2-r, y2,
        x1+r, y2, x1, y2, x1, y2-r,
        x1, y1+r, x1, y1, x1+r, y1,
    ]
    return canvas.create_polygon(pts, smooth=True, **kwargs)


# ═══════════════════════════════════════════════════════════════
# EmojiPicker popup
# ═══════════════════════════════════════════════════════════════

class EmojiPicker(tk.Toplevel):
    """Small popup window showing emoji shortcodes as clickable buttons."""

    def __init__(self, parent, insert_callback):
        super().__init__(parent)
        self.insert_callback = insert_callback
        self.configure(bg=C["bg_mid"])
        self.title("Emoji Picker")
        self.resizable(False, False)
        self.overrideredirect(True)   # borderless
        self.wm_attributes("-topmost", True)

        cols = 5
        for i, (code, emoji) in enumerate(EMOJI_MAP.items()):
            btn = tk.Button(
                self, text=emoji, font=(FONT_FAMILY, 16),
                bg=C["bg_light"], fg=C["text_main"],
                activebackground=C["accent"], relief="flat",
                cursor="hand2", width=3,
                command=lambda c=code: self._pick(c),
            )
            btn.grid(row=i // cols, column=i % cols, padx=2, pady=2)

        # Close on focus loss
        self.bind("<FocusOut>", lambda e: self.destroy())
        self.focus_set()

    def _pick(self, code):
        self.insert_callback(code + " ")
        self.destroy()


# ═══════════════════════════════════════════════════════════════
# PrivateMessageDialog
# ═══════════════════════════════════════════════════════════════

class PrivateMessageDialog(tk.Toplevel):
    """Modal dialog to compose a private message to a selected user."""

    def __init__(self, parent, users: list[str], send_callback, prefill: str = ""):
        super().__init__(parent)
        self.send_callback = send_callback
        self.configure(bg=C["bg_mid"])
        self.title("Private Message")
        self.resizable(False, False)
        self.grab_set()

        pad = {"padx": 16, "pady": 8}

        tk.Label(self, text="Send Private Message",
                 font=(FONT_FAMILY, 13, "bold"),
                 bg=C["bg_mid"], fg=C["text_main"]).pack(**pad)

        # Target user dropdown
        tk.Label(self, text="To:", bg=C["bg_mid"],
                 fg=C["text_dim"], font=(FONT_FAMILY, 10)).pack(anchor="w", padx=16)
        self.target_var = tk.StringVar(value=prefill if prefill else (users[0] if users else ""))
        combo = ttk.Combobox(self, textvariable=self.target_var,
                             values=users, state="readonly", width=28)
        combo.pack(**pad)

        # Message entry
        tk.Label(self, text="Message:", bg=C["bg_mid"],
                 fg=C["text_dim"], font=(FONT_FAMILY, 10)).pack(anchor="w", padx=16)
        self.msg_entry = tk.Entry(self, bg=C["bg_light"], fg=C["text_main"],
                                  insertbackground=C["text_main"],
                                  font=(FONT_FAMILY, 11), width=35,
                                  relief="flat")
        self.msg_entry.pack(**pad, ipady=6)
        self.msg_entry.bind("<Return>", lambda e: self._send())
        self.msg_entry.focus_set()

        # Buttons
        btn_frame = tk.Frame(self, bg=C["bg_mid"])
        btn_frame.pack(pady=(0, 12))
        tk.Button(btn_frame, text="Send 📨", command=self._send,
                  bg=C["accent"], fg="white", font=(FONT_FAMILY, 10, "bold"),
                  relief="flat", padx=14, pady=6, cursor="hand2").pack(side="left", padx=6)
        tk.Button(btn_frame, text="Cancel", command=self.destroy,
                  bg=C["bg_light"], fg=C["text_dim"], font=(FONT_FAMILY, 10),
                  relief="flat", padx=14, pady=6, cursor="hand2").pack(side="left", padx=6)

    def _send(self):
        target  = self.target_var.get().strip()
        message = self.msg_entry.get().strip()
        if not target or not message:
            messagebox.showwarning("Missing Info", "Please fill both fields.", parent=self)
            return
        self.send_callback(target, message)
        self.destroy()


# ═══════════════════════════════════════════════════════════════
# LoginFrame  (shown before connecting)
# ═══════════════════════════════════════════════════════════════

class LoginFrame(tk.Frame):
    """
    Splash/login screen:
      ┌──────────────────────────────┐
      │       🚀 LAN Chat           │
      │  Username: [___________]    │
      │  Server:   [___________]    │
      │  Port:     [___________]    │
      │       [ Connect ]           │
      │  Your LAN IP: 192.168.x.x   │
      └──────────────────────────────┘
    """

    def __init__(self, master, connect_callback):
        super().__init__(master, bg=C["bg_dark"])
        self.connect_callback = connect_callback
        self._build()

    def _build(self):
        # ── Card frame ──
        card = tk.Frame(self, bg=C["bg_mid"], padx=40, pady=36)
        card.place(relx=0.5, rely=0.5, anchor="center")

        # Title
        tk.Label(card, text="🚀 LAN Chat",
                 font=(FONT_FAMILY, 22, "bold"),
                 bg=C["bg_mid"], fg=C["accent"]).pack(pady=(0, 4))
        tk.Label(card, text="Real-time LAN Messenger",
                 font=(FONT_FAMILY, 10),
                 bg=C["bg_mid"], fg=C["text_dim"]).pack(pady=(0, 20))

        # Helper to make labelled entry rows
        def labeled_entry(label, default="", show=""):
            row = tk.Frame(card, bg=C["bg_mid"])
            row.pack(fill="x", pady=5)
            tk.Label(row, text=label, width=10, anchor="w",
                     bg=C["bg_mid"], fg=C["text_dim"],
                     font=(FONT_FAMILY, 10)).pack(side="left")
            e = tk.Entry(row, bg=C["bg_light"], fg=C["text_main"],
                         insertbackground=C["text_main"],
                         font=(FONT_FAMILY, 11), relief="flat",
                         show=show, width=22)
            e.insert(0, default)
            e.pack(side="left", ipady=7, padx=(0, 4))
            return e

        self.username_entry = labeled_entry("Username:", "")
        self.server_entry   = labeled_entry("Server IP:", "127.0.0.1")
        self.port_entry     = labeled_entry("Port:", "5555")

        # Status label
        self.status_label = tk.Label(card, text="", font=(FONT_FAMILY, 9),
                                     bg=C["bg_mid"], fg=C["offline"], wraplength=280)
        self.status_label.pack(pady=(8, 4))

        # Connect button
        self.connect_btn = tk.Button(
            card, text="Connect  →",
            font=(FONT_FAMILY, 11, "bold"),
            bg=C["accent"], fg="white", activebackground=C["accent_h"],
            relief="flat", cursor="hand2", padx=20, pady=10,
            command=self._on_connect,
        )
        self.connect_btn.pack(pady=(10, 4))
        self._bind_hover(self.connect_btn, C["accent"], C["accent_h"])

        # Bind Enter key to connect
        for e in (self.username_entry, self.server_entry, self.port_entry):
            e.bind("<Return>", lambda ev: self._on_connect())

        # LAN IP hint
        ip = get_local_ip()
        tk.Label(card, text=f"Your LAN IP: {ip}",
                 font=(FONT_FAMILY, 9), bg=C["bg_mid"],
                 fg=C["text_dim"]).pack(pady=(12, 0))

    def _bind_hover(self, widget, normal, hover):
        widget.bind("<Enter>", lambda e: widget.config(bg=hover))
        widget.bind("<Leave>", lambda e: widget.config(bg=normal))

    def _on_connect(self):
        self.connect_btn.config(state="disabled", text="Connecting…")
        self.status_label.config(text="", fg=C["text_dim"])
        username = self.username_entry.get().strip()
        server   = self.server_entry.get().strip()
        port_str = self.port_entry.get().strip()
        self.connect_callback(username, server, port_str)

    def show_error(self, msg: str):
        self.status_label.config(text=f"✗  {msg}", fg=C["offline"])
        self.connect_btn.config(state="normal", text="Connect  →")


# ═══════════════════════════════════════════════════════════════
# ChatFrame  (main chat UI after connecting)
# ═══════════════════════════════════════════════════════════════

class ChatFrame(tk.Frame):
    """
    Main chat screen layout:
    ┌──────────────────────────────────────────────┐
    │  Header bar (app name, status, disconnect)   │
    ├────────────────────────────┬─────────────────┤
    │                            │  Online Users   │
    │    Chat message area       │  ───────────    │
    │                            │  • Alice        │
    │                            │  • Bob          │
    ├────────────────────────────┴─────────────────┤
    │  Typing indicator                             │
    ├───────────────────────────────────────────────┤
    │  [😊] [📎]  [Message input…]      [Send]     │
    └───────────────────────────────────────────────┘
    """

    TYPING_TIMEOUT = 3   # seconds before clearing typing indicator

    def __init__(self, master, client: ChatClient, disconnect_callback):
        super().__init__(master, bg=C["bg_dark"])
        self.client = client
        self.disconnect_callback = disconnect_callback
        self._typing_timers: dict[str, str] = {}   # username → timer id
        self._currently_typing: set[str] = set()
        self._is_typing_sent = False
        self._last_type_time = 0.0
        self._file_save_dir = os.path.join(
            os.path.dirname(__file__), "..", "assets", "received_files"
        )
        self._build()

    # ── Layout construction ─────────────────────────────────

    def _build(self):
        self._build_header()
        self._build_body()
        self._build_typing_bar()
        self._build_input_bar()

    def _build_header(self):
        header = tk.Frame(self, bg=C["bg_mid"], height=54)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)

        # Left: app name
        tk.Label(header, text="💬 LAN Chat",
                 font=(FONT_FAMILY, 14, "bold"),
                 bg=C["bg_mid"], fg=C["text_main"]).pack(side="left", padx=16)

        # Right: status + disconnect button
        right = tk.Frame(header, bg=C["bg_mid"])
        right.pack(side="right", padx=14)

        self.status_dot = tk.Label(right, text="●",
                                   font=(FONT_FAMILY, 14),
                                   bg=C["bg_mid"], fg=C["online"])
        self.status_dot.pack(side="left")

        self.status_lbl = tk.Label(right, text="Connected",
                                   font=(FONT_FAMILY, 9),
                                   bg=C["bg_mid"], fg=C["text_dim"])
        self.status_lbl.pack(side="left", padx=(4, 14))

        disc_btn = tk.Button(right, text="Disconnect",
                             font=(FONT_FAMILY, 9), relief="flat",
                             bg=C["bg_light"], fg=C["offline"],
                             activebackground=C["offline"],
                             activeforeground="white",
                             cursor="hand2", padx=10, pady=4,
                             command=self.disconnect_callback)
        disc_btn.pack(side="left")

    def _build_body(self):
        """Two-column layout: chat area (left) + users panel (right)."""
        body = tk.Frame(self, bg=C["bg_dark"])
        body.pack(fill="both", expand=True)

        # ── Chat area ──────────────────────────────────────────
        chat_frame = tk.Frame(body, bg=C["bg_dark"])
        chat_frame.pack(side="left", fill="both", expand=True)

        # Scrollable text widget for messages
        self.chat_text = tk.Text(
            chat_frame,
            bg=C["bg_dark"], fg=C["text_main"],
            font=(FONT_FAMILY, 11),
            wrap="word", state="disabled",
            relief="flat", padx=12, pady=8,
            cursor="arrow",
            selectbackground=C["accent"],
        )
        self.chat_text.pack(side="left", fill="both", expand=True)

        scrollbar = tk.Scrollbar(chat_frame, command=self.chat_text.yview,
                                 bg=C["scrollbar"], troughcolor=C["bg_mid"],
                                 highlightthickness=0, relief="flat")
        scrollbar.pack(side="right", fill="y")
        self.chat_text.config(yscrollcommand=scrollbar.set)

        # Define text tags for visual styling
        self._configure_tags()

        # ── Online users sidebar ───────────────────────────────
        sidebar = tk.Frame(body, bg=C["bg_mid"], width=180)
        sidebar.pack(side="right", fill="y")
        sidebar.pack_propagate(False)

        tk.Label(sidebar, text="Online Users",
                 font=(FONT_FAMILY, 10, "bold"),
                 bg=C["bg_mid"], fg=C["text_dim"],
                 anchor="w").pack(fill="x", padx=12, pady=(14, 4))

        sep = tk.Frame(sidebar, bg=C["sep"], height=1)
        sep.pack(fill="x", padx=8, pady=(0, 8))

        self.users_frame = tk.Frame(sidebar, bg=C["bg_mid"])
        self.users_frame.pack(fill="both", expand=True, padx=8)

        self.user_count_lbl = tk.Label(sidebar, text="0 online",
                                       font=(FONT_FAMILY, 8),
                                       bg=C["bg_mid"], fg=C["text_dim"])
        self.user_count_lbl.pack(pady=(0, 10))

    def _build_typing_bar(self):
        self.typing_bar = tk.Frame(self, bg=C["typing_bg"], height=24)
        self.typing_bar.pack(fill="x")
        self.typing_bar.pack_propagate(False)

        self.typing_lbl = tk.Label(self.typing_bar, text="",
                                   font=(FONT_FAMILY, 9, "italic"),
                                   bg=C["typing_bg"], fg=C["text_dim"],
                                   anchor="w")
        self.typing_lbl.pack(side="left", padx=14)

    def _build_input_bar(self):
        bar = tk.Frame(self, bg=C["bg_mid"], pady=10)
        bar.pack(fill="x", side="bottom")

        # ── Emoji button ───────────────────────────────────────
        emoji_btn = tk.Button(
            bar, text="😊", font=(FONT_FAMILY, 16),
            bg=C["bg_mid"], fg=C["text_main"],
            activebackground=C["bg_light"],
            relief="flat", cursor="hand2",
            command=self._open_emoji_picker,
        )
        emoji_btn.pack(side="left", padx=(12, 4))

        # ── File send button ───────────────────────────────────
        file_btn = tk.Button(
            bar, text="📎", font=(FONT_FAMILY, 16),
            bg=C["bg_mid"], fg=C["text_main"],
            activebackground=C["bg_light"],
            relief="flat", cursor="hand2",
            command=self._send_file,
        )
        file_btn.pack(side="left", padx=(0, 8))

        # ── Message entry ──────────────────────────────────────
        self.msg_entry = tk.Entry(
            bar, bg=C["bg_light"], fg=C["text_main"],
            insertbackground=C["text_main"],
            font=(FONT_FAMILY, 12), relief="flat",
        )
        self.msg_entry.pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        self.msg_entry.bind("<Return>", lambda e: self._send_message())
        self.msg_entry.bind("<KeyPress>", self._on_keypress)
        self.msg_entry.bind("<FocusIn>", lambda e: self._stop_typing())

        # ── Private-message button ─────────────────────────────
        pm_btn = tk.Button(
            bar, text="✉ DM", font=(FONT_FAMILY, 10),
            bg=C["bg_light"], fg=C["text_dim"],
            activebackground=C["accent"],
            relief="flat", cursor="hand2", padx=10, pady=8,
            command=self._open_pm_dialog,
        )
        pm_btn.pack(side="left", padx=(0, 8))

        # ── Send button ────────────────────────────────────────
        self.send_btn = tk.Button(
            bar, text="Send →",
            font=(FONT_FAMILY, 11, "bold"),
            bg=C["accent"], fg="white",
            activebackground=C["accent_h"],
            relief="flat", cursor="hand2",
            padx=18, pady=8,
            command=self._send_message,
        )
        self.send_btn.pack(side="left", padx=(0, 12))

    def _configure_tags(self):
        """Set up Text widget tags for different message styles."""
        t = self.chat_text

        t.tag_configure("timestamp",
                        foreground=C["text_dim"],
                        font=(FONT_FAMILY, 8))
        t.tag_configure("username_own",
                        foreground=C["accent_h"],
                        font=(FONT_FAMILY, 10, "bold"))
        t.tag_configure("username_other",
                        foreground=C["online"],
                        font=(FONT_FAMILY, 10, "bold"))
        t.tag_configure("username_pm",
                        foreground=C["warning"],
                        font=(FONT_FAMILY, 10, "bold"))
        t.tag_configure("msg_own",
                        foreground=C["text_main"],
                        lmargin1=20, lmargin2=20)
        t.tag_configure("msg_other",
                        foreground=C["text_main"],
                        lmargin1=20, lmargin2=20)
        t.tag_configure("msg_pm",
                        foreground=C["warning"],
                        lmargin1=20, lmargin2=20,
                        font=(FONT_FAMILY, 11, "italic"))
        t.tag_configure("system",
                        foreground=C["text_system"],
                        font=(FONT_FAMILY, 10, "italic"),
                        justify="center")
        t.tag_configure("file_link",
                        foreground=C["accent_h"],
                        underline=True,
                        font=(FONT_FAMILY, 10))

    # ── Public methods (called by App) ──────────────────────────

    def append_chat(self, msg: dict):
        """Insert a message dict into the chat area (called from main thread)."""
        msg_type = msg.get("type", "")
        ts       = msg.get("timestamp", now_timestamp())
        text     = msg.get("message", "")
        username = msg.get("username", "")

        self.chat_text.config(state="normal")

        if msg_type == "system":
            self.chat_text.insert("end", f"\n  {ts}  {text}\n", "system")

        elif msg_type == "chat":
            is_own = (username == self.client.username)
            name_tag = "username_own" if is_own else "username_other"
            msg_tag  = "msg_own"     if is_own else "msg_other"
            self.chat_text.insert("end", f"\n")
            self.chat_text.insert("end", f"[{ts}] ", "timestamp")
            self.chat_text.insert("end", f"{username}: ", name_tag)
            self.chat_text.insert("end", f"{text}\n", msg_tag)

        elif msg_type == "private":
            to       = msg.get("to", "")
            is_own   = (username == self.client.username)
            who      = f"You → {to}" if is_own else f"🔒 {username} (private)"
            self.chat_text.insert("end", f"\n")
            self.chat_text.insert("end", f"[{ts}] ", "timestamp")
            self.chat_text.insert("end", f"{who}: ", "username_pm")
            self.chat_text.insert("end", f"{text}\n", "msg_pm")

        elif msg_type == "file":
            filename = msg.get("filename", "file")
            filedata = msg.get("filedata", "")
            sender   = msg.get("username", "Unknown")
            # Save the file
            ok, path = decode_and_save_file(filename, filedata, self._file_save_dir)
            if ok:
                self.chat_text.insert("end", f"\n")
                self.chat_text.insert("end", f"[{ts}] ", "timestamp")
                self.chat_text.insert("end", f"{sender} sent: ", "username_other")
                # Clickable file link
                link_tag = f"file_{id(path)}"
                self.chat_text.tag_configure(link_tag, foreground=C["accent_h"],
                                             underline=True, font=(FONT_FAMILY, 10))
                self.chat_text.tag_bind(link_tag, "<Button-1>",
                                        lambda e, p=path: self._open_file(p))
                self.chat_text.tag_bind(link_tag, "<Enter>",
                                        lambda e: self.chat_text.config(cursor="hand2"))
                self.chat_text.tag_bind(link_tag, "<Leave>",
                                        lambda e: self.chat_text.config(cursor="arrow"))
                self.chat_text.insert("end", f"📁 {filename}\n", link_tag)
            else:
                self.chat_text.insert("end",
                    f"\n[{ts}] ⚠ Could not save file from {sender}: {path}\n", "system")

        self.chat_text.config(state="disabled")
        self.chat_text.see("end")   # Auto-scroll

    def update_users(self, users: list[str]):
        """Refresh the online-users sidebar."""
        for widget in self.users_frame.winfo_children():
            widget.destroy()

        for uname in users:
            row = tk.Frame(self.users_frame, bg=C["bg_mid"])
            row.pack(fill="x", pady=2)

            tk.Label(row, text="●", fg=C["online"],
                     bg=C["bg_mid"], font=(FONT_FAMILY, 10)).pack(side="left")

            is_me = (uname == self.client.username)
            display = f"{uname} (you)" if is_me else uname
            color   = C["accent_h"] if is_me else C["text_main"]
            lbl = tk.Label(row, text=display, fg=color,
                           bg=C["bg_mid"], font=(FONT_FAMILY, 10),
                           anchor="w", cursor="hand2" if not is_me else "arrow")
            lbl.pack(side="left", padx=4, fill="x", expand=True)

            if not is_me:
                # Click to open PM dialog
                lbl.bind("<Button-1>",
                         lambda e, u=uname: self._open_pm_dialog(prefill=u))

        n = len(users)
        self.user_count_lbl.config(text=f"{n} online")

    def show_typing(self, username: str, is_typing: bool):
        """Update typing indicator for a user."""
        if is_typing:
            self._currently_typing.add(username)
        else:
            self._currently_typing.discard(username)

        if self._currently_typing:
            names = ", ".join(sorted(self._currently_typing))
            suffix = "is" if len(self._currently_typing) == 1 else "are"
            self.typing_lbl.config(text=f"✏ {names} {suffix} typing…")
        else:
            self.typing_lbl.config(text="")

    def set_status(self, connected: bool):
        """Update the header status indicator."""
        if connected:
            self.status_dot.config(fg=C["online"])
            self.status_lbl.config(text="Connected")
        else:
            self.status_dot.config(fg=C["offline"])
            self.status_lbl.config(text="Disconnected")

    # ── Internal actions ────────────────────────────────────────

    def _send_message(self):
        text = self.msg_entry.get().strip()
        if not text:
            # Shake the entry to signal empty input
            self._shake_entry()
            return
        self.client.send_message(text)
        self.msg_entry.delete(0, "end")
        self._stop_typing()

    def _shake_entry(self):
        """Quick left-right animation on the entry when user sends empty msg."""
        orig_x = self.msg_entry.winfo_x()
        for dx in (4, -4, 4, -4, 0):
            self.msg_entry.place_configure(x=orig_x + dx)
            self.msg_entry.update()
            self.msg_entry.after(30)

    def _on_keypress(self, event=None):
        """Send typing indicator on keypress (rate-limited)."""
        now = time.time()
        if now - self._last_type_time > 2:
            self.client.send_typing(True)
            self._is_typing_sent = True
            self._last_type_time = now

    def _stop_typing(self):
        """Clear our own typing indicator."""
        if self._is_typing_sent:
            self.client.send_typing(False)
            self._is_typing_sent = False

    def _open_emoji_picker(self):
        picker = EmojiPicker(self, self._insert_emoji)
        # Position near the emoji button
        picker.update_idletasks()
        x = self.winfo_rootx() + 20
        y = self.winfo_rooty() + self.winfo_height() - 200
        picker.geometry(f"+{x}+{y}")

    def _insert_emoji(self, text: str):
        self.msg_entry.insert("end", text)
        self.msg_entry.focus_set()

    def _open_pm_dialog(self, event=None, prefill: str = ""):
        users = [w.cget("text").replace(" (you)", "")
                 for row in self.users_frame.winfo_children()
                 for w in row.winfo_children()
                 if isinstance(w, tk.Label) and "●" not in w.cget("text")]
        # Filter out self
        others = [u for u in users if u != self.client.username]
        if not others:
            messagebox.showinfo("Private Message", "No other users online.", parent=self)
            return
        PrivateMessageDialog(self, others, self.client.send_private, prefill=prefill)

    def _send_file(self):
        filepath = filedialog.askopenfilename(
            title="Select a file to send",
            parent=self,
        )
        if not filepath:
            return
        ok, err = self.client.send_file(filepath)
        if not ok:
            messagebox.showerror("File Send Error", err, parent=self)

    def _open_file(self, path: str):
        """Open a received file with the default OS application."""
        try:
            if sys.platform == "win32":
                os.startfile(path)
            elif sys.platform == "darwin":
                os.system(f'open "{path}"')
            else:
                os.system(f'xdg-open "{path}"')
        except Exception as e:
            messagebox.showerror("Open File", str(e), parent=self)

    def focus_input(self):
        self.msg_entry.focus_set()


# ═══════════════════════════════════════════════════════════════
# App  (main application controller)
# ═══════════════════════════════════════════════════════════════

class App(tk.Tk):
    """
    Root window. Controls which frame is visible and
    polls the event queue to route server messages to the GUI.
    """

    POLL_INTERVAL = 100   # ms between event-queue polls

    def __init__(self):
        super().__init__()
        self.title("LAN Chat")
        self.geometry("960x640")
        self.minsize(700, 480)
        self.configure(bg=C["bg_dark"])

        # Try to set window icon
        self._set_icon()

        # Thread-safe queue shared with ChatClient
        self.event_queue: queue.Queue = queue.Queue()

        # Networking client
        self.chat_client = ChatClient(self.event_queue)

        # Frames
        self.login_frame: LoginFrame | None = None
        self.chat_frame:  ChatFrame  | None = None

        self._show_login()

        # Start polling the event queue
        self.after(self.POLL_INTERVAL, self._poll_events)

        # Intercept window close
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _set_icon(self):
        """Set window icon if an assets/icon.ico exists."""
        icon_path = os.path.join(os.path.dirname(__file__),
                                 "..", "assets", "icon.ico")
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

    # ── Frame switching ─────────────────────────────────────────

    def _show_login(self):
        if self.chat_frame:
            self.chat_frame.pack_forget()
        self.login_frame = LoginFrame(self, self._on_connect_request)
        self.login_frame.pack(fill="both", expand=True)

    def _show_chat(self):
        if self.login_frame:
            self.login_frame.pack_forget()
        self.chat_frame = ChatFrame(self, self.chat_client, self._on_disconnect)
        self.chat_frame.pack(fill="both", expand=True)
        self.chat_frame.focus_input()

    # ── Connection flow ─────────────────────────────────────────

    def _on_connect_request(self, username: str, server: str, port_str: str):
        """
        Called by LoginFrame when user clicks Connect.
        Runs in main thread; connection itself is quick (5 s timeout).
        """
        ok, err, port = validate_port(port_str)
        if not ok:
            self.login_frame.show_error(err)
            return

        ok, err = self.chat_client.connect(server, port, username)
        if not ok:
            self.login_frame.show_error(err)
        else:
            self._show_chat()

    def _on_disconnect(self):
        self.chat_client.disconnect()
        if self.chat_frame:
            self.chat_frame.pack_forget()
            self.chat_frame = None
        self._show_login()

    # ── Event queue polling ─────────────────────────────────────

    def _poll_events(self):
        """
        Called every POLL_INTERVAL ms by tkinter's `after()`.
        Drains all pending events from the queue and updates the GUI.
        """
        try:
            while True:
                msg = self.event_queue.get_nowait()
                self._handle_event(msg)
        except queue.Empty:
            pass
        finally:
            self.after(self.POLL_INTERVAL, self._poll_events)

    def _handle_event(self, msg: dict):
        """Route a server event to the correct GUI update."""
        if not self.chat_frame:
            return

        msg_type = msg.get("type", "")
        users    = msg.get("users", None)

        # Update user list if provided
        if users is not None:
            self.chat_frame.update_users(users)

        if msg_type in ("chat", "system", "private", "file"):
            self.chat_frame.append_chat(msg)
            # Handle server shutdown
            if msg.get("disconnected"):
                self.chat_frame.set_status(False)

        elif msg_type == "typing":
            username  = msg.get("username", "")
            is_typing = msg.get("is_typing", False)
            self.chat_frame.show_typing(username, is_typing)

    # ── Cleanup ─────────────────────────────────────────────────

    def _on_close(self):
        self.chat_client.disconnect()
        self.destroy()


# ═══════════════════════════════════════════════════════════════
# Entry point
# ═══════════════════════════════════════════════════════════════

def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
