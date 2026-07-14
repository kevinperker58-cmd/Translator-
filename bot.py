import os
import re
import time
import threading
from flask import Flask
import telebot
from deep_translator import GoogleTranslator

# --- Flask Server for Render ---
app = Flask('')

@app.route('/')
def home():
    return "Teddy Deep Sequential Translator Bot is Running!"

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

# --- Configuration ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(BOT_TOKEN)

# Initialize Deep Translator (Russian to English)
translator = GoogleTranslator(source='ru', target='en')

# Safe Telegram Progress Updater (Prevents 429 Telegram Block)
last_tg_update = 0

def update_progress_msg(chat_id, message_id, text, force=False):
    global last_tg_update
    now = time.time()
    if force or (now - last_tg_update >= 3):
        try:
            bot.edit_message_text(text, chat_id, message_id, parse_mode="Markdown")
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
    bot.reply_to(message, "👋 Hellow! Apnar `.pwn` file-ti upload korun. Ami `deep-translator` diye shuru theke sesh porjonto line-by-line perfect vabe English kore dibo (No unique filter, pure progress tracking!).")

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
        # CP1251 is standard for Russian SA-MP files
        with open(input_path, "r", encoding="cp1251", errors="ignore") as f:
            content = f.read()
    except Exception as e:
        bot.edit_message_text(f"❌ File read error: {e}", message.chat.id, status_msg.message_id)
        return

    # Scan all Russian strings inside double quotes (Keeps sequences and duplicates)
    pattern = r'"([^"]*[\u0400-\u04FF]+[^"]*)"'
    all_russian_strings = re.findall(pattern, content)
    total_strings = len(all_russian_strings)

    if total_strings == 0:
        bot.edit_message_text("✅ Ei file-e kono Russian line paowa jayni!", message.chat.id, status_msg.message_id)
        os.remove(input_path)
        return

    bot.edit_message_text(f"📊 Total {total_strings} Russian lines detected.\n🚀 Line-by-line deep translation starting...", message.chat.id, status_msg.message_id)

    translation_list = []

    # Pure sequential line-by-line processing loop
    for idx, ru_text in enumerate(all_russian_strings):
        success = False
        retries = 5
        translated_line = ru_text
        
        while not success and retries > 0:
            try:
                if ru_text.strip():
                    translated_line = translator.translate(ru_text)
                else:
                    translated_line = ru_text
                success = True
            except Exception as e:
                retries -= 1
                print(f"Error at line {idx+1}: {e}. Retrying in 4 seconds...")
                time.sleep(4) # Waiting to avoid IP ban if API gets stressed

        # Clean SA-MP text formatting
        cleaned_line = clean_translated_text(translated_line)
        translation_list.append(cleaned_line)
        
        # Live Progress Screen with details
        pct = int(((idx + 1) / total_strings) * 100)
        progress_text = (
            f"⏳ *Translating Line-by-Line...*\n\n"
            f"📊 Progress: {idx + 1}/{total_strings} lines ({pct}%)\n"
            f"📥 Original: `{ru_text[:35]}`\n"
            f"📤 English: `{cleaned_line[:35]}`"
        )
        update_progress_msg(message.chat.id, status_msg.message_id, progress_text)
        
        # Human-like safe delay so Google doesn't block the server IP
        time.sleep(0.4)

    # Final file assembly notification
    update_progress_msg(
        message.chat.id, 
        status_msg.message_id, 
        f"⏳ Almost complete! Injecting all {total_strings} translated lines back to the `.pwn` file...", 
        force=True
    )
    
    # Match precise injection using state counter
    state = {"counter": 0}
    def replace_callback(match):
        current_idx = state["counter"]
        if current_idx < len(translation_list):
            en_text = translation_list[current_idx]
            state["counter"] += 1
            return f'"{en_text}"'
        return match.group(0)

    updated_content = re.sub(pattern, replace_callback, content)

    # Save output as safe UTF-8
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(updated_content)

    update_progress_msg(
        message.chat.id, 
        status_msg.message_id, 
        "🚀 Translation finished! Delivering your file...", 
        force=True
    )
    
    with open(output_path, 'rb') as f:
        bot.send_document(message.chat.id, f, caption=f"✅ Successfully translated all {total_strings} lines sequentially from start to end!")
    
    # Cleanup files from server
    try:
        os.remove(input_path)
        os.remove(output_path)
    except:
        pass
    bot.delete_message(message.chat.id, status_msg.message_id)

if __name__ == "__main__":
    threading.Thread(target=run_web_server).start()
    print("[✓] Deep Sequential Line-by-Line Bot is running...")
    bot.infinity_polling()
        
