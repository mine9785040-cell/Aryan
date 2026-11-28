import websocket
import time
import threading
import os
import sys
import random
import string
from flask import Flask, jsonify
from datetime import datetime, timedelta, timezone

# ==================== ACCOUNTS IMPORT ====================
try:
    from accounts import ACCOUNTS
    print(f"✅ accounts.py loaded! Total accounts: {len(ACCOUNTS)}")
except ImportError:
    print("❌ accounts.py not found! Please create accounts.py with ACCOUNTS list.")
    sys.exit(1)

# ==================== CONFIG ====================
IST = timezone(timedelta(hours=5, minutes=30))

RESTART_HOUR   = int(os.environ.get("RESTART_HOUR", 4))
RESTART_MINUTE = int(os.environ.get("RESTART_MINUTE", 0))
RESTART_GAP    = int(os.environ.get("RESTART_GAP", 15))

# ==================== GLOBAL STATE ====================
active_bots = []
bots_lock = threading.Lock()
last_restart_time = None
restart_in_progress = False

# ==================== FLASK SERVER ====================
app = Flask(__name__)

def get_next_restart_time():
    now = datetime.now(IST)
    target = now.replace(hour=RESTART_HOUR, minute=RESTART_MINUTE, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target

@app.route('/')
def home():
    with bots_lock:
        total = len(active_bots)
        connected = sum(1 for b in active_bots if b.connected)
        fake_count = sum(1 for b in active_bots if b.is_fake)
    return f"""
    <html>
        <head><title>OlaParty Bot</title>
        <style>
            body {{ font-family: Arial; margin: 50px; background: #f0f0f0; }}
            .container {{ background: white; padding: 30px; border-radius: 10px; max-width: 650px; margin: auto; }}
            h1 {{ color: #4CAF50; }}
            .status {{ color: green; font-weight: bold; }}
            .btn {{ background:#f44336;color:white;padding:10px 18px;border-radius:6px;text-decoration:none; }}
        </style></head>
        <body>
            <div class="container">
                <h1>🤖 OlaParty Bot</h1>
                <p>Status: <span class="status">✅ Running</span></p>
                <p>Total Bots: <b>{total}</b> | Connected: <b>{connected}</b> | Fake UIDs: <b>{fake_count}</b></p>
                <p>Next auto-restart: <b>{RESTART_HOUR:02d}:{RESTART_MINUTE:02d} IST (daily)</b></p>
                <p>
                    <a href="/status">📊 Status</a> &nbsp;|&nbsp;
                    <a class="btn" href="/restart">🔄 Restart Now</a>
                </p>
            </div>
        </body>
    </html>
    """

@app.route('/status')
def status():
    with bots_lock:
        total = len(active_bots)
        connected = sum(1 for b in active_bots if b.connected)
        fake_count = sum(1 for b in active_bots if b.is_fake)
    return jsonify({
        "status": "running",
        "total_bots": total,
        "connected_bots": connected,
        "fake_uids": fake_count,
        "restart_in_progress": restart_in_progress,
        "last_restart_time": last_restart_time.isoformat() if last_restart_time else None,
        "next_restart_ist": get_next_restart_time().isoformat(),
        "restart_hour_ist": RESTART_HOUR,
        "restart_minute_ist": RESTART_MINUTE,
        "timestamp": datetime.now(IST).isoformat()
    })

@app.route('/health')
def health():
    return "OK", 200

@app.route('/restart')
def manual_restart():
    threading.Thread(target=restart_all_bots, args=("manual",), daemon=True).start()
    return jsonify({
        "ok": True,
        "message": "Restart triggered. Check /status in 30 seconds.",
        "triggered_at": datetime.now(IST).isoformat()
    })

def keep_alive():
    port = int(os.environ.get('PORT', 10000))
    app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)

