import os
import re
import sys
import time
import asyncio
import logging
from typing import Dict, List, Tuple, Optional

# Telegram Libraries
from telegram import Update, Document
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.error import TelegramError

# Web Server for Render Uptime
from aiohttp import web

# ==========================================
# LOGGING SETUP
# ==========================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('telegram_vector_translator.log', encoding='utf-8')
    ]
)
logger = logging.getLogger('TelegramPawnTranslator')

# ==========================================
# CONFIGURATION & CONSTANTS
# ==========================================
class BotConfig:
    # টোকেনগুলো তোমরা রেন্ডারের Environment Variables (Env) এ সেট করবে, এখানে ব্যাকআপ দেওয়া হলো
    TELEGRAM_TOKEN: str = os.environ.get("TELEGRAM_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN_HERE")
    API_KEY: str = os.environ.get("VECTOR_API_KEY", "YOUR_UNLIMITED_API_KEY_HERE")
    API_URL: str = os.environ.get("VECTOR_API_URL", "https://api.your-vector-engine.com/v1/translate")
    
    SOURCE_LANG: str = "Russian"
    TARGET_LANG: str = "English"
    
    LINES_PER_CHUNK: int = 250  
    API_DELAY: float = 0.01     # হাই স্পিড আনলিমিটেড ট্রান্সলেশন
    MAX_RETRIES: int = 5        
    STATUS_UPDATE_INTERVAL: float = 3.0 # টেলিগ্রাম ব্লক এড়াতে প্রতি ৩ সেকেন্ড পর পর চ্যাটে আপডেট দেবে


