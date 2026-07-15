import os
import re
import time
import threading
from flask import Flask
import telebot
from deep_translator import GoogleTranslator

# --- Flask Server for Render Keep-Alive ---
app = Flask('')

@app.route('/')
def home():
    return "Teddy Ultra-Fast Batch Translator Bot is Running!"

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

# --- Configuration ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(BOT_TOKEN)

# Initialize Deep Translator (Auto detect language to English)
translator = GoogleTranslator(source='auto', target='en')

# Safe Telegram Progress Updater (Prevents Telegram 429 Flood Control)
last_tg_update = 0

def update_progress_msg(chat_id, message_id, text, force=False):
    global last_tg_update
    now = time.time()
    if force or (now - last_tg_update >= 3.5):
        try:
            bot.edit_message_text(text, chat_id, message_id)
            last_tg_update = time.time()
        except Exception as e:
            print(f"Telegram text update skipped: {e}")

# Ultimate PAWN Compile-Safe Fixer
def clean_and_validate_pawn(original, translated):
    if not translated:
        return original
        
    # 1. Fix literal newlines that break PAWN syntax completely
    translated = translated.replace("\n", "\\n").replace("\r", "")
    
    # 2. Fix spaces inside format specifiers (e.g., "% s" -> "%s", "% d" -> "%d")
    translated = re.sub(r'%\s+([sddifxXbcsg])', r'%\1', translated)
    
    # 3. Fix spaces in SA-MP Color codes (e.g., "{ FFFFFF }" -> "{FFFFFF}")
    translated = re.sub(r'\{\s*([0-9A-Fa-f]{6})\s*\}', r'{\1}', translated)
    
    # 4. Fix spaces in escape characters (e.g., "\ n" -> "\n", "\ t" -> "\t")
    translated = translated.replace("\\ n", "\\n").replace("\\ t", "\\t").replace("\\ r", "\\r")
    
    # 5. Compile Safety Check: Format specifier count check
    orig_specs = re.findall(r'%[sddifxXbcsg]', original)
    trans_specs = re.findall(r'%[sddifxXbcsg]', translated)
    
    # If specifier count doesn't match, fallback to original to prevent compile error
    if len(orig_specs) != len(trans_specs):
        return original
        
    return translated

def needs_translation(text):
    # Performance Optimizer: Only translate if it contains Russian or English letters.
    # If it's just pure numbers, spaces, or symbols like "%s", skip to save massive time.
    return bool(re.search(r'[a-zA-Z\u0400-\u04FF]', text))

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "👋 Hellow! Apnar boro `.pwn` file-ti pathan. Ami 100% full scan kore shob line Ultra-Fast Batch system-e English kore dibo.")

