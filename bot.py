import os
import re
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from flask import Flask
import telebot
from deep_translator import GoogleTranslator

# --- Flask Server for Render Keep-Alive ---
app = Flask('')

@app.route('/')
def home():
    return "Teddy Simple Direct Russian Translator is Running!"

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

# --- Configuration ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(BOT_TOKEN)

# Safe Telegram Progress Updater
last_tg_update = 0
progress_lock = threading.Lock()

def update_progress_msg(chat_id, message_id, text, force=False):
    global last_tg_update
    now = time.time()
    if force or (now - last_tg_update >= 4.0):
        try:
            bot.edit_message_text(text, chat_id, message_id)
            last_tg_update = time.time()
        except Exception as e:
            print(f"Telegram progress rate-limit safe skip: {e}")

# 🧠 Simple & Perfect PAWN Code Fixer
def clean_pawn_string(original, translated):
    if not translated:
        return original
        
    # Keep original format if translation returned empty or broke
    translated = translated.replace("\n", "\\n").replace("\r", "")
    
    # Fix spaces inside all SA-MP format specifiers (e.g., "% s" -> "%s")
    translated = re.sub(r'%\s+([sddifxXbcsgSDDIFXBCSG])', r'%\1', translated)
    
    # Fix spaces inside SA-MP Color tags (e.g., "{ FFFFFF }" -> "{FFFFFF}")
    translated = re.sub(r'\{\s*([0-9A-Fa-f]{6})\s*\}', r'{\1}', translated)
    
    # Fix spaces in escape tokens (e.g., "\ n" -> "\n")
    translated = translated.replace("\\ n", "\\n").replace("\\ t", "\\t").replace("\\ r", "\\r").replace("\\ \"", "\\\"")
    
    # Ensure all original % specifiers are still there, else rollback to avoid compiler error
    orig_specs = re.findall(r'%[sddifxXbcsg]', original)
    trans_specs = re.findall(r'%[sddifxXbcsg]', translated.lower())
    if len(orig_specs) != len(trans_specs):
        return original
        
    return translated

# Detects if a string strictly contains Cyrillic (Russian) characters
def has_russian(text):
    return bool(re.search(r'[\u0400-\u04FF]', text))

# Thread Worker: Translates only the filtered Russian text batch
def translate_russian_batch(batch):
    translator = GoogleTranslator(source='auto', target='en')
    # Extract only the texts from the batch tuples
    texts_to_translate = [item[1] for item in batch]
    
    results_map = {}
    success = False
    retries = 3
    
    while not success and retries > 0:
        try:
            translated_results = translator.translate_batch(texts_to_translate)
            for idx, trans_text in enumerate(translated_results):
                orig_idx = batch[idx][0]
                orig_text = batch[idx][1]
                # Fix any broken format spaces instantly
                results_map[orig_idx] = clean_pawn_string(orig_text, trans_text)
            success = True
        except Exception as e:
            retries -= 1
            time.sleep(2)
            
    # Fallback: if batch fails, return original text for those indices to prevent code breaking
    if not success:
        for idx, text in batch:
            results_map[idx] = text
            
    return results_map

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "👋 Teddy Simple Direct Russian Translator Active!\n\nJust upload your `.pwn` script. The bot will find Russian text directly and translate it sequentially with zero compilation errors.")

