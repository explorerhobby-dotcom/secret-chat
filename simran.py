import os
import urllib.parse as urlparse
from flask import Flask, render_template_string, request, session, redirect, url_for, Response
from flask_socketio import SocketIO, emit
import psycopg
from psycopg.rows import dict_row

app = Flask(__name__)
app.config['SECRET_KEY'] = 'super-secret-key-change-this-in-production'
app.config['SESSION_PERMANENT'] = False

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
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    cursor.close()
    conn.close()

def save_message(username, encrypted_text):
    conn = get_db_connection()
    cursor = conn.cursor(row_factory=dict_row)
    cursor.execute(
        'INSERT INTO messages (username, encrypted_text) VALUES (%s, %s) RETURNING id, timestamp',
        (username, encrypted_text)
    )
    new_row = cursor.fetchone()
    conn.commit()
    cursor.close()
    conn.close()
    return new_row

init_db()

USERS = {
    "alice": {"answer": "lincoln", "question": "What is your favorite historical city?"},
    "bob": {"answer": "chicago", "question": "What is your favorite historical city?"}
}
ACTIVE_USERS = {}

SERVICE_WORKER_JS = """
self.addEventListener('install', (event) => {
    self.skipWaiting();
});

self.addEventListener('activate', (event) => {
    event.waitUntil(self.clients.claim());
});

self.addEventListener('message', (event) => {
    if (event.data && event.data.type === 'SHOW_NOTIFICATION') {
        const title = event.data.title || 'Notes Update';
        const options = {
            body: event.data.body || 'System note updated in shared workspace.',
            icon: 'https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f4dd.png',
            badge: 'https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f4dd.png',
            vibrate: [100, 50, 100],
            data: { dateOfArrival: Date.now() }
        };
        event.waitUntil(self.registration.showNotification(title, options));
    }
});
"""