@bot.message_handler(content_types=['document'])
def handle_pwn_file(message):
    file_info = bot.get_file(message.document.file_id)
    file_name = message.document.file_name

    if not file_name.endswith('.pwn'):
        bot.reply_to(message, "❌ Sudu `.pwn` format er file accept kora hoy.")
        return

    status_msg = bot.reply_to(message, "📥 Large File download kora hocche, ektu apekka korun...")
    downloaded_file = bot.download_file(file_info.file_path)
    
    input_path = f"downloads_{message.chat.id}.pwn"
    output_path = f"translated_{message.chat.id}.pwn"
    
    with open(input_path, 'wb') as new_file:
        new_file.write(downloaded_file)

    try:
        # Using CP1251 for handling legacy SA-MP Russian characters properly
        with open(input_path, "r", encoding="cp1251", errors="ignore") as f:
            content = f.read()
    except Exception as e:
        bot.edit_message_text(f"❌ File read error: {e}", message.chat.id, status_msg.message_id)
        return

    # Advanced Regex: Scans ALL strings inside double quotes sequentially (English + Russian)
    pattern = r'"((?:[^"\\]|\\.)*)"'
    all_strings = re.findall(pattern, content)
    total_strings = len(all_strings)

    if total_strings == 0:
        bot.edit_message_text("✅ Ei file-e kono text line paowa jayni!", message.chat.id, status_msg.message_id)
        os.remove(input_path)
        return

    bot.edit_message_text(f"📊 Total {total_strings} lines scanned successfully.\n⚡ Ultra-Fast Batch Translation starting...", message.chat.id, status_msg.message_id)

    translation_list = [None] * total_strings
    BATCH_SIZE = 80  # Process 80 lines in a single fast request!

    # Process all lines sequentially using fast batching
    for i in range(0, total_strings, BATCH_SIZE):
        batch_slice = all_strings[i : i + BATCH_SIZE]
        
        to_translate = []
        indices = []
        
        for offset, text in enumerate(batch_slice):
            global_idx = i + offset
            if needs_translation(text):
                to_translate.append(text)
                indices.append(global_idx)
            else:
                # Keep original for pure format keys/numbers to remain 100% compile safe
                translation_list[global_idx] = text 

        if to_translate:
            success = False
            retries = 3
            while not success and retries > 0:
                try:
                    # Translate the whole list of 80 strings at once
                    results = translator.translate_batch(to_translate)
                    
                    for idx, trans_text in enumerate(results):
                        g_idx = indices[idx]
                        orig_text = all_strings[g_idx]
                        cleaned = clean_and_validate_pawn(orig_text, trans_text)
                        translation_list[g_idx] = cleaned
                        
                    success = True
                except Exception as e:
                    retries -= 1
                    print(f"Batch error at index {i}: {e}. Retrying...")
                    time.sleep(3)
            
            if not success:
                # If batch fails completely after retries, keep original lines safely
                for g_idx in indices:
                    translation_list[g_idx] = all_strings[g_idx]

        # Update Live Progress Safely to Telegram Screen
        current_done = min(i + BATCH_SIZE, total_strings)
        pct = int((current_done / total_strings) * 100)
        progress_text = (
            f"⚡ Fast Batch Translating (No Unique Filter)...\n\n"
            f"📊 Progress: {current_done}/{total_strings} strings processed ({pct}%)\n"
            f"🚀 Status: Running smooth, please wait..."
        )
        update_progress_msg(message.chat.id, status_msg.message_id, progress_text)
        
        # Micro sleep between batches to avoid IP spam blocking
        time.sleep(0.3)

    update_progress_msg(
        message.chat.id, 
        status_msg.message_id, 
        f"⏳ Injection started! Re-assembling all {total_strings} lines back into the script...", 
        force=True
    )
    
    # Absolute positional token replacement mapping
    state = {"counter": 0}
    def replace_callback(match):
        current_idx = state["counter"]
        if current_idx < len(translation_list):
            en_text = translation_list[current_idx]
            state["counter"] += 1
            # Handle potential None type fallbacks safely
            if en_text is None:
                en_text = match.group(1)
            return f'"{en_text}"'
        return match.group(0)

    updated_content = re.sub(pattern, replace_callback, content)

    # Save output using standard native encoding for compile compatibility
    with open(output_path, "w", encoding="cp1251", errors="ignore") as f:
        f.write(updated_content)

    update_progress_msg(
        message.chat.id, 
        status_msg.message_id, 
        "🚀 Finished! Preparing download link...", 
        force=True
    )
    
    with open(output_path, 'rb') as f:
        bot.send_document(message.chat.id, f, caption=f"✅ Done! Successfully processed all {total_strings} lines sequentially with full compile safety.")
    
    # Server cleanups
    try:
        os.remove(input_path)
        os.remove(output_path)
    except:
        pass
    bot.delete_message(message.chat.id, status_msg.message_id)

if __name__ == "__main__":
    threading.Thread(target=run_web_server).start()
    print("[✓] Ultra-Fast Sequential Batch Bot is active...")
    bot.infinity_polling()
    
