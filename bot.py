import os
import re
import sys
import time
import asyncio
import logging
from typing import Dict, List, Tuple, Optional

# Telegram Core Libraries
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.error import TelegramError

# HTTP Client & Web Server for Render Uptime
import aiohttp
from aiohttp import web

# ==========================================
# LOGGING SETUP
# ==========================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger('TelegramPawnTranslator')

# ==========================================
# CONFIGURATION & CONSTANTS
# ==========================================
class BotConfig:
    TELEGRAM_TOKEN: str = os.environ.get("TELEGRAM_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN_HERE")
    API_KEY: str = os.environ.get("VECTOR_API_KEY", "YOUR_UNLIMITED_API_KEY_HERE")
    API_URL: str = os.environ.get("VECTOR_API_URL", "https://api.your-vector-engine.com/v1/translate")
    
    SOURCE_LANG: str = "Russian"
    TARGET_LANG: str = "English"
    
    API_DELAY: float = 0.001     # প্যারালাল মোডের জন্য ডিলে মিনিমাম করা হলো
    MAX_RETRIES: int = 5        
    STATUS_UPDATE_INTERVAL: float = 2.0 


# ==========================================
# MASKING ENGINE (কোড প্রটেকশন সিস্টেম)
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
            placeholder = f" __CLR_{counter}__ "
            masks[placeholder] = color
            text = text.replace(color, placeholder, 1)
            counter += 1
            
        formats = self.format_pattern.findall(text)
        for fmt in formats:
            placeholder = f" __FMT_{counter}__ "
            masks[placeholder] = fmt
            text = text.replace(fmt, placeholder, 1)
            counter += 1
            
        return text, masks

    def unmask_string(self, masked_text: str, masks: Dict[str, str]) -> str:
        unmasked = masked_text
        for placeholder, original in reversed(list(masks.items())):
            clean_placeholder = placeholder.strip()
            if clean_placeholder in unmasked:
                unmasked = unmasked.replace(clean_placeholder, original)
            elif placeholder in unmasked:
                unmasked = unmasked.replace(placeholder, original)
            else:
                broken_placeholder = clean_placeholder.replace(" ", "")
                unmasked = re.sub(r'\s*' + re.escape(broken_placeholder) + r'\s*', original, unmasked)
        return unmasked


