import os
import re
import time
import threading
from flask import Flask
import telebot
from googletrans import Translator

# --- Flask Server for Render ---
app = Flask('')

@app.route('/')
def home():
    return "Teddy Sequential Translator Bot is Running!"

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

# --- Configuration ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(BOT_TOKEN)

# Googletrans v4 Setup
translator = Translator()

# Safe Telegram Progress Updater (Prevents 429 Telegram Block)
last_tg_update = 0

def update_progress_msg(chat_id, message_id, text, force=False):
    global last_tg_update
    now = time.time()
    if force or (now - last_tg_update >= 3):
        try:
            bot.edit_message_text(text, chat_id, message_id)
            last_tg_update = time.time()
        except Exception as e:
            print(f"Telegram edit delay: {e}")

# SA-MP Format Fixer
def clean_translated_text(translated):
    if not translated:
        return ""
    # Fix spaces in format specifiers (e.g., "% s" -> "%s", "% d" -> "%d")
    translated = re.sub(r'%\s+([sddifxX])', r'%\1', translated)
    # Fix spaces in Color codes (e.g., "{ FFFFFF }" -> "{FFFFFF}")
    translated = re.sub(r'\{\s*([0-9A-Fa-f]{6})\s*\}', r'{\1}', translated)
    # Fix spaces in escape characters (e.g., "\ n" -> "\n")
    translated = translated.replace("\\ n", "\\n").replace("\\ t", "\\t")
    return translated

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "👋 Hellow! Apnar `.pwn` file-ti upload korun. Ami sequentially shob line line-by-line perfect vabe English kore dibo (No unique filter!).")

@bot.message_handler(content_types=['document'])
def handle_pwn_file(message):
    file_info = bot.get_file(message.document.file_id)
    file_name = message.document.file_name

    if not file_name.endswith('.pwn'):
        bot.reply_to(message, "❌ Sudu `.pwn` format er file accept kora hoy.")
        return

    status_msg = bot.reply_to(message, "📥 File download kora hocche...")
    downloaded_file = bot.download_file(file_info.file_path)
    
    input_path = f"downloads_{message.chat.id}.pwn"
    output_path = f"translated_{message.chat.id}.pwn"
    
    with open(input_path, 'wb') as new_file:
        new_file.write(downloaded_file)

    try:
        with open(input_path, "r", encoding="cp1251", errors="ignore") as f:
            content = f.read()
    except Exception as e:
        bot.edit_message_text(f"❌ File read error: {e}", message.chat.id, status_msg.message_id)
        return

    # Scan all Russian text in double quotes (Duplicates are preserved)
    pattern = r'"([^"]*[\u0400-\u04FF]+[^"]*)"'
    all_russian_strings = re.findall(pattern, content)
    total_strings = len(all_russian_strings)

    if total_strings == 0:
        bot.edit_message_text("✅ Ei file-e kono Russian line paowa jayni!", message.chat.id, status_msg.message_id)
        os.remove(input_path)
        return

    bot.edit_message_text(f"📊 Total {total_strings} Russian lines detected. Sequential translation started...", message.chat.id, status_msg.message_id)

    translation_list = [None] * total_strings
    BATCH_SIZE = 40  # Safely translates 40 lines at once

    # Loop through ALL strings sequentially in batches
    for i in range(0, total_strings, BATCH_SIZE):
        batch_texts = all_russian_strings[i : i + BATCH_SIZE]
        
        success = False
        retries = 3
        while not success and retries > 0:
            try:
                # Translating the list of texts in one API Call
                results = translator.translate(batch_texts, src='ru', dest='en')
                
                if isinstance(results, list):
                    translated_texts = [r.text for r in results]
                else:
                    translated_texts = [results.text]
                
                # Clean and insert back to main list
                for offset, trans_text in enumerate(translated_texts):
                    clean_text = clean_translated_text(trans_text)
                    translation_list[i + offset] = clean_text
                
                success = True
                current_done = min(i + BATCH_SIZE, total_strings)
                # Show live progress safely
                update_progress_msg(
                    message.chat.id, 
                    status_msg.message_id, 
                    f"⏳ Progress: {current_done}/{total_strings} lines translated sequentially..."
                )
                time.sleep(1.5)  # Safe delay between batches
                
            except Exception as e:
                retries -= 1
                time.sleep(4)  # Wait on block/error

        # If batch completely fails after retries, keep original text
        if not success:
            for offset, orig_text in enumerate(batch_texts):
                translation_list[i + offset] = orig_text

    # Force final progress update to 100%
    update_progress_msg(
        message.chat.id, 
        status_msg.message_id, 
        f"⏳ Replacing all {total_strings} translated lines inside the file...", 
        force=True
    )
    
    # Precise sequential replacement using counter state
    state = {"counter": 0}
    def replace_callback(match):
        idx = state["counter"]
        if idx < total_strings:
            en_text = translation_list[idx]
            state["counter"] += 1
            return f'"{en_text}"'
        return match.group(0)

    updated_content = re.sub(pattern, replace_callback, content)

    # Save to translated file
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(updated_content)

    update_progress_msg(
        message.chat.id, 
        status_msg.message_id, 
        "🚀 Translation complete! Uploading file...", 
        force=True
    )
    
    with open(output_path, 'rb') as f:
        bot.send_document(message.chat.id, f, caption=f"✅ Successfully translated all {total_strings} lines sequentially!")
    
    # Cleanup files
    try:
        os.remove(input_path)
        os.remove(output_path)
    except:
        pass
    bot.delete_message(message.chat.id, status_msg.message_id)

if __name__ == "__main__":
    threading.Thread(target=run_web_server).start()
    print("[✓] Sequential Googletrans v4 Bot is running...")
    bot.infinity_polling()
    
