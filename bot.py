import os
import re
import sys
import time
import asyncio
import logging
from typing import Dict, List, Tuple, Optional

# Telegram Core
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.error import TelegramError

# Deep Translator & Web Server
from deep_translator import GoogleTranslator
from aiohttp import web

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s]: %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger('PawnDeepTranslator')

class BotConfig:
    TELEGRAM_TOKEN: str = os.environ.get("TELEGRAM_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN_HERE")
    MAX_CONCURRENT_REQUESTS: int = 10  # গুগল ইঞ্জিনের জন্য সেফ ও ফাস্ট স্পিড লিমিট
    MAX_RETRIES: int = 3        

# ==========================================
# SAFE MASKING SYSTEM (কোড প্রটেকশন)
# ==========================================
class PawnMasker:
    def __init__(self):
        self.color_pattern = re.compile(r'\{[a-fA-F0-9]{6}\}')
        self.format_pattern = re.compile(r'%[0-9]*[a-zA-Z]|\\n|\\t|\\r|\\"|\\\'')

    def mask_string(self, text: str) -> Tuple[str, Dict[str, str]]:
        masks: Dict[str, str] = {}
        counter = 0
        
        colors = self.color_pattern.findall(text)
        for color in colors:
            placeholder = f"KEEPCLR{counter}"
            masks[placeholder] = color
            text = text.replace(color, placeholder, 1)
            counter += 1
            
        formats = self.format_pattern.findall(text)
        for fmt in formats:
            placeholder = f"KEEPFMT{counter}"
            masks[placeholder] = fmt
            text = text.replace(fmt, placeholder, 1)
            counter += 1
            
        return text, masks

    def unmask_string(self, masked_text: str, masks: Dict[str, str]) -> str:
        unmasked = masked_text
        for placeholder, original in reversed(list(masks.items())):
            unmasked = unmasked.replace(placeholder, original)
        return unmasked

# ==========================================
# DEEP TRANSLATION ENGINE (GOOGLE TRANSLATOR)
# ==========================================
class PremiumTranslationEngine:
    def __init__(self):
        self.masker = PawnMasker()
        self.cache: Dict[str, str] = {} 
        # deep-translator অবজেক্ট ইনিশিয়েট (রাশিয়ান থেকে ইংলিশ)
        self.translator = GoogleTranslator(source='ru', target='en')

    def _has_cyrillic(self, text: str) -> bool:
        return bool(re.search('[а-яА-Я]', text))

    async def translate_literal(self, text: str) -> str:
        if not text.strip() or not self._has_cyrillic(text):
            return text

        if text in self.cache:
            return self.cache[text]

        masked_text, masks = self.masker.mask_string(text)
        
        for attempt in range(BotConfig.MAX_RETRIES):
            try:
                # deep-translator সিঙ্কোনাস হওয়ায় এটিকে asyncio.to_thread দিয়ে ব্যাকগ্রাউন্ড থ্রেডে চালানো হচ্ছে
                translated = await asyncio.to_thread(self.translator.translate, masked_text)
                if translated:
                    final_res = self.masker.unmask_string(translated, masks)
                    self.cache[text] = final_res
                    return final_res
            except Exception as e:
                logger.error(f"Google Deep Trans Attempt {attempt+1} Failed: {e}")
                await asyncio.sleep(0.3)
            
        return text 