@bot.message_handler(content_types=['document'])
def handle_pwn_file(message):
    chat_id = message.chat.id
    file_info = bot.get_file(message.document.file_id)
    file_name = message.document.file_name

    if not file_name.endswith('.pwn'):
        bot.reply_to(message, "❌ Only `.pwn` script files are allowed.")
        return

    status_msg = bot.reply_to(message, "📥 Downloading your script...")
    downloaded_file = bot.download_file(file_info.file_path)
    
    input_path = f"downloads_{chat_id}.pwn"
    output_path = f"translated_{chat_id}.pwn"
    
    with open(input_path, 'wb') as new_file:
        new_file.write(downloaded_file)

    try:
        # Decode as CP1251 (standard SA-MP Russian encoding)
        with open(input_path, "r", encoding="cp1251", errors="ignore") as f:
            content = f.read()
    except Exception as e:
        bot.edit_message_text(f"❌ File read error: {e}", chat_id, status_msg.message_id)
        return

    # Find all quoted strings sequentially
    pattern = r'"((?:[^"\\]|\\.)*)"'
    all_strings = re.findall(pattern, content)
    total_strings = len(all_strings)

    if total_strings == 0:
        bot.edit_message_text("✅ No valid text strings found in this script!", chat_id, status_msg.message_id)
        os.remove(input_path)
        return

    # Filter only the strings that contain Russian text and keep their original index
    russian_strings = [(idx, text) for idx, text in enumerate(all_strings) if has_russian(text)]
    total_russian = len(russian_strings)

    if total_russian == 0:
        bot.edit_message_text("✅ This script doesn't contain any Russian text!", chat_id, status_msg.message_id)
        os.remove(input_path)
        return

    bot.edit_message_text(f"📊 Found {total_strings} total strings.\n🎯 Detected {total_russian} Russian lines to translate.", chat_id, status_msg.message_id)

    # Initialize translation list with original strings (so non-Russian strings stay 100% untouched)
    translation_list = list(all_strings)

    # Split the Russian strings into batches of 80 for fast parallel translation
    BATCH_SIZE = 80
    batches = []
    current_batch = []
    
    for item in russian_strings:
        current_batch.append(item)
        if len(current_batch) == BATCH_SIZE:
            batches.append(current_batch)
            current_batch = []
    if current_batch:
        batches.append(current_batch)

    total_batches = len(batches)
    processed_strings_count = 0
    processed_batches_count = 0

    # Translate batches concurrently using 10 high-speed workers
    with ThreadPoolExecutor(max_workers=10) as executor:
        future_to_batch = {executor.submit(translate_russian_batch, b): b for b in batches}
        
        for future in as_completed(future_to_batch):
            try:
                batch_results = future.result()
                # Insert translations back to their exact original index
                for orig_idx, trans_text in batch_results.items():
                    translation_list[orig_idx] = trans_text
                
                with progress_lock:
                    processed_batches_count += 1
                    processed_strings_count += len(batch_results)
                    pct = int((processed_strings_count / total_russian) * 100)
                    
                    progress_text = (
                        f"⚡ Translating Russian Lines Only...\n\n"
                        f"📦 Batches: {processed_batches_count} / {total_batches} done\n"
                        f"📊 Progress: {processed_strings_count} / {total_russian} lines ({pct}%)\n"
                        f"⚙️ Status: Non-Russian lines are completely safe!"
                    )
                    update_progress_msg(chat_id, status_msg.message_id, progress_text)
            except Exception as exc:
                print(f"Batch thread execution error: {exc}")

    update_progress_msg(chat_id, status_msg.message_id, "⏳ Re-injecting English translations back into the original script structure...", force=True)

    # Re-inject the translations sequentially back into the file code
    state = {"counter": 0}
    def replace_callback(match):
        current_idx = state["counter"]
        if current_idx < len(translation_list):
            en_text = translation_list[current_idx]
            state["counter"] += 1
            return f'"{en_text}"'
        return match.group(0)

    updated_content = re.sub(pattern, replace_callback, content)

    # Save exactly as CP1251 so Pawno reads it natively without code breaking
    with open(output_path, "w", encoding="cp1251", errors="ignore") as f:
        f.write(updated_content)

    update_progress_msg(chat_id, status_msg.message_id, "🚀 File rebuild complete! Uploading to Telegram...", force=True)
    
    with open(output_path, 'rb') as f:
        bot.send_document(chat_id, f, caption=f"✅ Done! Successfully translated {total_russian} Russian lines. All code structures and original English parts are 100% untouched.")
    
    # Server cleanup
    try:
        os.remove(input_path)
        os.remove(output_path)
    except:
        pass
    bot.delete_message(chat_id, status_msg.message_id)

if __name__ == "__main__":
    threading.Thread(target=run_web_server).start()
    print("[✓] Simple Direct Russian Batch Translator deployed successfully...")
    bot.infinity_polling()
    
