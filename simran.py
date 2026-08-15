import os
import urllib.parse as urlparse
from flask import Flask, render_template_string, request, session, redirect, url_for, Response
from flask_socketio import SocketIO, emit
import psycopg
from psycopg.rows import dict_row

app = Flask(__name__)
app.config['SECRET_KEY'] = 'super-secret-key-change-this-in-production'
app.config['SESSION_PERMANENT'] = False

socketio = SocketIO(app, cors_allowed_origins="*", ping_timeout=60, ping_interval=25)

DATABASE_URL = os.environ.get('DATABASE_URL')

def get_db_connection():
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL environment variable is missing!")
    url = urlparse.urlparse(DATABASE_URL)
    return psycopg.connect(
        dbname=url.path[1:],
        user=url.username,
        password=url.password,
        host=url.hostname,
        port=url.port
    )

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS messages (
            id SERIAL PRIMARY KEY,
            username VARCHAR(50) NOT NULL,
            encrypted_text TEXT NOT NULL,
            status VARCHAR(20) DEFAULT 'sent',
            timestamp TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    cursor.execute('''
        DO $$ 
        BEGIN 
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns 
                WHERE table_name='messages' AND column_name='status'
            ) THEN
                ALTER TABLE messages ADD COLUMN status VARCHAR(20) DEFAULT 'sent';
            END IF;
        END $$;
    ''')
    conn.commit()
    cursor.close()
    conn.close()

def save_message(username, encrypted_text):
    conn = get_db_connection()
    cursor = conn.cursor(row_factory=dict_row)
    cursor.execute(
        'INSERT INTO messages (username, encrypted_text, status) VALUES (%s, %s, \'sent\') RETURNING id, status, EXTRACT(EPOCH FROM timestamp) * 1000 as raw_timestamp',
        (username, encrypted_text)
    )
    new_row = cursor.fetchone()
    conn.commit()
    cursor.close()
    conn.close()
    return new_row

def update_message_status(msg_ids, status):
    if not msg_ids:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        'UPDATE messages SET status = %s WHERE id = ANY(%s)',
        (status, msg_ids)
    )
    conn.commit()
    cursor.close()
    conn.close()

init_db()

USERS = {
    "alice": {"answer": "lincoln"},
    "bob": {"answer": "chicago"}
}
ACTIVE_USERS = {}

SERVICE_WORKER_JS = """
self.addEventListener('install', (event) => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));
self.addEventListener('message', (event) => {
    if (event.data && event.data.type === 'SHOW_NOTIFICATION') {
        const title = event.data.title || 'New Message';
        const options = {
            body: event.data.body || 'You have received a new entry.',
            icon: 'https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f4dd.png'
        };
        event.waitUntil(self.registration.showNotification(title, options));
    }
});
"""

