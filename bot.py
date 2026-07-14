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
    return "Teddy Googletrans-v4 Bot is Running!"

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    app.run(host='0.0.0.0', port=port)

# --- Configuration ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
bot = telebot.TeleBot(BOT_TOKEN)

# Googletrans v4 Setup
translator = Translator()

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "👋 Hellow! Apnar `.pwn` file-ti upload korun. Ami Googletrans v4 diye perfect vabe English kore dibo (No API Key Required!).")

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

    # Scan all Russian text in double quotes
    pattern = r'"([^"]*[\u0400-\u04FF]+[^"]*)"'
    all_russian_strings = re.findall(pattern, content)
    
    # Filter UNIQUE strings to save time and avoid 429 rate limit
    unique_strings = list(set(all_russian_strings))
    total_unique = len(unique_strings)

    if total_unique == 0:
        bot.edit_message_text("✅ Ei file-e kono Russian line paowa jayni!", message.chat.id, status_msg.message_id)
        os.remove(input_path)
        return

    bot.edit_message_text(f"📊 Mot unique Russian line paowa geche: {total_unique} ti. Googletrans v4 diye start hocche...", message.chat.id, status_msg.message_id)

    translation_map = {}
    translated_count = 0

    # Loop through unique strings
    for idx, text in enumerate(unique_strings):
        try:
            # Googletrans v4 translation syntax
            result = translator.translate(text, src='ru', dest='en')
            translated = result.text
            
            # --- SA-MP Auto-Fixer ---
            # Fix spaces in format specifiers (e.g., "% s" -> "%s", "% d" -> "%d")
            translated = re.sub(r'%\s+([sddifxX])', r'%\1', translated)
            # Fix spaces in Color codes (e.g., "{ FFFFFF }" -> "{FFFFFF}")
            translated = re.sub(r'\{\s*([0-9A-Fa-f]{6})\s*\}', r'{\1}', translated)
            # Fix spaces in escape characters (e.g., "\ n" -> "\n")
            translated = translated.replace("\\ n", "\\n").replace("\\ t", "\\t")
            
            translation_map[text] = translated
            translated_count += 1
            
            # Every 25 lines update progress to user
            if idx % 25 == 0 or idx == total_unique - 1:
                bot.edit_message_text(f"⏳ Progress: {idx + 1}/{total_unique} unique lines translated...", message.chat.id, status_msg.message_id)
            
            # Safe short delay for google free tier scraping
            time.sleep(0.2)
            
        except Exception as e:
            # Fallback to original text if a specific line fails
            translation_map[text] = text
            time.sleep(1)

    bot.edit_message_text(f"✍️ Translation finished! Coder vitor {translated_count} ti line replace kora hocche...", message.chat.id, status_msg.message_id)
    
    # Safe replacement using the map
    def replace_callback(match):
        original_text = match.group(1)
        if original_text in translation_map:
            return f'"{translation_map[original_text]}"'
        return match.group(0)

    updated_content = re.sub(pattern, replace_callback, content)

    # Save to translated file
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(updated_content)

    bot.edit_message_text("🚀 Translation 100% complete! Uploading file to Telegram...", message.chat.id, status_msg.message_id)
    with open(output_path, 'rb') as f:
        bot.send_document(message.chat.id, f, caption=f"✅ Done! Googletrans v4 successfully translated {translated_count} unique lines.")
    
    # Cleanup files
    try:
        os.remove(input_path)
        os.remove(output_path)
    except:
        pass
    bot.delete_message(message.chat.id, status_msg.message_id)

if __name__ == "__main__":
    threading.Thread(target=run_web_server).start()
    print("[✓] Web Server Active for Render...")
    print("[✓] Bot is running on Googletrans v4...")
    bot.infinity_polling()
        
