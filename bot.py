import os
import threading
from http.server import SimpleHTTPRequestHandler, HTTPServer
import telebot
from config import TELEGRAM_BOT_TOKEN
from utils import split_into_chunks
from translator import translate_chunks
import time

# --- Render এর জন্য ডামি ওয়েব সার্ভার ---
def run_dummy_server():
    # Render নিজে থেকেই একটি PORT এনভায়রনমেন্ট ভ্যারিয়েবল দেয়, না থাকলে default 8080
    port = int(os.environ.get("PORT", 8080))
    server_address = ("", port)
    
    class DummyHandler(SimpleHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            self.wfile.write(b"Bot is alive and running!")

    httpd = HTTPServer(server_address, DummyHandler)
    print(f"Dummy server started on port {port} for Render health check...")
    httpd.serve_forever()
# ----------------------------------------

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "Привет! আমাকে যেকোনো রাশিয়ান টেক্সট পাঠান, আমি কোনো লাইন বাদ না দিয়ে সম্পূর্ণ ইংলিশে অনুবাদ করে দেব।")

@bot.message_handler(func=lambda message: True)
def handle_translation(message):
    user_text = message.text
    processing_msg = bot.reply_to(message, "অনুবাদ করা হচ্ছে... সময় নিয়ে প্রতিটি লাইন নিখুঁতভাবে চেক করা হচ্ছে। অনুগ্রহ করে অপেক্ষা করুন।")
    
    chunks = split_into_chunks(user_text, chunk_size=30)
    final_translations = []

    for index, chunk in enumerate(chunks):
        translated_chunk = translate_chunks(chunk)
        final_translations.extend(translated_chunk)
        
        if index < len(chunks) - 1:
            time.sleep(2) 

    output_text = "\n".join(final_translations)
    
    if len(output_text) > 4000:
        for x in range(0, len(output_text), 4000):
            bot.send_message(message.chat.id, output_text[x:x+4000])
    else:
        bot.send_message(message.chat.id, output_text)
        
    try:
        bot.delete_message(message.chat.id, processing_msg.message_id)
    except Exception as e:
        print(f"Error deleting message: {e}")

if __name__ == "__main__":
    # মেইন বট চলার আগে ব্যাকগ্রাউন্ড থ্রেডে ডামি সার্ভারটি চালু করা হচ্ছে
    threading.Thread(target=run_dummy_server, daemon=True).start()
    
    print("Bot is starting polling...")
    bot.infinity_polling()
    