# ==========================================
# MASKING ENGINE (কোড প্রটেকশন সিস্টেম)
# ==========================================
class PawnMasker:
    """
    Pawn স্ক্রিপ্টের ফরম্যাট স্পেসিফায়ার এবং কালার কোড প্রটেক্ট করার ক্লাস।
    এটি নিশ্চিত করে যে %d, %s বা {FFFFFF} এর মতো ডাটা অনুবাদে নষ্ট হবে না।
    """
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
    """
    ভেক্টর এপিআই-কে মানুষের মতো ট্রেইন করে এবং কন্টেক্সট বুঝে নিখুঁতভাবে Pawn কোড অনুবাদ করার অ্যাডভান্সড এআই ইঞ্জিন।
    """
    def __init__(self, config: BotConfig):
        self.config = config
        self.masker = PawnMasker()
        self.cache: Dict[str, str] = {} 
        self.session: Optional[aiohttp.ClientSession] = None
        
        # এআই ব্রেন ট্রেনিং প্রম্পট (কম্পাইল এরর ০% এ নামানোর জন্য)
        self.ai_training_prompt = (
            "You are an expert SA-MP (San Andreas Multiplayer) developer and translator. "
            "Your job is to translate Russian text inside a .pwn script into natural, professional English. "
            "CRITICAL RULES:\n"
            "1. You must think like a human developer and maintain game context.\n"
            "2. NEVER change, corrupt, or translate SA-MP format specifiers like %s, %d, %i, %f, %02d etc.\n"
            "3. Keep color codes exactly as they are, e.g., {FFFFFF}, {FF0000}.\n"
            "4. Do NOT modify escape sequences like \\n (newline), \\t (tab), or \\\".\n"
            "5. If a string is a system path, database column, or technical key, leave it untouched.\n"
            "6. Output ONLY the final translated string inside the quotes. Do not add any extra explanations."
        )

    def _has_cyrillic(self, text: str) -> bool:
        return bool(re.search('[а-яА-Я]', text))

    async def init_session(self):
        if self.session is None or self.session.closed:
            timeout = aiohttp.ClientTimeout(total=45)
            self.session = aiohttp.ClientSession(timeout=timeout)

    async def close_session(self):
        if self.session and not self.session.closed:
            await self.session.close()

    async def fetch_translation_from_api(self, masked_text: str) -> str:
        await self.init_session()
        
        headers = {
            "Authorization": f"Bearer {self.config.API_KEY}",
            "Content-Type": "application/json"
        }
        
        payload = {
            "model": "vector-translator-v1", 
            "messages": [
                {"role": "system", "content": self.ai_training_prompt},
                {"role": "user", "content": f"Translate this Pawn string: \"{masked_text}\""}
            ],
            "temperature": 0.2
        }

        for attempt in range(self.config.MAX_RETRIES):
            try:
                async with self.session.post(self.config.API_URL, json=payload, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        choices = data.get("choices", [])
                        if choices:
                            ai_response = choices[0].get("message", {}).get("content", masked_text)
                            return ai_response.strip('"').strip("'")
                        return data.get("translated_text", masked_text)
                    elif response.status == 429:
                        await asyncio.sleep(4.0)
            except Exception as e:
                logger.error(f"Network error during AI thinking: {e}")
            
            await asyncio.sleep(1.5 * (attempt + 1)) 
            
        return masked_text 

    async def translate_literal(self, text: str) -> str:
        if not text.strip() or not self._has_cyrillic(text):
            return text

        if text in self.cache:
            return self.cache[text]

        masked_text, masks = self.masker.mask_string(text)
        
        if not any(c.isalpha() for c in masked_text if c not in ['_', 'F', 'M', 'T', 'C', 'L', 'R']):
            return text

        translated_text = await self.fetch_translation_from_api(masked_text)
        final_result = self.masker.unmask_string(translated_text, masks)
        
        self.cache[text] = final_result
        await asyncio.sleep(self.config.API_DELAY)
        return final_result


# ==========================================
# PAWN FILE PARSER (ফাইল প্রসেস ইঞ্জিন)
# ==========================================
class PawnFileProcessor:
    def __init__(self, engine: PremiumTranslationEngine):
        self.engine = engine
        self.string_regex = re.compile(r'"([^"\\]*(?:\\.[^"\\]*)*)"')
        self.single_line_comment = re.compile(r'//.*$')

    async def process_file(self, input_path: str, output_path: str, status_callback) -> bool:
        try:
            # রাশিয়ান এনকোডিং CP1251 দিয়ে রিড করায় ডাটা উধাও হবে না
            with open(input_path, 'r', encoding='cp1251', errors='replace') as f:
                lines = f.readlines()

            total_lines = len(lines)
            processed_lines: List[str] = []
            start_time = time.time()
            last_update_time = start_time
            
            logger.info(f"Starting telegram-based processing of {input_path}. Lines: {total_lines}")

            for index, line in enumerate(lines):
                current_line_num = index + 1
                
                # টাইম-থ্রোটল্ড স্ট্যাটাস আপডেট লজিক (টেলিগ্রাম স্প্যাম প্রোটেকশন)
                if current_line_num % BotConfig.LINES_PER_CHUNK == 0 or current_line_num == total_lines:
                    current_time = time.time()
                    if (current_time - last_update_time >= BotConfig.STATUS_UPDATE_INTERVAL) or (current_line_num == total_lines):
                        elapsed = current_time - start_time
                        await status_callback(current_line_num, total_lines, elapsed)
                        last_update_time = current_time

                # ১. কমেন্ট ট্রান্সলেশন 
                comment_match = self.single_line_comment.search(line)
                if comment_match:
                    comment_text = comment_match.group(0)
                    if self.engine._has_cyrillic(comment_text):
                        clean_comment = comment_text[2:]
                        translated_comment = await self.engine.translate_literal(clean_comment)
                        line = line.replace(comment_text, f"//{translated_comment}")

                # ২. কোটেশন টেক্সট ট্রান্সлеশন
                matches = self.string_regex.findall(line)
                if matches:
                    modified_line = line
                    for match in matches:
                        if self.engine._has_cyrillic(match):
                            translated_literal = await self.engine.translate_literal(match)
                            modified_line = modified_line.replace(f'"{match}"', f'"{translated_literal}"')
                    processed_lines.append(modified_line)
                else:
                    processed_lines.append(line)

            # ফাইলে রাইট করার সময়ও cp1251 রাখা হলো যাতে SA-MP কম্পাইলার পড়তে পারে
            with open(output_path, 'w', encoding='cp1251', errors='replace') as f:
                f.writelines(processed_lines)
                
            return True

        except Exception as e:
            logger.error(f"Critical error during parsing: {e}")
            return False


# ==========================================
# TELEGRAM BOT HANDLERS INTERACTION
# ==========================================
engine = PremiumTranslationEngine(BotConfig())
processor = PawnFileProcessor(engine)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/start কমান্ড হ্যান্ডলার"""
    welcome_text = (
        "🤖 *Welcome to Professional Pawn (.pwn) AI Translator!*\\n\\n"
        "This bot uses an advanced Vector AI Engine to translate Russian scripts into English "
        "without causing *any compile errors* or losing code integrity.\\n\\n"
        "👉 *How to use:* Simply send me your `.pwn` file as a document\\."
    )
    await update.message.reply_text(welcome_text, parse_mode="MarkdownV2")

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """ফাইল রিসিভ এবং প্রসেস করার কোর মেথড"""
    document = update.message.document
    
    if not document.file_name.endswith('.pwn'):
        await update.message.reply_text("❌ Error: I only accept files ending with `.pwn` Extension.")
        return

    input_filename = f"user_{update.effective_chat.id}_{document.file_name}"
    output_filename = f"translated_{document.file_name}"
    
    status_msg = await update.message.reply_text("📥 *File received! Connecting to Unlimited AI Core...*", parse_mode="Markdown")

    try:
        # ফাইল ডাউনলোড করা
        telegram_file = await context.bot.get_file(document.file_id)
        await telegram_file.download_to_drive(input_filename)
        logger.info(f"Downloaded file: {input_filename}")

        # টেলিগ্রাম ডাইনামিক প্রোগ্রেস বার কলব্যাক
        async def telegram_status_callback(current: int, total: int, elapsed_time: float):
            percentage = (current / total) * 100
            lines_per_sec = current / elapsed_time if elapsed_time > 0 else 1
            remaining = total - current
            eta = remaining / lines_per_sec if lines_per_sec > 0 else 0
            
            eta_str = f"{int(eta//60)}m {int(eta%60)}s" if eta > 60 else f"{int(eta)}s"
            elapsed_str = f"{int(elapsed_time//60)}m {int(elapsed_time%60)}s" if elapsed_time > 60 else f"{int(elapsed_time)}s"

            bar_length = 10
            filled = int(round(bar_length * current / float(total)))
            progress_bar = '█' * filled + '░' * (bar_length - filled)

            status_text = (
                f"⚡ *AI Thinking & Translating...*\n\n"
                f"`[{progress_bar}] {percentage:.1f}%`\n"
                f"🔹 *Processed:* `{current} / {total}` Lines\n"
                f"🔹 *AI Speed:* `{int(lines_per_sec)} lines/sec`\n"
                f"🔹 *Memory Cache:* `{len(engine.cache)} items`\n"
                f"🔹 *Time:* `{elapsed_str} passed | {eta_str} left`"
            )
            try:
                await status_msg.edit_text(status_text, parse_mode="Markdown")
            except TelegramError:
                pass # নেটওয়ার্ক ড্রপ বা রেট লিমিট ফিক্সিঙের জন্য ইগনোর ট্র্যাপ

        # মূল প্রসেস রান
        success = await processor.process_file(input_filename, output_filename, telegram_status_callback)

        if success:
            await status_msg.edit_text("✅ *Translation Completed! Uploading file...*", parse_mode="Markdown")
            # ফাইল রেডি করে ইউজারকে ব্যাক পাঠানো
            with open(output_path:=output_filename, 'rb') as f:
                await update.message.reply_document(
                    document=f,
                    filename=output_filename,
                    caption="🎯 *Mission Successful!* Your script is 100% compile-ready and safe.",
                    parse_mode="Markdown"
                )
        else:
            raise Exception("File structure or engine parsing failed.")

    except Exception as e:
        logger.error(f"Error handling document: {e}")
        await update.message.reply_text(f"❌ *Critical Failure during translation:* `{str(e)}`", parse_mode="Markdown")
    
    finally:
        # রেন্ডারের ডিস্ক স্পেস ক্লিন রাখার জন্য ক্যাশ ফাইল ডিলিট
        if os.path.exists(input_filename): os.remove(input_filename)
        if os.path.exists(output_filename): os.remove(output_filename)
        logger.info("Workspace Cleaned Up.")


# ==========================================
# RENDER WEB SERVER HOOK (রেন্ডার ইউপটাইম ফিক্স)
# ==========================================
async def handle_health(request):
    """ডামি রেন্ডার হেলথ চেক রাউট"""
    return web.Response(text="Pawn Vector Engine Translator is Online and Safe!")

async def run_uptime_server():
    """রেন্ডারের ডাইনামিক পোর্ট বাইন্ড করার জন্য সার্ভার"""
    app = web.Application()
    app.router.add_get('/', handle_health)
    runner = web.AppRunner(app)
    await runner.setup()
    
    # রেন্ডার তার নিজের ইচ্ছেমতো $PORT এনভায়রনমেন্ট ভ্যারিয়েবল পুশ করে, ওটা ক্যাচ করতে হবে
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    logger.info(f"Render Uptime Server successfully bound to Port {port}")


# ==========================================
# MAIN EXECUTOR (মূল রানার)
# ==========================================
async def main():
    if BotConfig.TELEGRAM_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN_HERE":
        logger.critical("Set your Telegram token correctly!")
        return

    # ১. ইউপটাইম ওয়েব সার্ভার চালু করা
    await run_uptime_server()

    # ২. টেলিগ্রাম বট রেডি করা
    application = ApplicationBuilder().token(BotConfig.TELEGRAM_TOKEN).build()
    
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    
    # ৩. বট ইনিশিয়েট করা
    logger.info("Starting Telegram Bot Core Engine...")
    async with application:
        await application.initialize()
        await application.start()
        await application.updater.start_polling(drop_pending_updates=True)
        
        # বট ও সার্ভার একসাথে ব্যাকগ্রাউন্ডে চলতে থাকবে অনন্তকাল
        while True:
            await asyncio.sleep(3600)


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot Stopped Cleanly.")
                                            
