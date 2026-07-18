import os
import urllib.parse
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response, PlainTextResponse
import telebot
from threading import Thread
import uvicorn

# Environment Variables থেকে টোকেন ও ডোমেইন নেওয়া
BOT_TOKEN = os.environ.get('BOT_TOKEN', '')
YOUR_DOMAIN = os.environ.get('YOUR_DOMAIN', 'https://livestate.onrender.com')

bot = telebot.TeleBot(BOT_TOKEN)
app = FastAPI()

# লোকাল সিডিএন ক্যাশ ডিরেক্টরি
CACHE_DIR = "cdn_cache"
os.makedirs(CACHE_DIR, exist_ok=True)

# Uptime Monitor-এর জন্য হোম রুট
@app.get("/", response_class=PlainTextResponse)
def home():
    return "LiveState CDN Bot is running without API ID/HASH!"

# টেলিগ্রাম ফাইল হ্যান্ডলার (English UI)
@bot.message_handler(content_types=['document', 'video', 'audio', 'photo'])
def handle_incoming_files(message):
    file_id = None
    file_name = "file"
    file_size = 0

    if message.document:
        file_id = message.document.file_id
        file_name = message.document.file_name
        file_size = message.document.file_size
    elif message.video:
        file_id = message.video.file_id
        file_name = "video.mp4"
        file_size = message.video.file_size
    elif message.audio:
        file_id = message.audio.file_id
        file_name = message.audio.file_name or "audio.mp3"
        file_size = message.audio.file_size
    elif message.photo:
        file_id = message.photo[-1].file_id
        file_name = "image.jpg"
        file_size = message.photo[-1].file_size

    # টেলিগ্রামের অফিশিয়াল ২০ MB লিমিট চেক
    if file_size > 20 * 1024 * 1024:
        bot.reply_to(message, "❌ **Error:** Without API_ID/HASH, Telegram limits files to **20 MB** maximum!")
        return

    encoded_name = urllib.parse.quote(file_name)
    direct_link = f"{YOUR_DOMAIN}/cdn/{file_id}/{encoded_name}"
    
    caption = (
        f"✅ **CDN Link Generated Successfully!**\n\n"
        f"🔗 **Link:** `{direct_link}`\n\n"
        f"⚡ *Info: Super-fast local cache enabled for your launcher.*"
    )
    bot.reply_to(message, caption, parse_mode='Markdown')

# 🚀 HIGH-SPEED CDN ENDPOINT (No API ID required)
@app.get("/cdn/{file_id}/{file_name}")
def serve_cdn_file(file_id: str, file_name: str):
    cache_path = os.path.join(CACHE_DIR, f"{file_id}_{file_name}")

    # ১. ক্যাশ হিট: ফাইল অলরেডি সার্ভারে থাকলে সাথে সাথে ডেলিভারি (Saves Time)
    if os.path.exists(cache_path):
        with open(cache_path, "rb") as f:
            data = f.read()
        media_type = "application/json" if file_name.lower().endswith('.json') else "application/octet-stream"
        disposition = "inline" if file_name.lower().endswith('.json') else "attachment"
        return Response(content=data, media_type=media_type, headers={"Content-Disposition": f'{disposition}; filename="{file_name}"'})

    # ২. ক্যাশ মিস: ফাইলটি টেলিগ্রাম থেকে নামিয়ে ক্যাশ করবে, তারপর ইউজারকে দেবে
    try:
        file_info = bot.get_file(file_id)
        file_path = file_info.file_path
        telegram_file_url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}"
        
        res = requests.get(telegram_file_url)
        if res.status_code == 200:
            with open(cache_path, "wb") as f:
                f.write(res.content)
            
            media_type = "application/json" if file_name.lower().endswith('.json') else "application/octet-stream"
            disposition = "inline" if file_name.lower().endswith('.json') else "attachment"
            return Response(content=res.content, media_type=media_type, headers={"Content-Disposition": f'{disposition}; filename="{file_name}"'})
        else:
            raise HTTPException(status_code=400, detail="Failed to fetch file from Telegram.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# ব্যাকগ্রাউন্ডে বট পোলিং চালুর ফাংশন
def run_bot():
    bot.infinity_polling()

# থ্রেড দিয়ে বট চালু করা
Thread(target=run_bot, daemon=True).start()

if __name__ == '__main__':
    # Render অটোমেটিক $PORT অ্যাসাইন করে
    port = int(os.environ.get('PORT', 8080))
    uvicorn.run(app, host='0.0.0.0', port=port)
        
