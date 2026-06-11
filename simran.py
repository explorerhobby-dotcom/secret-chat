#for my girlfriend #
from flask import Flask, render_template, request, redirect, url_for, session
from flask_socketio import SocketIO, emit

app = Flask(__name__)
# Change this secret key to any random string of letters and numbers
app.config['SECRET_KEY'] = 'super-secret-admin-key-12345'
socketio = SocketIO(app)

# --- FIREWALL CONFIGURATION ---
# Change these to your 2 users' names, questions, and answers
USER_DB = {
    "alice": {
        "q": "What was the name of our first high school?", 
        "a": "lincoln"
    },
    "bob": {
        "q": "What city did we visit last summer?", 
        "a": "chicago"
    }
}

# --- SCREEN 1: THE GATEKEEPER ---
@app.route('/', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        username = request.form.get('username').lower().strip()
        answer = request.form.get('answer').lower().strip()
        
        if username in USER_DB and USER_DB[username]['a'] == answer:
            session['user'] = username
            return redirect(url_for('chat'))
        else:
            error = "Access Denied: Incorrect Username or Answer."
        
    return f'''
    <html>
    <head><title>Secure Gateway</title></head>
    <body style="font-family:sans-serif; background:#121212; color:#fff; display:flex; justify-content:center; align-items:center; height:100vh; margin:0;">
        <div style="background:#1e1e1e; padding:30px; border-radius:8px; box-shadow: 0 4px 10px rgba(0,0,0,0.3); width:300px;">
            <h2 style="margin-top:0; color:#ff4a4a;">🔒 Security Firewall</h2>
            {"<p style='color:#ff4a4a; font-size:14px;'>" + error + "</p>" if error else ""}
            <form method="post">
                <label>Username:</label><br>
                <input type="text" name="username" style="width:100%; padding:8px; margin:8px 0 16px 0; background:#333; border:1px solid #444; color:#fff; border-radius:4px;" required><br>
                <label>Security Question Answer:</label><br>
                <input type="password" name="answer" style="width:100%; padding:8px; margin:8px 0 20px 0; background:#333; border:1px solid #444; color:#fff; border-radius:4px;" required><br>
                <input type="submit" value="Verify Identity" style="width:100%; padding:10px; background:#007acc; border:none; color:fff; font-weight:bold; border-radius:4px; cursor:pointer;">
            </form>
        </div>
    </body>
    </html>
    '''

# --- SCREEN 2: THE ENCRYPTED CHAT ROOM ---
@app.route('/chat')
def chat():
    if 'user' not in session:
        return redirect(url_for('login'))
    
    return '''
    <html>
    <head>
        <title>Secret Chat</title>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.7.5/socket.io.min.js"></script>
        <script src="https://cdnjs.cloudflare.com/ajax/libs/crypto-js/4.1.1/crypto-js.min.js"></script>
    </head>
    <body style="font-family:sans-serif; background:#121212; color:#fff; margin:0; padding:20px;">
        <div style="max-width:600px; margin: 0 auto; background:#1e1e1e; padding:20px; border-radius:8px;">
            <div style="display:flex; justify-content:between; align-items:center; border-bottom:1px solid #333; padding-bottom:10px; margin-bottom:20px;">
                <h2 style="margin:0; color:#00ffcc;">💬 End-to-End Encrypted Chat</h2>
                <span style="background:#333; padding:5px 10px; border-radius:4px; font-size:12px;">User: ''' + session['user'].upper() + '''</span>
            </div>
            
            <div style="margin-bottom:15px; background:#2a2a2a; padding:10px; border-radius:4px;">
                <label style="font-size:13px; color:#aaa;">Step 1: Enter Shared Secret Encryption Key</label>
                <input id="my_key" type="password" placeholder="Type secret key here..." style="width:100%; padding:8px; margin-top:5px; background:#121212; border:1px solid #444; color:#fff; border-radius:4px;">
            </div>

            <div id="messages" style="background:#121212; border:1px solid #333; height:350px; overflow-y:scroll; padding:15px; border-radius:4px; margin-bottom:15px;"></div>
            
            <div style="display:flex; gap:10px;">
                <input id="msg" type="text" placeholder="Type a secure message..." style="flex-grow:1; padding:10px; background:#2a2a2a; border:1px solid #444; color:#fff; border-radius:4px;" onkeypress="if(event.key==='Enter') send()">
                <button onclick="send()" style="padding:10px 20px; background:#00ffcc; border:none; color:#121212; font-weight:bold; border-radius:4px; cursor:pointer;">Send</button>
            </div>
        </div>

        <script>
            var socket = io();
            
            function send() {
                var text = document.getElementById('msg').value;
                var key = document.getElementById('my_key').value;
                
                if(!text.strip) { if(text.trim() === "") return; }
                if(!key) { 
                    alert("⚠️ CRITICAL: You must enter your shared secret key to encrypt your message before sending!"); 
                    return; 
                }
                
                // ENCRYPT: Message turns to gibberish right here in your browser
                var encrypted = CryptoJS.AES.encrypt(text, key).toString();
                
                // Send the gibberish to the server
                socket.emit('message', {msg: encrypted, user: "''' + session['user'] + '''"});
                document.getElementById('msg').value = '';
            }

            socket.on('message', function(data) {
                var key = document.getElementById('my_key').value;
                var displayMsg = "🔒 [Encrypted Data - Enter correct key to view]";
                
                if(key) {
                    try {
                        // DECRYPT: Try to turn gibberish back into text using the key
                        var bytes  = CryptoJS.AES.decrypt(data.msg, key);
                        var originalText = bytes.toString(CryptoJS.enc.Utf8);
                        if(originalText) { 
                            displayMsg = originalText; 
                        }
                    } catch(err) {
                        displayMsg = "🔒 [Decryption Failed - Wrong Key]";
                    }
                }
                
                var div = document.createElement('div');
                div.style.marginBottom = "10px";
                div.innerHTML = "<strong style='color:#00ffcc'>" + data.user + ":</strong> <span style='word-wrap:break-word;'>" + displayMsg + "</span>";
                
                var msgBox = document.getElementById('messages');
                msgBox.appendChild(div);
                msgBox.scrollTop = msgBox.scrollHeight; // Auto-scroll to bottom
            });
        </script>
    </body>
    </html>
    '''

# --- BACKEND SERVER TRANSMISSION ---
@socketio.on('message')
def handle_message(data):
    # The server blindly forwards the data. 
    # Because it's encrypted, the server owners/hackers can't read it.
    emit('message', data, broadcast=True)

if __name__ == '__main__':
    socketio.run(app, debug=True, allow_unsafe_werkzeug=True)