# ==========================================
# HIGH-SPEED PREMIUM TRANSLATION ENGINE
# ==========================================
class PremiumTranslationEngine:
    def __init__(self, config: BotConfig):
        self.config = config
        self.masker = PawnMasker()
        self.cache: Dict[str, str] = {} 
        self.session: Optional[aiohttp.ClientSession] = None
        
        self.ai_training_prompt = (
            "You are an expert SA-MP developer. Translate Russian to English. "
            "NEVER change format specifiers (%s, %d, %i, etc), color codes ({FFFFFF}), or escape keys (\\n, \\t)."
        )

    def _has_cyrillic(self, text: str) -> bool:
        return bool(re.search('[а-яА-Я]', text))

    async def init_session(self):
        if self.session is None or self.session.closed:
            # বুস্ট স্পিডের জন্য কানেকশন পুল বাড়ানো হলো
            connector = aiohttp.TCPConnector(limit=100, ttl_dns_cache=300)
            timeout = aiohttp.ClientTimeout(total=30)
            self.session = aiohttp.ClientSession(timeout=timeout, connector=connector)

    async def close_session(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def translate_literal(self, text: str) -> str:
        if not text.strip() or not self._has_cyrillic(text):
            return text

        await self.init_session()
        masked_text, masks = self.masker.mask_string(text)
        
        headers = {
            "Authorization": f"Bearer {self.config.API_KEY}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "model": "vector-translator-v1", 
            "messages": [
                {"role": "system", "content": self.ai_training_prompt},
                {"role": "user", "content": f"\"{masked_text}\""}
            ],
            "temperature": 0.1
        }

        for attempt in range(self.config.MAX_RETRIES):
            try:
                async with self.session.post(self.config.API_URL, json=payload, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        choices = data.get("choices", [])
                        if choices:
                            ai_response = choices[0].get("message", {}).get("content", masked_text)
                            translated = ai_response.strip('"').strip("'")
                            return self.masker.unmask_string(translated, masks)
                        return text
                    elif response.status == 429:
                        await asyncio.sleep(2.0)
            except Exception:
                pass
            await asyncio.sleep(0.5) 
            
        return text 


# ==========================================
# TURBO PARALLEL PARSER (প্যারালাল প্রসেসিং ইঞ্জিন)
# ==========================================
class PawnFileProcessor:
    def __init__(self, engine: PremiumTranslationEngine):
        self.engine = engine
        self.string_regex = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"')
        self.single_line_comment = re.compile(r'//.*$')

    async def process_file(self, input_path: str, output_path: str, status_callback) -> bool:
        try:
            with open(input_path, 'r', encoding='cp1251', errors='replace') as f:
                lines = f.readlines()

            start_time = time.time()
            
            # ১. এক ক্লিকে সব ইউনিক রাশিয়ান টেক্সট খুঁজে বের করা (ডুপ্লিকেট রিকোয়েস্ট বাঁচাবে)
            unique_texts = set()
            for line in lines:
                comment_match = self.single_line_comment.search(line)
                if comment_match:
                    clean_comment = comment_match.group(0)[2:]
                    if self.engine._has_cyrillic(clean_comment):
                        unique_texts.add(clean_comment)

                matches = self.string_regex.findall(line)
                for match in matches:
                    if self.engine._has_cyrillic(match):
                        unique_texts.add(match)

            unique_list = list(unique_texts)
            total_unique = len(unique_list)
            logger.info(f"⚡ Unique phrases found to translate: {total_unique}")

            if total_unique == 0:
                # কোনো রাশিয়ান টেক্সট না থাকলে সরাসরি ফাইল কপি
                with open(output_path, 'w', encoding='cp1251') as f:
                    f.writelines(lines)
                return True

            # ২. একসাথে ৪০টি রিকোয়েস্ট প্যারালালে পাঠানোর সেমাফোর থ্রোটল
            semaphore = asyncio.Semaphore(40) 
            
            async def worker(text):
                async with semaphore:
                    if text in self.engine.cache:
                        return text, self.engine.cache[text]
                    res = await self.engine.translate_literal(text)
                    return text, res

            # ৫০টি করে গ্রুপ বানিয়ে রকেট স্পিডে প্রসেস ও টেলিগ্রাম আপডেট
            chunk_size = 50
            for i in range(0, total_unique, chunk_size):
                chunk = unique_list[i:i+chunk_size]
                tasks = [worker(t) for t in chunk]
                
                results = await asyncio.gather(*tasks)
                for text, translated in results:
                    self.engine.cache[text] = translated
                    
                await status_callback(min(i + chunk_size, total_unique), total_unique, time.time() - start_time)

            # ৩. ফাইল নতুন করে তৈরি (সব এখন ক্যাশ থেকে হওয়ায় ১ মিলি-সেকেন্ডে হয়ে যাবে)
            processed_lines = []
            for line in lines:
                comment_match = self.single_line_comment.search(line)
                if comment_match:
                    comment_text = comment_match.group(0)
                    clean_comment = comment_text[2:]
                    if self.engine._has_cyrillic(clean_comment):
                        line = line.replace(comment_text, f"//{self.engine.cache.get(clean_comment, clean_comment)}")

                matches = self.string_regex.findall(line)
                for match in matches:
                    if self.engine._has_cyrillic(match):
                        line = line.replace(f'"{match}"', f'"{self.engine.cache.get(match, match)}"')
                processed_lines.append(line)

            with open(output_path, 'w', encoding='cp1251', errors='replace') as f:
                f.writelines(processed_lines)
                
            return True

        except Exception as e:
            logger.error(f"Critical error during parsing: {e}")
            return False


# ==========================================
# TELEGRAM INTERACTION
# ==========================================
engine = PremiumTranslationEngine(BotConfig())
processor = PawnFileProcessor(engine)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🤖 *Turbo Pawn AI Translator Online!* Send `.pwn` file.")

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    document = update.message.document
    if not document.file_name.endswith('.pwn'):
        await update.message.reply_text("❌ Error: Use `.pwn` files only.")
        return

    input_filename = f"user_{update.effective_chat.id}_{document.file_name}"
    output_filename = f"translated_{document.file_name}"
    status_msg = await update.message.reply_text("📥 *File received! AI Turbo Mode Active...*", parse_mode="Markdown")

    try:
        telegram_file = await context.bot.get_file(document.file_id)
        await telegram_file.download_to_drive(input_filename)

        async def telegram_status_callback(current: int, total: int, elapsed_time: float):
            percentage = (current / total) * 100
            bar_length = 10
            filled = int(round(bar_length * current / float(total)))
            progress_bar = '█' * filled + '░' * (bar_length - filled)

            status_text = (
                f"⚡ *AI Turbo Parallel Processing...*\n\n"
                f"`[{progress_bar}] {percentage:.1f}%`\n"
                f"🔹 *Phrases Done:* `{current} / {total}`\n"
                f"🔹 *Time Elapsed:* `{int(elapsed_time)} seconds`"
            )
            try:
                await status_msg.edit_text(status_text, parse_mode="Markdown")
            except TelegramError:
                pass 

        success = await processor.process_file(input_filename, output_filename, telegram_status_callback)

        if success:
            await status_msg.edit_text("✅ *Done! Uploading compiled file...*")
            with open(output_filename, 'rb') as f:
                await update.message.reply_document(document=f, filename=output_filename, caption="🎯 *100% Ready!* Go online now.")
        else:
            raise Exception("Parsing failed.")

    except Exception as e:
        await update.message.reply_text(f"❌ *Failure:* `{str(e)}`", parse_mode="Markdown")
    finally:
        if os.path.exists(input_filename): os.remove(input_filename)
        if os.path.exists(output_filename): os.remove(output_filename)


# ==========================================
# UPTIME WEB HOOK
# ==========================================
async def handle_health(request): return web.Response(text="Pawn Engine Active")
async def run_uptime_server():
    app = web.Application()
    app.router.add_get('/', handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, '0.0.0.0', int(os.environ.get("PORT", 8080))).start()


# ==========================================
# MAIN EXECUTION BYPASS
# ==========================================
async def main():
    if BotConfig.TELEGRAM_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN_HERE": return
    asyncio.create_task(run_uptime_server())

    application = ApplicationBuilder().token(BotConfig.TELEGRAM_TOKEN).build()
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    
    await application.initialize()
    await application.start()
    
    logger.info("🔥 Telegram Core Engine Online. Run-polling Bypass Active!")
    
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
        
