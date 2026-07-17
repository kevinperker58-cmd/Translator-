import os
import re
import logging
import tempfile
from pathlib import Path
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from deep_translator import GoogleTranslator

# লগিং
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise ValueError("BOT_TOKEN environment variable not set.")

# অনুবাদক (রুশ -> ইংরেজি)
translator = GoogleTranslator(source='ru', target='en')

def translate_text(text: str) -> str:
    """সরল টেক্সট অনুবাদ (ফরম্যাট স্পেসিফায়ার সংরক্ষণ সহ)"""
    # ফরম্যাট স্পেসিফায়ার (যেমন %s, %d, %f, %02d) অস্থায়ী প্লেসহোল্ডার দিয়ে বদল
    specifiers = re.findall(r'%[0-9]*[a-zA-Z]', text)
    for i, spec in enumerate(specifiers):
        text = text.replace(spec, f"__SPEC_{i}__", 1)
    
    try:
        translated = translator.translate(text)
    except Exception as e:
        logger.error(f"Translation error: {e}")
        translated = text  # ব্যর্থ হলে মূল রাখা
    
    # প্লেসহোল্ডার পুনরুদ্ধার
    for i, spec in enumerate(specifiers):
        translated = translated.replace(f"__SPEC_{i}__", spec)
    
    return translated

def translate_line(line: str) -> str:
    """একটি লাইন প্রক্রিয়া করে: কমেন্ট ও স্ট্রিং অনুবাদ, বাকি কোড অপরিবর্তিত"""
    # ১. মাল্টি-লাইন কমেন্টের অংশ (/* ... */) – সরল পদ্ধতিতে সম্পূর্ণ লাইন অনুবাদ
    # কিন্তু লাইন ভেঙে কাজ করলে ভালো, তাই আমরা এখানে পুরো লাইন স্ক্যান করবো
    
    # ২. স্ট্রিং লিটারেল খোঁজা ("..." বা '...')
    # আমরা রেজেক্স দিয়ে সব স্ট্রিং বের করব এবং শুধু ভেতরের টেক্সট অনুবাদ করব
    def replace_string(match):
        full = match.group(0)
        quote = full[0]  # " বা '
        inner = full[1:-1]
        # এস্কেপ সিকোয়েন্স রক্ষা (সরল পদ্ধতি)
        translated_inner = translate_text(inner)
        return f'{quote}{translated_inner}{quote}'
    
    # ডাবল কোটের স্ট্রিং
    pattern = r'"[^"\\]*(?:\\.[^"\\]*)*"'
    line = re.sub(pattern, replace_string, line)
    
    # সিঙ্গেল কোটের স্ট্রিং (যদি থাকে)
    pattern_single = r"'[^'\\]*(?:\\.[^'\\]*)*'"
    line = re.sub(pattern_single, replace_string, line)
    
    # ৩. কমেন্ট (//) – লাইনের শেষ পর্যন্ত
    comment_pos = line.find('//')
    if comment_pos != -1:
        before = line[:comment_pos]
        comment = line[comment_pos+2:].strip()
        if comment:
            translated_comment = translate_text(comment)
            line = f"{before}// {translated_comment}"
        else:
            line = before + "//"
    
    # ৪. মাল্টি-লাইন কমেন্টের অংশ (/* ... */) – পুরো লাইন যদি কমেন্ট হয় তাহলে অনুবাদ
    # কিন্তু লাইনে কোড এবং কমেন্ট মিশ্রিত থাকতে পারে, তাই আমরা শুধু /*...*/ এর ভেতর অনুবাদ করব
    def replace_multiline(match):
        inner = match.group(1)
        translated_inner = translate_text(inner)
        return f"/*{translated_inner}*/"
    
    line = re.sub(r'/\*(.*?)\*/', replace_multiline, line)
    
    return line

def translate_pwn_file(content: str) -> str:
    """পুরো ফাইল লাইন বাই লাইন অনুবাদ"""
    lines = content.splitlines()
    translated_lines = []
    in_multiline_comment = False
    
    for line in lines:
        # যদি মাল্টি-লাইন কমেন্ট চলছে (লাইনে /* আছে কিন্তু */ নেই)
        if '/*' in line and '*/' not in line:
            in_multiline_comment = True
            # পুরো লাইন অনুবাদ (কারণ এটি সম্পূর্ণ কমেন্ট)
            translated_lines.append(translate_line(line))
            continue
        if in_multiline_comment:
            if '*/' in line:
                in_multiline_comment = False
            translated_lines.append(translate_line(line))
            continue
        
        # সাধারণ লাইন
        translated_lines.append(translate_line(line))
    
    return "\n".join(translated_lines)

# ==================== টেলিগ্রাম হ্যান্ডলার ====================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 **রুশ → ইংরেজি PWN ট্রান্সলেটর (লাইন বাই লাইন)**\n\n"
        "আমাকে একটি `.pwn` ফাইল পাঠান। আমি ফাইলের সব কমেন্ট ও স্ট্রিং লিটারেল ইংরেজিতে অনুবাদ করবো।\n"
        "কোডের লজিক, ভ্যারিয়েবল, ফাংশন অপরিবর্তিত থাকবে।"
    )

async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE):
    document = update.message.document
    if not document.file_name.endswith('.pwn'):
        await update.message.reply_text("❌ শুধু `.pwn` ফাইল গ্রহণ করা হয়।")
        return
    
    file = await context.bot.get_file(document.file_id)
    with tempfile.TemporaryDirectory() as tmpdir:
        file_path = Path(tmpdir) / document.file_name
        await file.download_to_drive(file_path)
        
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            original = f.read()
        
        await update.message.reply_text("⏳ ফাইল অনুবাদ করা হচ্ছে...")
        translated = translate_pwn_file(original)
        
        out_path = Path(tmpdir) / f"translated_{document.file_name}"
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(translated)
        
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
        "3. অনুবাদ করা ফাইলটি ডাউনলোড করুন এবং ব্যবহার করুন।"
    )

def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(MessageHandler(filters.Document.ALL, handle_file))
    
    app.run_polling()

if __name__ == "__main__":
    main()
