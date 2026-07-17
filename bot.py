import os
import re
import logging
import tempfile
import time
import threading
from pathlib import Path
from flask import Flask, render_template_string
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from deep_translator import GoogleTranslator

# ==================== কনফিগারেশন ====================
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN environment variable not set.")

PORT = int(os.getenv("PORT", 10000))  # Render-এ পোর্ট 10000 ব্যবহার করে

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ==================== অনুবাদ ফাংশন ====================
translator = GoogleTranslator(source='ru', target='en')

def translate_text(text: str) -> str:
    if not text or len(text.strip()) == 0:
        return text
    
    specifiers = re.findall(r'%[0-9]*[a-zA-Z]', text)
    for i, spec in enumerate(specifiers):
        text = text.replace(spec, f"__SPEC_{i}__", 1)
    
    try:
        translated = translator.translate(text)
    except Exception as e:
        logger.error(f"Translation error: {e}")
        translated = text
    
    for i, spec in enumerate(specifiers):
        translated = translated.replace(f"__SPEC_{i}__", spec)
    
    return translated

def translate_line(line: str, line_num: int, progress_callback=None) -> tuple:
    original_line = line
    translated_parts = []
    
    def replace_multiline(match):
        inner = match.group(1)
        translated_inner = translate_text(inner)
        translated_parts.append(f"/*{translated_inner}*/")
        return f"/*{translated_inner}*/"
    
    line = re.sub(r'/\*(.*?)\*/', replace_multiline, line)
    
    def replace_string(match):
        full = match.group(0)
        quote = full[0]
        inner = full[1:-1]
        translated_inner = translate_text(inner)
        translated_parts.append(f"{quote}{translated_inner}{quote}")
        return f"{quote}{translated_inner}{quote}"
    
    pattern = r'"[^"\\]*(?:\\.[^"\\]*)*"'
    line = re.sub(pattern, replace_string, line)
    
    pattern_single = r"'[^'\\]*(?:\\.[^'\\]*)*'"
    line = re.sub(pattern_single, replace_string, line)
    
    comment_pos = line.find('//')
    if comment_pos != -1:
        before = line[:comment_pos]
        comment = line[comment_pos+2:].strip()
        if comment:
            translated_comment = translate_text(comment)
            translated_parts.append(f"// {translated_comment}")
            line = f"{before}// {translated_comment}"
        else:
            line = before + "//"
    
    if not translated_parts:
        translated_parts = ["(কোন টেক্সট অনুবাদ হয়নি)"]
    
    if progress_callback:
        progress_callback(line_num, original_line, translated_parts)
    
    return line, translated_parts

def translate_pwn_file(content: str, progress_callback=None) -> str:
    lines = content.splitlines()
    translated_lines = []
    in_multiline_comment = False
    total_lines = len(lines)
    
    for idx, line in enumerate(lines):
        line_num = idx + 1
        
        if '/*' in line and '*/' not in line:
            in_multiline_comment = True
            translated, _ = translate_line(line, line_num, progress_callback)
            translated_lines.append(translated)
            continue
        if in_multiline_comment:
            if '*/' in line:
                in_multiline_comment = False
            translated, _ = translate_line(line, line_num, progress_callback)
            translated_lines.append(translated)
            continue
        
        translated, _ = translate_line(line, line_num, progress_callback)
        translated_lines.append(translated)
    
    return "\n".join(translated_lines)

# ==================== Flask ওয়েব সার্ভার ====================
app = Flask(__name__)

@app.route('/')
def index():
    return "Bot is running! Use Telegram to translate .pwn files.", 200

@app.route('/health')
def health():
    return "OK", 200

def run_flask():
    app.run(host='0.0.0.0', port=PORT, debug=False)

