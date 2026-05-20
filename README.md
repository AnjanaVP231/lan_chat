# LAN Chat — Python Messenger 💬

A **real-time LAN chat application** built with Python's `socket`, `threading`, and `tkinter` libraries.  
Connect any number of computers on the same WiFi / LAN network and chat instantly — no internet required.

---

## ✨ Features

| Category | Features |
|---|---|
| **Networking** | TCP sockets, UTF-8 JSON protocol, multi-client threading |
| **GUI** | Dark-theme tkinter interface, scrollable chat, online user list |
| **Messaging** | Broadcast chat, private (DM) messages, timestamps |
| **Emoji** | Shortcode expansion (`:smile:` → 😊) + emoji picker popup |
| **File Sharing** | Send any file ≤ 5 MB to all users (base64 over socket) |
| **Typing Indicator** | See who is typing in real time |
| **Sound** | OS-native notification beep on incoming messages |
| **Chat History** | Auto-saved to `assets/history/` as JSONL files |
| **Error Handling** | Connection timeout, refused, lost-connection recovery |

---

## 📁 Project Structure

```
lan_chat/
│
├── server/
│   └── server.py          # TCP server – run this first
│
├── client/
│   ├── gui.py             # tkinter GUI (entry point for clients)
│   ├── client.py          # Networking layer (socket + threading)
│   └── utils.py           # Helpers: validation, emoji, history, files
│
├── assets/
│   ├── history/           # Auto-created; JSONL chat logs per day
│   └── received_files/    # Auto-created; files received from others
│
├── README.md
└── requirements.txt
```

---

## 🚀 Quick Start

### Prerequisites

- Python **3.10+** (uses modern type hints)
- No third-party packages needed — everything is in the standard library!

### 1 — Start the Server

Run this **once** on the host machine (the one others will connect to):

```bash
cd lan_chat/server
python server.py
```

Optional arguments:
```bash
python server.py --port 5555          # custom port (default: 5555)
python server.py --host 192.168.1.x  # bind to specific interface
```

The server will print its **LAN IP address** — share this with other users.

```
═══════════════════════════════════════════════════
  🚀 LAN Chat Server Started
  📡 LAN IP   : 192.168.1.42
  🔌 Port     : 5555
  👥 Max users: 50
  Press Ctrl+C to stop.
═══════════════════════════════════════════════════
```

### 2 — Start the Client (each user)

Run on **every computer** that wants to join (including the server machine):

```bash
cd lan_chat/client
python gui.py
```

Fill in the **Login screen**:
| Field | Value |
|---|---|
| Username | Your display name (2–20 chars, letters/numbers/`_`/`-`) |
| Server IP | The LAN IP printed by the server (e.g. `192.168.1.42`) |
| Port | Same port as the server (default `5555`) |

Click **Connect →** and start chatting!

---

## 🌐 Networking Explanation

```
  Computer A (Server)               Computer B (Client)
  ┌──────────────┐                  ┌──────────────┐
  │  server.py   │◄─── TCP conn ───►│  client.py   │
  │              │                  │  gui.py      │
  │ Thread pool  │                  │ recv thread  │
  └──────────────┘                  └──────────────┘
         ▲
         │ TCP conn
         ▼
  ┌──────────────┐
  │  Computer C  │
  │  (Client)    │
  └──────────────┘
```

**Protocol**: Each message is a **newline-terminated JSON object** (UTF-8).  
Example packets:

```json
{"type": "join",    "username": "Alice"}
{"type": "chat",    "username": "Alice", "message": "Hello!", "timestamp": "14:32:05"}
{"type": "private", "username": "Alice", "to": "Bob", "message": "Hey Bob!", "timestamp": "14:32:10"}
{"type": "typing",  "username": "Alice", "is_typing": true}
{"type": "system",  "message": "🟢 Alice has joined.", "timestamp": "14:32:00", "users": ["Alice"]}
```

**Why TCP?**  
TCP guarantees ordered, reliable delivery — essential for a chat app.  
UDP would be faster but messages could arrive out of order or be lost.

---

## 💬 Emoji Shortcodes

Type these in your messages and they'll be auto-expanded:

| Code | Emoji | Code | Emoji |
|---|---|---|---|
| `:smile:` | 😊 | `:laugh:` | 😂 |
| `:heart:` | ❤️ | `:fire:` | 🔥 |
| `:thumbsup:` | 👍 | `:wave:` | 👋 |
| `:rocket:` | 🚀 | `:party:` | 🎉 |
| `:check:` | ✅ | `:star:` | ⭐ |

Or click the **😊 button** in the input bar to open the emoji picker.

---

## 📎 File Sharing

1. Click the **📎 button** in the input bar.
2. Select any file ≤ 5 MB.
3. The file is sent to **all users** and saved in `assets/received_files/`.
4. Click the **blue filename link** in chat to open the file.

---

## 📝 Chat History

Messages are automatically saved to:
```
assets/history/<room>_<YYYY-MM-DD>.jsonl
```
Each line is a JSON object representing one message.  
History is loaded the next time you open the client on the same day.

---

## ⚙️ Configuration

Edit constants at the top of each file:

| File | Constant | Default | Description |
|---|---|---|---|
| `server.py` | `DEFAULT_PORT` | `5555` | Server listen port |
| `server.py` | `MAX_CLIENTS` | `50` | Max simultaneous users |
| `client.py` | `BUFFER_SIZE` | `8192` | TCP receive buffer (bytes) |
| `utils.py` | `MAX_FILE_SIZE` | `5 MB` | Max file transfer size |

---

## 🔧 Troubleshooting

| Problem | Solution |
|---|---|
| "Connection refused" | Make sure `server.py` is running and firewall allows port 5555 |
| "Connection timed out" | Check the server IP — use the IP shown by `server.py` |
| Can't find LAN IP | Run `ipconfig` (Windows) or `ifconfig` (Linux/Mac) |
| Port already in use | Change `--port` on server and enter the new port in client |
| Firewall blocking | Add an inbound rule for TCP port 5555 in Windows Firewall |

### Windows Firewall (one-time setup)
```powershell
# Run as Administrator
netsh advfirewall firewall add rule name="LAN Chat" protocol=TCP dir=in localport=5555 action=allow
```

---

## 🏗️ Architecture Overview

```
┌─────────────────────────────────────────────────────────────┐
│                        server.py                             │
│  ChatServer                                                  │
│  ├── server_socket  (binds to 0.0.0.0:5555)                │
│  ├── clients dict   {socket: username}                       │
│  ├── threading.Lock (protects shared dict)                   │
│  └── handle_client()  ← one thread per connected client     │
│       ├── Reads newline-delimited JSON                       │
│       ├── Dispatches: join / chat / private / typing / file  │
│       └── Broadcasts via broadcast() / send_to()            │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│                      client/ package                         │
│                                                              │
│  gui.py (App / LoginFrame / ChatFrame)                       │
│  └── runs on main thread (tkinter requirement)               │
│       └── polls event_queue every 100 ms                     │
│                                                              │
│  client.py (ChatClient)                                      │
│  ├── connect() — called from GUI thread                      │
│  ├── send_*()  — called from GUI thread                      │
│  └── _receive_loop() — daemon background thread              │
│       └── posts events → event_queue → GUI                   │
│                                                              │
│  utils.py                                                    │
│  └── validate_*, expand_emojis, encode_file, save_message,   │
│      play_notification_sound, get_local_ip                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 📄 License

MIT — free to use, modify, and distribute.