# ==================== DEFAULT ROOM ====================
DEFAULT_ROOM_ID = "C_2005534709341966848_V2_IN_0_IN"
DEFAULT_ROOM_TOKEN = "Ra_9sbCgmGBcmP-VPeIib63xADHMsQvOhNAZFh6a3yPkq1w57TQ8H1OaQoh1UsXvN2y2Jh7XDAMAnEFSgyXT4RNnRcg9vfG0e0G5noJkCSu9-A11se2Hegf27UN6rl-dQCnbyWNLv1TWbPRZCQfC25a9w9po6a5_Rxoga1WPyZ8EAV6efgrW1fzVe2NMGk33lFCb7uyKpAI="

# ==================== BASE ONLINE FRAME ====================
BASE_ONLINE_FRAME_HEX = "0A29500118002205656E5F696E3A00480032001098EEE7D7FE330A0D696B78645F6F6E6C696E655F6442002A04180110001003"
OLD_BASE_UID = "1786255293228560621211"

def build_base_online_frame(uid):
    try:
        clean_hex = "".join(BASE_ONLINE_FRAME_HEX.split())
        frame_bytes = bytes.fromhex(clean_hex)
        frame_str = frame_bytes.decode('latin-1')
        frame_str = frame_str.replace(OLD_BASE_UID, str(uid))
        return frame_str.encode('latin-1')
    except Exception as e:
        print(f"⚠️ Base online frame error: {e}")
        return None

# ==================== LOGGING ====================
os.makedirs("logs", exist_ok=True)

