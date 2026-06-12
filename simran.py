import os
import urllib.parse as urlparse
from flask import Flask, render_template_string, request, session, redirect, url_for
from flask_socketio import SocketIO, emit
import psycopg2
from psycopg2.extras import RealDictCursor

app = Flask(__name__)
app.config['SECRET_KEY'] = 'super-secret-key-change-this-in-production'
socketio = SocketIO(app, cors_allowed_origins="*")

# --- POSTGRESQL DATABASE SETUP ---
DATABASE_URL = os.environ.get('DATABASE_URL')

def get_db_connection():
    # If running locally without the cloud DB variable, fallback or raise error
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL environment variable is missing!")
    
    url = urlparse.urlparse(DATABASE_URL)
    dbname = url.path[1:]
    user = url.username
    password = url.password
    host = url.hostname
    port = url.port

    return psycopg2.connect(
        dbname=dbname,
        user=user,
        password=password,
        host=host,
        port=port
    )

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    # Create tables using robust PostgreSQL syntax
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
    cursor = conn.cursor()
    cursor.execute(
        'INSERT INTO messages (username, encrypted_text) VALUES (%s, %s)',
        (username, encrypted_text)
    )
    conn.commit()
    cursor.close()
    conn.close()

def get_chat_history():
    conn = get_db_connection()
    # RealDictCursor returns rows as python dictionaries automatically
    cursor = conn.cursor(cursor_factory=RealDictCursor)
    cursor.execute('SELECT username, encrypted_text FROM messages ORDER BY id ASC')
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return rows

# Initialize the cloud database table on startup
init_db()

# --- MOCK USERS CONFIGURATION ---
USERS = {
    "alice": {"answer": "lincoln", "question": "What is your favorite historical city?"},
    "bob": {"answer": "chicago", "question": "What is your favorite historical city?"}
}

ACTIVE_USERS = {}

