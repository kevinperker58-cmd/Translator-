import os
import json
import urllib.parse
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from pyrogram import Client, filters
from pyrogram.types import Message
from contextlib import asynccontextmanager

# Get credentials from Environment Variables
API_ID = int(os.environ.get('API_ID', '0'))
API_HASH = os.environ.get('API_HASH', '')
BOT_TOKEN = os.environ.get('BOT_TOKEN', '')
YOUR_DOMAIN = os.environ.get('YOUR_DOMAIN', 'https://livestate.onrender.com')

# 200 MB Limit
MAX_FILE_SIZE = 200 * 1024 * 1024 

# Local Cache Directory inside Render server
CACHE_DIR = "cdn_cache"
os.makedirs(CACHE_DIR, exist_ok=True)

bot = Client("livestate_bot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)

@asynccontextmanager
async def lifespan(app: FastAPI):
    await bot.start()
    yield
    await bot.stop()

app = FastAPI(lifespan=lifespan)

# Home route for Uptime Monitor
@app.get("/", response_class=PlainTextResponse)
async def home():
    return "LiveState CDN Server is running perfectly!"

# Bot File Handler
@bot.on_message(filters.document | filters.video | filters.audio | filters.photo)
async def handle_incoming_files(client, message: Message):
    file_name = "file"
    file_size = 0

    if message.document:
        file_name = message.document.file_name
        file_size = message.document.file_size
    elif message.video:
        file_name = "video.mp4"
        file_size = message.video.file_size
    elif message.audio:
        file_name = message.audio.file_name or "audio.mp3"
        file_size = message.audio.file_size
    elif message.photo:
        file_name = "image.jpg"
        file_size = message.photo.file_size

    if file_size > MAX_FILE_SIZE:
        await message.reply_text("❌ **File too large!** Please send a file under 200 MB.")
        return

    encoded_name = urllib.parse.quote(file_name)
    
    # URL pointing to our local CDN endpoint
    direct_link = f"{YOUR_DOMAIN}/cdn/{message.chat.id}/{message.id}/{encoded_name}"
    
    caption = (
        f"✅ **CDN Link Generated Successfully!**\n\n"
        f"🔗 **Link:** `{direct_link}`\n\n"
        f"⚡ *Info: This link uses high-speed local caching. The first request caches the file on our server for instant future responses.*"
    )
    await message.reply_text(caption, disable_web_page_preview=True, parse_mode='Markdown')

# 🚀 HIGH-SPEED CDN ENDPOINT
@app.get("/cdn/{chat_id}/{message_id}/{file_name}")
async def serve_cdn_file(chat_id: int, message_id: int, file_name: str):
    # Unique local path for the file based on Telegram Message ID
    cache_path = os.path.join(CACHE_DIR, f"{message_id}_{file_name}")
    
    # 🌟 CACHE HIT: If file already exists locally, serve it instantly! (Super Fast)
    if os.path.exists(cache_path):
        if file_name.lower().endswith('.json'):
            return FileResponse(cache_path, media_type="application/json", filename=file_name, content_disposition_type="inline")
        return FileResponse(cache_path, media_type="application/octet-stream", filename=file_name, content_disposition_type="attachment")
    
    # 📁 CACHE MISS: If not locally available, pull from Telegram, cache it, then serve
    try:
        message = await bot.get_messages(chat_id, message_id)
        if not message or not message.media:
            raise HTTPException(status_code=404, detail="File not found on Telegram.")

        file_size = 0
        if message.document: file_size = message.document.file_size
        elif message.video: file_size = message.video.file_size
        elif message.audio: file_size = message.audio.file_size
        elif message.photo: file_size = message.photo.file_size

        if file_size > MAX_FILE_SIZE:
            raise HTTPException(status_code=400, detail="File exceeds 200 MB.")

        # Download from Telegram and save to Render's SSD storage
        await bot.download_media(message, file_name=cache_path)
        
        # Serve the newly cached file
        if file_name.lower().endswith('.json'):
            return FileResponse(cache_path, media_type="application/json", filename=file_name, content_disposition_type="inline")
        return FileResponse(cache_path, media_type="application/octet-stream", filename=file_name, content_disposition_type="attachment")

    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
        