def log_message(uid, msg):
    ts = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    print(f"📩 [{uid}] {msg[:200]}")
    try:
        with open(f"logs/{uid}.txt", "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass

# ==================== DEVICE ID ====================
def generate_device_id():
    return ''.join(random.choices(string.hexdigits.lower(), k=32))

# ==================== FRAME REPLACEMENT ====================
def replace_room_in_hex(hex_string, new_room_id):
    if not hex_string:
        return None
    try:
        clean_hex = "".join(hex_string.split()).upper()
        old_room_hex = DEFAULT_ROOM_ID.encode('utf-8').hex().upper()
        new_room_hex = new_room_id.encode('utf-8').hex().upper()
        updated_hex = clean_hex.replace(old_room_hex, new_room_hex)
        return bytes.fromhex(updated_hex)
    except Exception:
        return None

def replace_room_and_token(hex_string, new_room_id, new_token):
    if not hex_string:
        return None
    try:
        clean_hex = "".join(hex_string.split()).upper()
        old_room_hex = DEFAULT_ROOM_ID.encode('utf-8').hex().upper()
        new_room_hex = new_room_id.encode('utf-8').hex().upper()
        clean_hex = clean_hex.replace(old_room_hex, new_room_hex)

        if DEFAULT_ROOM_TOKEN and new_token:
            old_token_hex = DEFAULT_ROOM_TOKEN.encode('utf-8').hex().upper()
            new_token_hex = new_token.encode('utf-8').hex().upper()
            clean_hex = clean_hex.replace(old_token_hex, new_token_hex)

        return bytes.fromhex(clean_hex)
    except Exception:
        return None

# ==================== BOT CLASS ====================
class OlaPartyBot:
    def __init__(self, account, room_id, room_token):
        self.account = account
        self.uid = account["uid"]
        self.auth_token = account["auth_token"]
        self.join_hex = account.get("join_frame_hex")
        self.online_room_hex = account.get("online_room_frame_hex")
        self.room_id = room_id
        self.room_token = room_token
        self.device_id = generate_device_id()

        self.ws = None
        self.ws_lock = threading.Lock()
        self.running = True
        self.connected = False
        self.reconnect_delay = 5

        self.join_frame = None
        self.base_online_frame = None
        self.room_online_frame = None

        self.is_fake = len(str(self.uid)) > 15 or len(str(self.uid)) < 10
        status_label = "🔴 FAKE" if self.is_fake else "🟢 REAL"
        print(f"{status_label} [{self.uid}] UID length: {len(str(self.uid))}")

        self.prepare_frames()

    def prepare_frames(self):
        try:
            self.join_frame = replace_room_and_token(self.join_hex, self.room_id, self.room_token)
            self.base_online_frame = build_base_online_frame(self.uid)
            self.room_online_frame = replace_room_in_hex(self.online_room_hex, self.room_id)

            if self.join_frame and self.base_online_frame and self.room_online_frame:
                log_message(self.uid, "✅ All frames prepared")
                return True

            log_message(self.uid, "❌ One or more frames could not be prepared")
            return False
        except Exception as e:
            log_message(self.uid, f"❌ Frame error: {e}")
            return False

    def send_binary(self, payload, label="frame"):
        if not self.running or not self.connected or not payload:
            return False
        with self.ws_lock:
            if not self.running or not self.connected or not self.ws:
                return False
            try:
                self.ws.send(payload, websocket.ABNF.OPCODE_BINARY)
                return True
            except Exception as e:
                self.connected = False
                print(f"⚠️ [{self.uid}] Send {label} error: {e}")
                log_message(self.uid, f"Send {label} error: {e}")
                return False

    def on_open(self, ws):
        if not self.running:
            return
        self.connected = True
        self.reconnect_delay = 5
        fake_status = "FAKE" if self.is_fake else "REAL"
        print(f"✅ [{self.uid}] Connected! ({fake_status})")
        log_message(self.uid, f"Connected to room: {self.room_id}")

        if not self.send_binary(self.join_frame, "Join Frame"):
            return
        print(f"🚀 [{self.uid}] Sent Join Frame")

        time.sleep(0.5)
        if not self.send_binary(self.base_online_frame, "Base Online Frame"):
            return
        print(f"🟢 [{self.uid}] Sent Base Online Frame")

        time.sleep(0.3)
        if not self.send_binary(self.room_online_frame, "Room Online Frame"):
            return
        print(f"🔵 [{self.uid}] Sent Room Online Frame")

        self.start_heartbeats()

    def start_heartbeats(self):
        def heartbeat_worker(interval, frame, name):
            while self.running and self.connected:
                time.sleep(interval)
                if not self.running or not self.connected:
                    break
                if not self.send_binary(frame, name):
                    break

        threading.Thread(
            target=heartbeat_worker,
            args=(25, self.base_online_frame, "Base Heartbeat"),
            daemon=True
        ).start()
        threading.Thread(
            target=heartbeat_worker,
            args=(20, self.room_online_frame, "Room Heartbeat"),
            daemon=True
        ).start()
        print(f"💓 [{self.uid}] Heartbeats started (Base: 25s, Room: 20s)")
        log_message(self.uid, "Heartbeats started")

    def on_message(self, ws, msg):
        try:
            if isinstance(msg, bytes):
                log_message(self.uid, f"BINARY: {msg.hex()[:300]}...")
            else:
                log_message(self.uid, f"TEXT: {str(msg)[:300]}")
        except Exception:
            pass

    def on_ping(self, ws, data):
        try:
            with self.ws_lock:
                if self.ws and self.running:
                    self.ws.send(data, websocket.ABNF.OPCODE_PONG)
        except Exception:
            pass

    def on_error(self, ws, err):
        self.connected = False
        print(f"⚠️ [{self.uid}] Error: {err}")
        log_message(self.uid, f"Error: {err}")

    def on_close(self, ws, status_code, msg):
        self.connected = False
        print(f"❌ [{self.uid}] Disconnected (code={status_code})")
        log_message(self.uid, f"Disconnected (code={status_code}, msg={msg})")
        if self.running and not restart_in_progress:
            self.reconnect()

    def reconnect(self):
        if not self.running or restart_in_progress:
            return
        delay = self.reconnect_delay
        self.reconnect_delay = min(self.reconnect_delay * 2, 30)
        print(f"🔄 [{self.uid}] Reconnecting in {