# ==========================================
# BULLETPROOF REGEX PARSER (জিরো ডিলিট গ্যারান্টি)
# ==========================================
class PawnFileProcessor:
    def __init__(self, engine: PremiumTranslationEngine):
        self.engine = engine
        self.string_regex = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"')
        self.comment_regex = re.compile(r'(//.*)$')

    async def process_file(self, input_path: str, output_path: str, status_callback) -> bool:
        try:
            with open(input_path, 'r', encoding='cp1251', errors='replace') as f:
                lines = f.readlines()

            start_time = time.time()
            unique_texts = set()

            # ১. সব রাশিয়ান টেক্সট কালেক্ট করা
            for line in lines:
                comment_match = self.comment_regex.search(line)
                if comment_match:
                    clean_comment = comment_match.group(1)[2:]
                    if self.engine._has_cyrillic(clean_comment):
                        unique_texts.add(clean_comment)
                
                matches = self.string_regex.findall(line)
                for match in matches:
                    if self.engine._has_cyrillic(match):
                        unique_texts.add(match)

            unique_list = list(unique_texts)
            total_unique = len(unique_list)
            logger.info(f"Total Unique Phrases to Translate: {total_unique}")

            if total_unique > 0:
                # ২. সেমাফোর দিয়ে প্যারালাল প্রসেসিং লুপ
                semaphore = asyncio.Semaphore(BotConfig.MAX_CONCURRENT_REQUESTS)
                
                async def worker(text):
                    async with semaphore:
                        res = await self.engine.translate_literal(text)
                        return text, res

                chunk_size = 15
                for i in range(0, total_unique, chunk_size):
                    chunk = unique_list[i:i+chunk_size]
                    tasks = [worker(t) for t in chunk]
                    results = await asyncio.gather(*tasks)
                    
                    for text, translated in results:
                        self.engine.cache[text] = translated
                        
                    await status_callback(min(i + chunk_size, total_unique), total_unique, time.time() - start_time)

            # ৩. REGEX CALLBACK REBUILD (কোড ডিলিট হওয়া অসম্ভব)
            processed_lines = []
            for line in lines:
                def string_replacer(match):
                    inner_text = match.group(1)
                    if self.engine._has_cyrillic(inner_text):
                        return f'"{self.engine.cache.get(inner_text, inner_text)}"'
                    return match.group(0)

                def comment_replacer(match):
                    inner_comment = match.group(1)[2:]
                    if self.engine._has_cyrillic(inner_comment):
                        return f"//{self.engine.cache.get(inner_comment, inner_comment)}"
                    return match.group(0)

                line = self.string_regex.sub(string_replacer, line)
                line = self.comment_regex.sub(comment_replacer, line)
                processed_lines.append(line)

            with open(output_path, 'w', encoding='cp1251', errors='replace') as f:
                f.writelines(processed_lines)
                
            return True
        except Exception as e:
            logger.error(f"Error in processor: {e}")
            return False

# ==========================================
# TELEGRAM BOT HANDLERS
# ==========================================
engine = PremiumTranslationEngine()
processor = PawnFileProcessor(engine)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🤖 *Google Deep Translator Online!* Send me your `.pwn` file.")

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    document = update.message.document
    if not document.file_name.endswith('.pwn'):
        await update.message.reply_text("❌ Use `.pwn` extensions only.")
        return

    input_filename = f"user_{update.effective_chat.id}_{document.file_name}"
    output_filename = f"translated_{document.file_name}"
    status_msg = await update.message.reply_text("📥 *Processing file using Google Deep Translate...*", parse_mode="Markdown")

    try:
        telegram_file = await context.bot.get_file(document.file_id)
        await telegram_file.download_to_drive(input_filename)

        async def telegram_status_callback(current: int, total: int, elapsed_time: float):
            percentage = (current / total) * 100
            status_text = (
                f"🚀 *Google Engine Translating...*\n\n"
                f"🔹 *Progress:* `{percentage:.1f}%` ({current}/{total} phrases)\n"
                f"🔹 *Time Elapsed:* `{int(elapsed_time)}s`"
            )
            try:
                await status_msg.edit_text(status_text, parse_mode="Markdown")
            except TelegramError: pass

        success = await processor.process_file(input_filename, output_filename, telegram_status_callback)

        if success:
            await status_msg.edit_text("✅ *Finished! Uploading 100% Secure File...*")
            with open(output_filename, 'rb') as f:
                await update.message.reply_document(
                    document=f, 
                    filename=output_filename, 
                    caption="🎯 *Done!* Google Translate Powered & Code Architecture Preserved."
                )
        else:
            raise Exception("Parsing System Failed.")
    except Exception as e:
        await update.message.reply_text(f"❌ *Error:* `{str(e)}`", parse_mode="Markdown")
    finally:
        if os.path.exists(input_filename): os.remove(input_filename)
        if os.path.exists(output_filename): os.remove(output_filename)

async def handle_health(request): return web.Response(text="Active")
async def run_uptime_server():
    app = web.Application()
    app.router.add_get('/', handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, '0.0.0.0', int(os.environ.get("PORT", 8080))).start()

async def main():
    if BotConfig.TELEGRAM_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN_HERE": return
    asyncio.create_task(run_uptime_server())

    application = ApplicationBuilder().token(BotConfig.TELEGRAM_TOKEN).build()
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    
    await application.initialize()
    await application.start()
    
    offset = 0
    try:
        while True:
            updates = await application.bot.get_updates(offset=offset, timeout=5, read_timeout=10)
            for update in updates:
                await application.process_update(update)
                offset = update.update_id + 1
            await asyncio.sleep(0.1)
    except asyncio.CancelledError: pass
    finally:
        await application.stop()
        await application.shutdown()

if __name__ == '__main__':
    try: asyncio.run(main())
    except (KeyboardInterrupt, SystemExit): pass
            