# --- HTML TEMPLATES ---
LOGIN_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>Security Firewall</title>
    <style>
        body { background-color: #0d1117; color: #c9d1d9; font-family: sans-serif; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; }
        .login-card { background: #161b22; padding: 30px; border-radius: 8px; border: 1px solid #30363d; box-shadow: 0 4px 10px rgba(0,0,0,0.5); width: 320px; }
        h2 { color: #58a6ff; margin-top: 0; text-align: center; }
        input { width: 100%; padding: 10px; margin: 10px 0; background: #0d1117; border: 1px solid #30363d; color: white; border-radius: 4px; box-sizing: border-box; }
        button { width: 100%; padding: 10px; background: #238636; border: none; color: white; font-weight: bold; border-radius: 4px; cursor: pointer; margin-top: 10px; }
        button:hover { background: #2ea043; }
        .error { color: #f85149; text-align: center; font-size: 14px; margin-bottom: 10px; }
    </style>
</head>
<body>
    <div class="login-card">
        <h2>🔒 Security Firewall</h2>
        {% if error %}<div class="error">{{ error }}</div>{% endif %}
        <form method="POST">
            <input type="text" name="username" placeholder="Username" required autocomplete="off">
            <input type="password" name="answer" placeholder="Security Question Answer" required>
            <button type="submit">Verify Identity</button>
        </form>
    </div>
</body>
</html>
"""

CHAT_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>Secure E2EE Chat</title>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.7.5/socket.io.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/crypto-js/4.1.1/crypto-js.min.js"></script>
    <style>
        body { background-color: #0d1117; color: #c9d1d9; font-family: sans-serif; margin: 0; padding: 20px; display: flex; flex-direction: column; height: 95vh; }
        .container { max-width: 800px; width: 100%; margin: 0 auto; display: flex; flex-direction: column; flex-grow: 1; }
        .header { background: #161b22; padding: 15px; border-radius: 8px 8px 0 0; border: 1px solid #30363d; display: flex; justify-content: space-between; align-items: center; }
        .roster-section { background: #0d1117; padding: 8px 15px; border-left: 1px solid #30363d; border-right: 1px solid #30363d; font-size: 13px; color: #8b949e; border-bottom: 1px solid #30363d;}
        .online-badge { display: inline-block; padding: 2px 8px; background: #238636; color: white; border-radius: 10px; font-size: 11px; font-weight: bold; margin-left: 5px; }
        .key-section { background: #21262d; padding: 15px; border-left: 1px solid #30363d; border-right: 1px solid #30363d; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
        .key-section input { flex-grow: 1; padding: 8px; background: #0d1117; border: 1px solid #30363d; color: #58a6ff; font-weight: bold; border-radius: 4px; }
        .chat-box { background: #161b22; border: 1px solid #30363d; border-top: none; border-bottom: none; flex-grow: 1; overflow-y: auto; padding: 20px; display: flex; flex-direction: column; gap: 10px; }
        .message { padding: 10px 15px; border-radius: 6px; max-width: 70%; word-wrap: break-word; }
        .msg-own { background: #238636; align-self: flex-end; color: white; }
        .msg-other { background: #30363d; align-self: flex-start; }
        .meta { font-size: 11px; opacity: 0.7; margin-bottom: 4px; font-weight: bold; }
        .input-section { background: #161b22; padding: 15px; border-radius: 0 0 8px 8px; border: 1px solid #30363d; display: flex; gap: 10px; }
        .input-section input { flex-grow: 1; padding: 10px; background: #0d1117; border: 1px solid #30363d; color: white; border-radius: 4px; }
        .input-section button { padding: 10px 20px; background: #1f6feb; border: none; color: white; font-weight: bold; border-radius: 4px; cursor: pointer; }
        .logout-btn { color: #f85149; text-decoration: none; font-size: 14px; }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h3>Terminal Connected as: <span style="color:#58a6ff;">{{ username }}</span></h3>
            <a href="{{ url_for('logout') }}" class="logout-btn">Disconnect</a>
        </div>
        
        <div class="roster-section" id="rosterSection">
            ⚡ Status: Checking active terminals...
        </div>
        
        <div class="key-section">
            <label style="font-size:13px; font-weight:bold;">Step 1: Enter Shared Secret Encryption Key:</label>
            <input type="password" id="secretKey" placeholder="Type key to encrypt/decrypt messages..." oninput="updateChatDisplay()">
        </div>

        <div class="chat-box" id="chatBox"></div>

        <div class="input-section">
            <input type="text" id="messageInput" placeholder="Type an encrypted message..." autocomplete="off">
            <button onclick="sendMessage()">Send</button>
        </div>
    </div>

    <script>
        const currentUsername = "{{ username }}";
        const socket = io({ query: { username: currentUsername } });
        
        // Load the centralized server historical log injected by Flask
        let messageHistory = {{ history | tojson }};

        window.onload = function() {
            updateChatDisplay();
            if (Notification.permission !== "granted" && Notification.permission !== "denied") {
                Notification.requestPermission();
            }
        };

        socket.on('update_roster', function(usersList) {
            const roster = document.getElementById('rosterSection');
            let html = "🟢 <b>Active Terminals:</b> ";
            usersList.forEach(user => {
                html += `<span class="online-badge">${user}</span> `;
            });
            roster.innerHTML = html;
        });

        function decryptData(cipherText, key) {
            if (!key) return "🔒 [Encrypted Data]";
            try {
                let bytes = CryptoJS.AES.decrypt(cipherText, key);
                let decryptedText = bytes.toString(CryptoJS.enc.Utf8);
                return decryptedText ? decryptedText : "🔒 [Encrypted Data]";
            } catch (e) {
                return "🔒 [Encrypted Data]";
            }
        }

        function updateChatDisplay() {
            const chatBox = document.getElementById('chatBox');
            const key = document.getElementById('secretKey').value;
            chatBox.innerHTML = ''; 

            messageHistory.forEach(msg => {
                const msgDiv = document.createElement('div');
                msgDiv.classList.add('message');
                if (msg.username === currentUsername) {
                    msgDiv.classList.add('msg-own');
                } else {
                    msgDiv.classList.add('msg-other');
                }

                let displayedText = decryptData(msg.encrypted_text, key);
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
            if (!key) {
                alert("Please enter your Shared Secret Encryption Key in Step 1 before sending!");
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
            messageHistory.push(msg);
            updateChatDisplay();       

            if (msg.username !== currentUsername && document.hidden) {
                if (Notification.permission === "granted") {
                    new Notification(`🔒 New Secure Message`, {
                        body: `Incoming communication transmission from terminal: ${msg.username}`,
                        icon: "https://cdnjs.cloudflare.com/ajax/libs/twemoji/14.0.2/72x72/1f512.png"
                    });
                }
            }
        });
    </script>
</body>
</html>
"""

# --- ROUTES ---
@app.route('/', methods=['GET', 'POST'])
def login():
    if 'username' in session:
        return redirect(url_for('chat'))
        
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        answer = request.form.get('answer', '').strip().lower()
        
        if username in USERS and USERS[username]['answer'] == answer:
            session['username'] = username
            return redirect(url_for('chat'))
        else:
            return render_template_string(LOGIN_HTML, error="Access Denied: Invalid Credentials.")
            
    return render_template_string(LOGIN_HTML, error=None)

@app.route('/chat')
def chat():
    if 'username' not in session:
        return redirect(url_for('login'))
    # Fetch permanent histories from our cloud PostgreSQL instance
    history = get_chat_history()
    return render_template_string(CHAT_HTML, username=session['username'], history=history)

@app.route('/logout')
def logout():
    session.pop('username', None)
    return redirect(url_for('login'))

# --- WEBSOCKET TRACKING EVENTS ---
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

@socketio.on('new_message')
def handle_message(data):
    # Save the encrypted text safely to the centralized database
    save_message(data['username'], data['encrypted_text'])
    # Relay it out to active clients immediately
    emit('broadcast_message', data, broadcast=True)

if __name__ == '__main__':
    socketio.run(app, debug=True, allow_unsafe_werkzeug=True)