# ==================== টেলিগ্রাম হ্যান্ডলার ====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 **রুশ → ইংরেজি PWN ট্রান্সলেটর (লাইভ প্রোগ্রেস)**\n\n"
        "আমাকে একটি `.pwn` ফাইল পাঠান। আমি ফাইলের সব কমেন্ট ও স্ট্রিং লিটারেল ইংরেজিতে অনুবাদ করবো।\n"
        "অনুবাদের সময় প্রতি লাইনের প্রোগ্রেস দেখাবে।\n\n"
        "কোডের লজিক, ভ্যারিয়েবল, ফাংশন অপরিবর্তিত থাকবে।"
    )

async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    document = update.message.document
    if not document.file_name.endswith('.pwn'):
        await update.message.reply_text("❌ শুধু `.pwn` ফাইল গ্রহণ করা হয়।")
        return
    
    progress_msg = await update.message.reply_text("⏳ ফাইল অনুবাদ করা হচ্ছে...")
    
    file = await context.bot.get_file(document.file_id)
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / document.file_name
        await file.download_to_drive(file_path)
        
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            original = f.read()
        
        total_lines = len(original.splitlines())
        last_update_time = time.time()
        
        def progress_callback(line_num, original_line, translated_parts):
            nonlocal last_update_time
            current_time = time.time()
            if current_time - last_update_time > 2 or line_num % 10 == 0:
                parts_text = "\n".join([f"   → {p[:50]}..." for p in translated_parts[:3]])
                if len(translated_parts) > 3:
                    parts_text += f"\n   → ... এবং আরও {len(translated_parts)-3}টি"
                
                progress_text = (
                    f"📊 **অনুবাদ প্রোগ্রেস:** {line_num}/{total_lines} লাইন\n"
                    f"🔹 **লাইন {line_num}:**\n"
                    f"   আসল: `{original_line[:60]}...`\n"
                    f"   অনুবাদ:\n{parts_text}"
                )
                
                try:
                    context.bot.edit_message_text(
                        progress_text[:4000],
                        chat_id=update.effective_chat.id,
                        message_id=progress_msg.message_id,
                        parse_mode="Markdown"
                    )
                except Exception as e:
                    logger.warning(f"Progress update failed: {e}")
                
                last_update_time = current_time
        
        translated_content = translate_pwn_file(original, progress_callback)
        
        await progress_msg.edit_text(
            f"✅ **অনুবাদ সম্পন্ন!** মোট {total_lines} লাইন প্রক্রিয়া করা হয়েছে।\n"
            f"ফাইলটি ডাউনলোড করুন।"
        )
        
        out_path = Path(tmpdir) / f"translated_{document.file_name}"
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(translated_content)
        
        await update.message.reply_document(
            document=open(out_path, 'rb'),
            filename=f"translated_{document.file_name}",
            caption="✅ অনুবাদ সম্পন্ন! নিচের ফাইলটি ডাউনলোড করুন।"
        )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 **ব্যবহারবিধি**\n"
        "1. বটকে `.pwn` ফাইল পাঠান।\n"
        "2. বট স্বয়ংক্রিয়ভাবে সব রুশ কমেন্ট ও স্ট্রিং ইংরেজিতে অনুবাদ করবে।\n"
        "3. অনুবাদের সময় লাইভ প্রোগ্রেস দেখাবে।\n"
        "4. অনুবাদ করা ফাইলটি ডাউনলোড করুন এবং ব্যবহার করুন।"
    )

# ==================== মেইন ফাংশন ====================
def main():
    # ফ্লাস্ক থ্রেড চালু
    flask_thread = threading.Thread(target=run_flask, daemon=True)
    flask_thread.start()
    
    # টেলিগ্রাম বট চালু
    app_bot = Application.builder().token(BOT_TOKEN).build()
    app_bot.add_handler(CommandHandler("start", start))
    app_bot.add_handler(CommandHandler("help", help_command))
    app_bot.add_handler(MessageHandler(filters.Document.ALL, handle_file))
    
    # পোলিং শুরু (নন-ব্লকিং না, তবে ফ্লাস্ক থ্রেডে চলে)
    app_bot.run_polling()

if __name__ == "__main__":
    main()
