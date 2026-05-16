import json
import requests
import threading
from flask import Flask, request, jsonify
from zlapi import ZaloAPI
from zlapi.models import Message, ThreadType

def load_config():
    with open("zalo_config.json", "r") as f:
        return json.load(f)

config = load_config()
imei = config.get("imei", "")
cookie_str = config.get("cookie", "")

cookies = {}
if cookie_str:
    for item in cookie_str.split(";"):
        if "=" in item:
            k, v = item.strip().split("=", 1)
            cookies[k] = v

class BridgeAPI(ZaloAPI):
    def onMessage(self, mid, author_id, message, message_object, thread_id, thread_type):
        print(f"📩 [Zalo Ingress] Nhóm/Người: {thread_id} | Người gửi: {author_id} | Nội dung: {message}")
        
        # Gửi Webhook về Hermes Agent
        payload = {
            "platform": "zalo",
            "message": message,
            "thread_id": thread_id,
            "author_id": author_id,
            "thread_type": str(thread_type),
            "message_id": mid
        }
        try:
            requests.post("http://localhost:8000/webhooks/zalo", json=payload, timeout=2)
        except Exception as e:
            pass # Hermes might be offline, ignore

print("🚀 Đang khởi động Zalo Bridge...")
try:
    client = BridgeAPI("0", "0", imei=imei, cookies=cookies, user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
    print("✅ Đăng nhập Zalo Web thành công!")
except Exception as e:
    print(f"❌ Đăng nhập thất bại: {e}")
    exit(1)

app = Flask(__name__)
import logging
log = logging.getLogger('werkzeug')
log.setLevel(logging.ERROR)

@app.route('/send', methods=['POST'])
def send_msg():
    data = request.json
    thread_id = data.get('thread_id') or data.get('threadId')
    message = data.get('message')
    thread_type = data.get('thread_type') or data.get('type')
    
    if not thread_id or not message:
        return jsonify({"error": "Missing thread_id or message"}), 400
        
    try:
        ttype = ThreadType.GROUP if "GROUP" in str(thread_type).upper() else ThreadType.USER
        msg = Message(text=message)
        client.send(msg, thread_id=thread_id, thread_type=ttype)
        print(f"📤 [Zalo Outgress] Đã gửi tới {thread_id}: {message}")
        return jsonify({"status": "success"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/create_group', methods=['POST'])
def create_group():
    data = request.json
    group_name = data.get('group_name')
    member_ids = data.get('member_ids', [])
    
    if not group_name or not member_ids:
        return jsonify({"error": "Missing group_name or member_ids"}), 400
        
    try:
        if hasattr(client, 'createGroup'):
            res = client.createGroup(name=group_name, memberIds=member_ids)
            print(f"👥 [Zalo Action] Đã tạo nhóm {group_name}")
            return jsonify({"status": "success", "result": res})
        else:
            return jsonify({"error": "zlapi version does not support createGroup"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/create_poll', methods=['POST'])
def create_poll():
    data = request.json
    thread_id = data.get('thread_id')
    question = data.get('question')
    options = data.get('options', [])
    
    if not thread_id or not question or not options:
        return jsonify({"error": "Missing thread_id, question, or options"}), 400
        
    try:
        if hasattr(client, 'createPoll'):
            res = client.createPoll(thread_id, question, options)
            print(f"📊 [Zalo Action] Đã tạo bình chọn trong nhóm {thread_id}")
            return jsonify({"status": "success", "result": res})
        else:
            return jsonify({"error": "zlapi version does not support createPoll"}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500

def run_flask():
    app.run(host='127.0.0.1', port=8001)

# Start Flask in background thread
threading.Thread(target=run_flask, daemon=True).start()

# Start Zalo Listener in main thread
print("👂 Đang lắng nghe tin nhắn...")
client.listen()
