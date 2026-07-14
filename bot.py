import os
import re
import time
import json
import threading
from flask import Flask
import telebot
import google.generativeai as genai

# --- Flask Server for Render Health Check ---
app = Flask('')

@app.route('/')
def home():
    return "Teddy Translator Bot is Running!"

def run_web_server():
    # Render automatically provides PORT env variable
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

# --- Configuration from Environment Variables ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# Library Setup
bot = telebot.TeleBot(BOT_TOKEN)
genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel(
    model_name="gemini-1.5-flash",
    generation_config={"response_mime_type": "application/json"}
)

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "👋 Hellow! Apnar SA-MP/CRMP `.pwn` file-ti ekhabe upload korun. Ami ota line-by-line perfect vabe English kore dibo.")

@bot.message_handler(content_types=['document'])
def handle_pwn_file(message):
    file_info = bot.get_file(message.document.file_id)
    file_name = message.document.file_name

    if not file_name.endswith('.pwn'):
        bot.reply_to(message, "❌ Dukkhto! Sudu `.pwn` format er file accept kora hoy.")
        return

    status_msg = bot.reply_to(message, "📥 File download kora hocche, ektu opekka korun...")
    
    downloaded_file = bot.download_file(file_info.file_path)
    
    input_path = f"downloads_{message.chat.id}.pwn"
    output_path = f"translated_{message.chat.id}.pwn"
    
    with open(input_path, 'wb') as new_file:
        new_file.write(downloaded_file)

    bot.edit_message_text("🔍 File scan kora hocche ebong Russian line khunja hocche...", message.chat.id, status_msg.message_id)
    
    try:
        with open(input_path, "r", encoding="cp1251", errors="ignore") as f:
            content = f.read()
    except Exception as e:
        bot.edit_message_text(f"❌ File porte somossa: {e}", message.chat.id, status_msg.message_id)
        return

    pattern = r'"([^"]*[\u0400-\u04FF]+[^"]*)"'
    all_russian_strings = re.findall(pattern, content)
    total_strings = len(all_russian_strings)

    if total_strings == 0:
        bot.edit_message_text("✅ Ei file-e kono Russian line paowa jayni!", message.chat.id, status_msg.message_id)
        os.remove(input_path)
        return

    bot.edit_message_text(f"📊 Mot {total_strings}ti Russian line paowa geche. Gemini diye translation shuru hocche...", message.chat.id, status_msg.message_id)

    payload_list = [{"id": idx, "text": text} for idx, text in enumerate(all_russian_strings)]
    translation_list = [None] * total_strings
    BATCH_SIZE = 250

    for i in range(0, total_strings, BATCH_SIZE):
        batch = payload_list[i:i+BATCH_SIZE]
        
        prompt = f"""
        You are an expert translator for SA-MP (San Andreas Multiplayer) server scripts.
        Translate the 'text' field of each object in the following JSON array from Russian to English.
        CRITICAL RULES:
        1. DO NOT translate or modify SA-MP color codes (e.g., {{FF0000}}, {{FFFFFF}}).
        2. DO NOT modify format specifiers (%s, %d, %i).
        3. Keep escape characters (\\n, \\t) exactly as they are.
        4. Return response strictly as JSON array of objects with same 'id'.
        
        JSON array: {json.dumps(batch, ensure_ascii=False)}
        """
        
        success = False
        retries = 3
        while not success and retries > 0:
            try:
                response = model.generate_content(prompt)
                translated_batch = json.loads(response.text)
                
                for item in translated_batch:
                    item_id = item.get("id")
                    translated_text = item.get("text")
                    if item_id is not None and item_id < total_strings:
                        translation_list[item_id] = translated_text
                
                success = True
                current_done = min(i+BATCH_SIZE, total_strings)
                bot.edit_message_text(f"⏳ Progress: {current_done}/{total_strings} line somponno...", message.chat.id, status_msg.message_id)
                time.sleep(4)
                
            except Exception as e:
                retries -= 1
                time.sleep(6)

    for idx in range(total_strings):
        if translation_list[idx] is None:
            translation_list[idx] = all_russian_strings[idx]

    bot.edit_message_text("✍️ Coder bhetor English text replace kora hocche...", message.chat.id, status_msg.message_id)
    
    state = {"counter": 0}
    def replace_callback(match):
        idx = state["counter"]
        if idx < total_strings:
            en_text = translation_list[idx]
            state["counter"] += 1
            return f'"{en_text}"'
        return match.group(0)

    updated_content = re.sub(pattern, replace_callback, content)

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(updated_content)

    bot.edit_message_text("🚀 Translation sesh! File upload hocche...", message.chat.id, status_msg.message_id)
    with open(output_path, 'rb') as f:
        bot.send_document(message.chat.id, f, caption="✅ Apnar English file ready!")
    
    os.remove(input_path)
    os.remove(output_path)
    bot.delete_message(message.chat.id, status_msg.message_id)

if __name__ == "__main__":
    # Start the web server thread for Render health check
    threading.Thread(target=run_web_server).start()
    print("[✓] Web server started for Render uptime...")
    
    # Start the bot telegram polling
    print("[✓] Telegram Bot is running...")
    bot.infinity_polling()
        