LOGIN_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>Quick Notes</title>
    <meta name="robots" content="noindex, nofollow, noarchive">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <meta name="mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <meta name="apple-mobile-web-app-title" content="Notes">
    <link rel="apple-touch-icon" href="https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f4dd.png">
    <style>
        body { background-color: #121212; color: #e0e0e0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }
        .login-card { background: #1e1e1e; padding: 30px; border-radius: 12px; border: 1px solid #333; width: 320px; box-shadow: 0 4px 20px rgba(0,0,0,0.4); }
        h2 { color: #ffffff; margin-top: 0; text-align: center; font-size: 20px; font-weight: 500; }
        input { width: 100%; padding: 12px; margin: 10px 0; background: #2a2a2a; border: 1px solid #444; color: white; border-radius: 6px; box-sizing: border-box; font-size: 14px; }
        button { width: 100%; padding: 12px; background: #333333; border: 1px solid #555; color: white; font-weight: bold; border-radius: 6px; cursor: pointer; margin-top: 10px; font-size: 14px; }
        button:hover { background: #444444; }
        .error { color: #ff6b6b; text-align: center; font-size: 13px; margin-bottom: 10px; }
    </style>
</head>
<body>
    <div class="login-card">
        <h2>📝 System Notes</h2>
        {% if error %}<div class="error">{{ error }}</div>{% endif %}
        <form method="POST">
            <input type="text" name="username" placeholder="Workspace ID" required autocomplete="off">
            <input type="password" name="answer" placeholder="Access Passcode" required>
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
    <title>Quick Notes</title>
    <meta name="robots" content="noindex, nofollow, noarchive">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <meta name="mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
    <meta name="apple-mobile-web-app-title" content="Notes">
    <link rel="apple-touch-icon" href="https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f4dd.png">
    <script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.7.5/socket.io.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/crypto-js/4.1.1/crypto-js.min.js"></script>
    <style>
        body { background-color: #121212; color: #e0e0e0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 15px; display: flex; flex-direction: column; height: 95vh; box-sizing: border-box; }
        .container { max-width: 800px; width: 100%; margin: 0 auto; display: flex; flex-direction: column; flex-grow: 1; }
        .header { background: #1e1e1e; padding: 12px 18px; border-radius: 8px 8px 0 0; border: 1px solid #333; display: flex; justify-content: space-between; align-items: center; }
        .roster-section { background: #121212; padding: 6px 15px; border-left: 1px solid #333; border-right: 1px solid #333; font-size: 12px; color: #888; border-bottom: 1px solid #333;}
        .online-badge { display: inline-block; padding: 2px 8px; background: #444; color: #eee; border-radius: 10px; font-size: 11px; margin-left: 5px; }
        .key-section { background: #1e1e1e; padding: 12px; border-left: 1px solid #333; border-right: 1px solid #333; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
        .key-section input { flex-grow: 1; padding: 8px; background: #2a2a2a; border: 1px solid #444; color: #aaa; border-radius: 4px; font-size: 13px; }
        .notif-btn { padding: 6px 10px; background: #2a2a2a; border: 1px solid #555; color: #ccc; font-size: 11px; border-radius: 4px; cursor: pointer; }
        .chat-box { background: #181818; border: 1px solid #333; border-top: none; border-bottom: none; flex-grow: 1; overflow-y: auto; padding: 15px; display: flex; flex-direction: column; gap: 10px; }
        .message { padding: 8px 14px; border-radius: 8px; max-width: 75%; word-wrap: break-word; font-size: 14px; }
        .msg-own { background: #2b3e50; align-self: flex-end; color: white; }
        .msg-other { background: #2a2a2a; align-self: flex-start; color: #ddd; }
        .meta { font-size: 10px; opacity: 0.6; margin-bottom: 3px; font-weight: 500; }
        .input-section { background: #1e1e1e; padding: 12px; border-radius: 0 0 8px 8px; border: 1px solid #333; display: flex; gap: 10px; }
        .input-section input { flex-grow: 1; padding: 10px; background: #2a2a2a; border: 1px solid #444; color: white; border-radius: 4px; }
        .input-section button { padding: 10px 18px; background: #3a3a3a; border: 1px solid #555; color: white; font-weight: bold; border-radius: 4px; cursor: pointer; }
        .logout-btn { color: #888; text-decoration: none; font-size: 13px; }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h3 style="margin:0; font-size:16px; font-weight:500;">Note Workspace: <span style="color:#aaa;">{{ username }}</span></h3>
            <a href="{{ url_for('logout') }}" class="logout-btn">Close</a>
        </div>
        
        <div class="roster-section" id="rosterSection">
            Status: Connecting to sync server...
        </div>
        
        <div class="key-section">
            <label style="font-size:12px; color:#aaa;">View Filter Key:</label>
            <input type="password" id="secretKey" placeholder="Enter filter key to render notes..." oninput="updateChatDisplay()">
            <button class="notif-btn" id="notifToggle" onclick="enableNotifications()">🔔 Enable Background Alerts</button>
        </div>

        <div class="chat-box" id="chatBox"></div>

        <div class="input-section">
            <input type="text" id="messageInput" placeholder="Add a quick note entry..." autocomplete="off">
            <button onclick="sendMessage()">Save Note</button>
        </div>
    </div>

    <script>
        const currentUsername = "{{ username }}";
        const socket = io({ query: { username: currentUsername } });
        let messageHistory = JSON.parse(localStorage.getItem('sys_notes_data')) || [];
        let swRegistration = null;

        const DECOY_NOTES = [
            "📝 Auto-sync complete. Cache refreshed.",
            "📌 Meeting highlights saved to cloud backup.",
            "⚙️ System maintenance scheduled for Sunday 02:00 UTC.",
            "📋 Checklist item updated by workspace manager.",
            "🔍 Index optimized. 12 files categorized.",
            "💾 Draft note saved to local storage."
        ];

        if ('serviceWorker' in navigator) {
            navigator.serviceWorker.register('/sw.js').then(reg => {
                swRegistration = reg;
            }).catch(err => console.error('ServiceWorker error:', err));
        }

        window.onload = function() {
            updateChatDisplay();
            if ('Notification' in window && Notification.permission === 'granted') {
                const btn = document.getElementById('notifToggle');
                if (btn) btn.innerText = '🔔 Alerts Active';
            }
        };

        function enableNotifications() {
            if (!('Notification' in window)) {
                alert('Notifications are not supported on this browser.');
                return;
            }
            Notification.requestPermission().then(permission => {
                if (permission === 'granted') {
                    const btn = document.getElementById('notifToggle');
                    if (btn) btn.innerText = '🔔 Alerts Active';
                    if (swRegistration && swRegistration.active) {
                        swRegistration.active.postMessage({
                            type: 'SHOW_NOTIFICATION',
                            title: 'Background Alerts Enabled',
                            body: 'You will receive notifications even when the window is closed.'
                        });
                    }
                } else {
                    alert('Permission denied in browser settings.');
                }
            });
        }

        socket.on('connect', function() {
            let lastId = messageHistory.length > 0 ? messageHistory[messageHistory.length - 1].id : 0;
            socket.emit('request_sync', { last_id: lastId });
        });

        socket.on('sync_response', function(newMessages) {
            if (newMessages.length > 0) {
                messageHistory = messageHistory.concat(newMessages);
                localStorage.setItem('sys_notes_data', JSON.stringify(messageHistory));
                updateChatDisplay();
            }
        });

        socket.on('update_roster', function(usersList) {
            const roster = document.getElementById('rosterSection');
            let html = "Active Editors: ";
            usersList.forEach(user => {
                html += `<span class="online-badge">${user}</span> `;
            });
            roster.innerHTML = html;
        });

        function decryptData(cipherText, key, index) {
            if (!key) {
                return DECOY_NOTES[index % DECOY_NOTES.length];
            }
            try {
                let bytes = CryptoJS.AES.decrypt(cipherText, key);
                let decryptedText = bytes.toString(CryptoJS.enc.Utf8);
                return decryptedText ? decryptedText : DECOY_NOTES[index % DECOY_NOTES.length];
            } catch (e) {
                return DECOY_NOTES[index % DECOY_NOTES.length];
            }
        }

        function updateChatDisplay() {
            const chatBox = document.getElementById('chatBox');
            const key = document.getElementById('secretKey').value;
            chatBox.innerHTML = ''; 

            messageHistory.forEach((msg, idx) => {
                const msgDiv = document.createElement('div');
                msgDiv.classList.add('message');
                if (msg.username === currentUsername) {
                    msgDiv.classList.add('msg-own');
                } else {
                    msgDiv.classList.add('msg-other');
                }

                let displayedText = decryptData(msg.encrypted_text, key, idx);
                msgDiv.innerHTML = `<div class="meta">${msg.username}</div><div>${displayedText}</div>`;
                chatBox.appendChild(msgDiv);
            });
            chatBox.scrollTop = chatBox.scrollHeight;
        }

        function sendMessage() {
            const input = document.getElementById('messageInput');
            const key = document.getElementById('secretKey').value;
            const plainText = input.value.trim();

            if (!plainText) return;

            // 🚨 PANIC COMMAND: Typing '/hii' wipes local storage
            if (plainText === '/hii') {
                localStorage.removeItem('sys_notes_data');
                messageHistory = [];
                document.getElementById('secretKey').value = '';
                input.value = '';
                updateChatDisplay();
                return;
            }

            if (!key) {
                alert("Please enter a View Filter Key first!");
                return;
            }

            let cipherText = CryptoJS.AES.encrypt(plainText, key).toString();

            socket.emit('new_message', {
                username: currentUsername,
                encrypted_text: cipherText
            });

            input.value = '';
        }

        socket.on('broadcast_message', function(msg) {
            if (!messageHistory.some(m => m.id === msg.id)) {
                messageHistory.push(msg);
                localStorage.setItem('sys_notes_data', JSON.stringify(messageHistory));
                updateChatDisplay();       
            }

            if (msg.username !== currentUsername) {
                if ('Notification' in window && Notification.permission === 'granted') {
                    if (navigator.serviceWorker && navigator.serviceWorker.controller) {
                        navigator.serviceWorker.controller.postMessage({
                            type: 'SHOW_NOTIFICATION',
                            title: 'Notes Update',
                            body: 'System note updated in shared workspace.'
                        });
                    } else {
                        new Notification("Notes Update", {
                            body: "System note updated in shared workspace.",
                            icon: "https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f4dd.png"
                        });
                    }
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
    if request.method == 'GET' and 'force_logout' in request.args:
        session.clear()
        
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        answer = request.form.get('answer', '').strip().lower()
        if username in USERS and USERS[username]['answer'] == answer:
            session['username'] = username
            return redirect(url_for('chat'))
        else:
            return render_template_string(LOGIN_HTML, error="Invalid Credentials.")
            
    if 'username' in session:
        return redirect(url_for('chat'))

    return render_template_string(LOGIN_HTML, error=None)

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
    cursor.execute('SELECT id, username, encrypted_text FROM messages WHERE id > %s ORDER BY id ASC', (last_id,))
    new_messages = cursor.fetchall()
    cursor.close()
    conn.close()
    emit('sync_response', new_messages)

@socketio.on('new_message')
def handle_message(data):
    meta = save_message(data['username'], data['encrypted_text'])
    full_message = {
        "id": meta["id"],
        "username": data['username'],
        "encrypted_text": data['encrypted_text']
    }
    emit('broadcast_message', full_message, broadcast=True)

if __name__ == '__main__':
    socketio.run(app, debug=True, allow_unsafe_werkzeug=True)