LOGIN_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>Workspace Notes</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body { background: #0b0f19; color: #e2e8f0; font-family: system-ui, sans-serif; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }
        .card { background: #151e2e; padding: 30px; border-radius: 12px; border: 1px solid #2a3749; width: 300px; box-shadow: 0 10px 25px rgba(0,0,0,0.5); }
        input, button { width: 100%; padding: 12px; margin-top: 10px; border-radius: 8px; box-sizing: border-box; font-size: 14px; }
        input { background: #0b0f19; border: 1px solid #334155; color: white; }
        button { background: #2563eb; border: none; color: white; font-weight: bold; cursor: pointer; }
        button:hover { background: #1d4ed8; }
    </style>
</head>
<body>
    <div class="card">
        <h3 style="margin-top:0; text-align:center;">📂 Workspace Access</h3>
        <form method="POST">
            <input type="text" name="username" placeholder="Workspace ID" required autocomplete="off">
            <input type="password" name="answer" placeholder="Passcode" required>
            <button type="submit">Open Workspace</button>
        </form>
    </div>
</body>
</html>
"""

CHAT_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>Workspace Notes</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.7.5/socket.io.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/crypto-js/4.1.1/crypto-js.min.js"></script>
    <style>
        body { background-color: #090d16; color: #e2e8f0; font-family: system-ui, -apple-system, sans-serif; margin: 0; padding: 16px; display: flex; flex-direction: column; height: 95vh; box-sizing: border-box; }
        .container { max-width: 850px; width: 100%; margin: 0 auto; display: flex; flex-direction: column; flex-grow: 1; background: #111827; border-radius: 12px; border: 1px solid #1f2937; overflow: hidden; box-shadow: 0 12px 30px rgba(0,0,0,0.6); }
        .header { background: #0b0f19; padding: 14px 20px; border-bottom: 1px solid #1f2937; display: flex; justify-content: space-between; align-items: center; font-size: 14px; }
        .roster { background: #111827; padding: 8px 20px; border-bottom: 1px solid #1f2937; font-size: 12px; color: #9ca3af; display: flex; gap: 8px; align-items: center; }
        .badge { background: #1f2937; color: #38bdf8; padding: 2px 10px; border-radius: 12px; font-size: 11px; font-weight: 600; }
        .key-bar { background: #111827; padding: 10px 20px; border-bottom: 1px solid #1f2937; display: flex; gap: 10px; align-items: center; }
        .key-bar input { flex-grow: 1; padding: 8px 12px; background: #0b0f19; border: 1px solid #374151; color: white; border-radius: 6px; font-size: 13px; }
        .notif-btn { padding: 6px 12px; background: #1f2937; border: 1px solid #374151; color: #38bdf8; border-radius: 6px; cursor: pointer; font-size: 12px; font-weight: 600; }
        .chat-box { background: #090d16; flex-grow: 1; overflow-y: auto; padding: 20px; display: flex; flex-direction: column; gap: 12px; }
        
        .msg { padding: 12px 16px; border-radius: 14px; max-width: 78%; font-size: 14px; word-wrap: break-word; line-height: 1.4; box-shadow: 0 2px 5px rgba(0,0,0,0.3); }
        .own { background: #2563eb; align-self: flex-end; color: #ffffff; border-bottom-right-radius: 2px; }
        .other { background: #1f2937; align-self: flex-start; color: #f3f4f6; border-bottom-left-radius: 2px; border: 1px solid #374151; }
        
        .footer-meta { font-size: 11px; opacity: 0.9; margin-top: 6px; display: flex; justify-content: flex-end; align-items: center; gap: 6px; }
        .time-text { color: rgba(255, 255, 255, 0.7); }
        
        .status-pill { background: rgba(0, 0, 0, 0.35); padding: 2px 6px; border-radius: 4px; font-weight: 900; letter-spacing: 1px; }
        .status-sent { color: #9ca3af; }
        .status-delivered { color: #facc15; }
        .status-seen { color: #4ade80; }

        .input-bar { background: #0b0f19; padding: 14px 20px; border-top: 1px solid #1f2937; display: flex; gap: 10px; }
        .input-bar input { flex-grow: 1; padding: 10px 14px; background: #111827; border: 1px solid #374151; color: white; border-radius: 8px; font-size: 14px; }
        .input-bar button { padding: 10px 20px; background: #2563eb; border: none; color: white; font-weight: bold; border-radius: 8px; cursor: pointer; }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div>📋 <b>Workspace Log:</b> <span style="color:#38bdf8;">{{ username }}</span></div>
            <a href="{{ url_for('logout') }}" style="color:#9ca3af; text-decoration:none;">Exit</a>
        </div>

        <div class="roster" id="roster">Connecting...</div>

        <div class="key-bar">
            <input type="password" id="secretKey" placeholder="Enter key to decrypt logs..." oninput="renderLogs()">
            <button class="notif-btn" onclick="enableNotifications()">🔔 Enable Alerts</button>
        </div>

        <div class="chat-box" id="chatBox"></div>

        <div class="input-bar">
            <input type="text" id="msgInput" placeholder="Add entry to log..." autocomplete="off">
            <button onclick="sendEntry()">Save</button>
        </div>
    </div>

    <script>
        const user = "{{ username }}";
        const socket = io({ 
            query: { username: user },
            reconnection: true,
            reconnectionAttempts: Infinity,
            reconnectionDelay: 1000
        });
        let logs = JSON.parse(localStorage.getItem('sys_notes_v4')) || [];

        const DECOYS = [
            "Auto-sync complete. System cache refreshed.",
            "Sprint review highlights saved to storage.",
            "Database maintenance schedule active.",
            "Task checklist item updated by admin."
        ];

        function formatLocalTime(timestamp) {
            if (!timestamp) return '';
            const d = new Date(Number(timestamp));
            return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        }

        window.onload = function() {
            renderLogs();
            if ("Notification" in window && Notification.permission === "granted") {
                document.querySelector('.notif-btn').innerText = "🔔 Alerts Active";
            }
        };

        // Re-sync instantly when bringing the app back up on mobile
        document.addEventListener('visibilitychange', () => {
            if (document.visibilityState === 'visible') {
                syncData();
            }
        });

        function syncData() {
            let lastId = logs.length > 0 ? logs[logs.length - 1].id : 0;
            socket.emit('request_sync', { last_id: lastId });
        }

        function enableNotifications() {
            if (!("Notification" in window)) {
                alert("This browser does not support desktop notifications.");
                return;
            }
            Notification.requestPermission().then(permission => {
                if (permission === "granted") {
                    document.querySelector('.notif-btn').innerText = "🔔 Alerts Active";
                }
            });
        }

        socket.on('connect', () => {
            syncData();
        });

        socket.on('sync_response', (data) => {
            if (data.length > 0) {
                logs = logs.concat(data);
                localStorage.setItem('sys_notes_v4', JSON.stringify(logs));
                renderLogs();
                checkUnread();
            }
        });

        socket.on('update_roster', (users) => {
            document.getElementById('roster').innerHTML = "Active Session Editors: " + 
                users.map(u => `<span class="badge">● ${u}</span>`).join(' ');
        });

        socket.on('status_updated', (data) => {
            logs.forEach(msg => {
                if (data.msg_ids.includes(msg.id)) {
                    msg.status = data.status;
                }
            });
            localStorage.setItem('sys_notes_v4', JSON.stringify(logs));
            renderLogs();
        });

        function checkUnread() {
            let unreadIds = logs
                .filter(m => m.username !== user && m.status !== 'seen')
                .map(m => m.id);

            if (unreadIds.length > 0) {
                socket.emit('mark_seen', { msg_ids: unreadIds });
            }
        }

        function decrypt(cipher, key, idx) {
            if (!key) return DECOYS[idx % DECOYS.length];
            try {
                let bytes = CryptoJS.AES.decrypt(cipher, key);
                let text = bytes.toString(CryptoJS.enc.Utf8);
                return text ? text : DECOYS[idx % DECOYS.length];
            } catch (e) {
                return DECOYS[idx % DECOYS.length];
            }
        }

        function renderLogs() {
            const box = document.getElementById('chatBox');
            const key = document.getElementById('secretKey').value;
            box.innerHTML = '';

            logs.forEach((msg, idx) => {
                const div = document.createElement('div');
                const isOwn = msg.username === user;
                div.className = `msg ${isOwn ? 'own' : 'other'}`;

                let content = decrypt(msg.encrypted_text, key, idx);
                let statusHtml = '';

                if (isOwn) {
                    if (msg.status === 'seen') {
                        statusHtml = `<span class="status-pill status-seen" title="Seen">✓✓</span>`;
                    } else if (msg.status === 'delivered') {
                        statusHtml = `<span class="status-pill status-delivered" title="Delivered">✓✓</span>`;
                    } else {
                        statusHtml = `<span class="status-pill status-sent" title="Sent">✓</span>`;
                    }
                }

                div.innerHTML = `
                    <div>${content}</div>
                    <div class="footer-meta">
                        <span class="time-text">${formatLocalTime(msg.raw_timestamp)}</span>
                        ${statusHtml}
                    </div>
                `;
                box.appendChild(div);
            });
            box.scrollTop = box.scrollHeight;
        }

        function sendEntry() {
            const input = document.getElementById('msgInput');
            const key = document.getElementById('secretKey').value;
            const text = input.value.trim();

            if (!text) return;

            if (text === '/hii') {
                localStorage.removeItem('sys_notes_v4');
                logs = [];
                document.getElementById('secretKey').value = '';
                input.value = '';
                renderLogs();
                return;
            }

            if (!key) { alert("Key required to format log."); return; }

            let cipherText = CryptoJS.AES.encrypt(text, key).toString();
            socket.emit('new_message', { username: user, encrypted_text: cipherText });
            input.value = '';
        }

        socket.on('broadcast_message', (msg) => {
            if (!logs.some(m => m.id === msg.id)) {
                logs.push(msg);
                localStorage.setItem('sys_notes_v4', JSON.stringify(logs));
                renderLogs();
                checkUnread();

                if (msg.username !== user && Notification.permission === "granted") {
                    new Notification("New Workspace Entry", {
                        body: `New message received from @${msg.username}`,
                        icon: "https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f4dd.png"
                    });
                }
            }
        });
    </script>
</body>
</html>
"""

@app.route('/sw.js')
def service_worker():
    return Response(SERVICE_WORKER_JS, mimetype='application/javascript')

@app.route('/', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        answer = request.form.get('answer', '').strip().lower()
        if username in USERS and USERS[username]['answer'] == answer:
            session['username'] = username
            return redirect(url_for('chat'))
    return render_template_string(LOGIN_HTML)

@app.route('/chat')
def chat():
    if 'username' not in session:
        return redirect(url_for('login'))
    return render_template_string(CHAT_HTML, username=session['username'])

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

@socketio.on('connect')
def handle_connect():
    username = request.args.get('username')
    if username:
        ACTIVE_USERS[request.sid] = username
        emit('update_roster', list(set(ACTIVE_USERS.values())), broadcast=True)

@socketio.on('disconnect')
def handle_disconnect():
    if request.sid in ACTIVE_USERS:
        del ACTIVE_USERS[request.sid]
        emit('update_roster', list(set(ACTIVE_USERS.values())), broadcast=True)

@socketio.on('request_sync')
def handle_sync(data):
    last_id = data.get('last_id', 0)
    conn = get_db_connection()
    cursor = conn.cursor(row_factory=dict_row)
    cursor.execute('SELECT id, username, encrypted_text, status, EXTRACT(EPOCH FROM timestamp) * 1000 as raw_timestamp FROM messages WHERE id > %s ORDER BY id ASC', (last_id,))
    new_messages = cursor.fetchall()
    
    delivered_ids = [m['id'] for m in new_messages if m['username'] != request.args.get('username') and m['status'] == 'sent']
    if delivered_ids:
        update_message_status(delivered_ids, 'delivered')
        emit('status_updated', {'msg_ids': delivered_ids, 'status': 'delivered'}, broadcast=True)
        for m in new_messages:
            if m['id'] in delivered_ids:
                m['status'] = 'delivered'

    cursor.close()
    conn.close()
    emit('sync_response', new_messages)

@socketio.on('mark_seen')
def handle_mark_seen(data):
    msg_ids = data.get('msg_ids', [])
    if msg_ids:
        update_message_status(msg_ids, 'seen')
        emit('status_updated', {'msg_ids': msg_ids, 'status': 'seen'}, broadcast=True)

@socketio.on('new_message')
def handle_message(data):
    meta = save_message(data['username'], data['encrypted_text'])
    
    recipients_online = any(u != data['username'] for u in ACTIVE_USERS.values())
    initial_status = 'delivered' if recipients_online else 'sent'
    
    if recipients_online:
        update_message_status([meta['id']], 'delivered')
        
    full_message = {
        "id": meta["id"],
        "username": data['username'],
        "encrypted_text": data['encrypted_text'],
        "status": initial_status,
        "raw_timestamp": meta["raw_timestamp"]
    }
    emit('broadcast_message', full_message, broadcast=True)

if __name__ == '__main__':
    socketio.run(app, debug=True, allow_unsafe_werkzeug=True)
