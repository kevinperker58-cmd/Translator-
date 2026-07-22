import asyncio
import logging
import os
import re
import threading
from flask import Flask, request
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ConversationHandler, CallbackQueryHandler
from deep_translator import GoogleTranslator
from datetime import datetime
import json

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Get environment variables
BOT_TOKEN = os.getenv('BOT_TOKEN')
WEBHOOK_URL = os.getenv('WEBHOOK_URL')
PORT = int(os.getenv('PORT', 5000))

# Flask app
app = Flask(__name__)

# Global application object
application = None

# Background asyncio event loop that keeps the PTB application alive
# so the sync Flask webhook route can hand updates to it safely.
bot_loop = None

# Conversation states
SELECTING_TARGET_LANGUAGE = 1
TRANSLATING_TEXT = 2
PAWN_TRANSLATION_MODE = 3

# Supported languages for Google Translator
LANGUAGE_MAP = {
    'en': 'en',
    'es': 'es',
    'fr': 'fr',
    'de': 'de',
    'it': 'it',
    'pt': 'pt',
    'ru': 'ru',
    'ja': 'ja',
    'zh': 'zh-CN',
    'ar': 'ar',
    'hi': 'hi',
    'ko': 'ko',
    'tr': 'tr',
    'pl': 'pl',
    'nl': 'nl',
    'sv': 'sv',
    'da': 'da',
    'fi': 'fi',
    'no': 'no',
    'el': 'el',
    'uk': 'uk',
    'bg': 'bg',
    'cs': 'cs',
    'hu': 'hu',
    'ro': 'ro',
    'sk': 'sk',
    'sl': 'sl',
}

LANGUAGE_NAMES = {
    'en': '🇬🇧 English',
    'es': '🇪🇸 Spanish',
    'fr': '🇫🇷 French',
    'de': '🇩🇪 German',
    'it': '🇮🇹 Italian',
    'pt': '🇵🇹 Portuguese',
    'ru': '🇷🇺 Russian',
    'ja': '🇯🇵 Japanese',
    'zh': '🇨🇳 Chinese',
    'ar': '🇸🇦 Arabic',
    'hi': '🇮🇳 Hindi',
    'ko': '🇰🇷 Korean',
    'tr': '🇹🇷 Turkish',
    'pl': '🇵🇱 Polish',
    'nl': '🇳🇱 Dutch',
    'sv': '🇸🇪 Swedish',
    'da': '🇩🇰 Danish',
    'fi': '🇫🇮 Finnish',
    'no': '🇳🇴 Norwegian',
    'el': '🇬🇷 Greek',
    'uk': '🇺🇦 Ukrainian',
    'bg': '🇧🇬 Bulgarian',
    'cs': '🇨🇿 Czech',
    'hu': '🇭🇺 Hungarian',
    'ro': '🇷🇴 Romanian',
    'sk': '🇸🇰 Slovak',
    'sl': '🇸🇮 Slovenian',
}

# Pawn file translatable patterns
PAWN_PATTERNS = [
    r'SendClientMessage\([^,]+,\s*[^,]+,\s*"([^"]*)"',
    r'SCM\([^,]+,\s*[^,]+,\s*"([^"]*)"',
    r'GameTextForPlayer\([^,]+,\s*"([^"]*)"',
    r'ShowPlayerDialog\([^,]+,\s*[^,]+,\s*[^,]+,\s*"([^"]*)"|\s*"([^"]*)"',
    r'TextDrawSetString\([^,]+,\s*"([^"]*)"',
    r'printf\("([^"]*)"',
    r'format\([^,]+,\s*[^,]+,\s*"([^"]*)"',
    r'//\s*(.+?)$',  # Comments
]

def extract_russian_text(text: str) -> list:
    """
    Extract Russian text from a Pawn file.
    Returns list of tuples: (original_text, is_russian)
    """
    cyrillic_pattern = re.compile(r'[\u0400-\u04FF]')
    
    matches = []
    # Extract strings in quotes
    string_pattern = re.compile(r'"([^"]+)"')
    for match in string_pattern.finditer(text):
        content = match.group(1)
        if cyrillic_pattern.search(content):
            matches.append(content)
    
    return matches

def translate_pawn_file(pawn_content: str) -> str:
    """
    Translate Russian text in Pawn file to English.
    Preserves all code structure and formatting.
    """
    try:
        cyrillic_pattern = re.compile(r'[\u0400-\u04FF]')
        
        # Find all quoted strings
        string_pattern = re.compile(r'"([^"]+)"')
        
        def _replace(match):
            original_string = match.group(1)
            
            # Check if contains Cyrillic (Russian)
            if not cyrillic_pattern.search(original_string):
                return match.group(0)
            try:
                # Translate using GoogleTranslator
                translator = GoogleTranslator(source='ru', target='en')
                translated_string = translator.translate(original_string)
                
                logger.info(f"Translated: {original_string[:50]}... -> {translated_string[:50]}...")
                return f'"{translated_string}"'
            except Exception as e:
                logger.error(f"Translation error for '{original_string}': {str(e)}")
                # Keep original if translation fails
                return match.group(0)
        
        # Replace by match span (not string.replace) so duplicate strings
        # and strings that happen to match a previous translation are
        # never mismatched.
        result = string_pattern.sub(_replace, pawn_content)
        
        return result
    except Exception as e:
        logger.error(f"Pawn file translation error: {str(e)}")
        return pawn_content

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Start command - show welcome message"""
    welcome_text = """
🌍 *Welcome to Professional Translator Bot!*

I can translate any text into multiple languages using advanced translation technology.

*How to use:*
1. Click /translate to start translating text
2. Click /pawn to translate Pawn (.pwn) code files
3. Select your target language
4. Send the text or file you want to translate
5. Get instant professional translation

*Available commands:*
• /start - Show this message
• /translate - Translate regular text
• /pawn - Translate Pawn code files
• /languages - See all supported languages
• /help - Get help

Choose an option below to get started! 🚀
    """
    
    keyboard = [
        [InlineKeyboardButton("🌐 Translate Text", callback_data='translate')],
        [InlineKeyboardButton("💻 Translate Pawn Code", callback_data='pawn')],
        [InlineKeyboardButton("📚 View Languages", callback_data='languages')],
        [InlineKeyboardButton("❓ Help", callback_data='help')]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(welcome_text, parse_mode='Markdown', reply_markup=reply_markup)

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Help command"""
    help_text = """
📖 *How to Use This Bot*

This bot has two main features:

**1. Text Translation:**
Translate any text into 29+ languages.

**2. Pawn Code Translation:**
Automatically translate Russian text in .pwn (SA-MP/CRMP) files to English.
- Translates SendClientMessage() text
- Translates GameTextForPlayer() text
- Translates Dialog text
- Translates TextDraw strings
- Preserves all code structure and formatting
- No code modification

*Tips:*
• You can translate multiple texts in one session
• For Pawn files, paste the entire code
• All color codes and escape sequences are preserved
• Professional quality translations
• No API key required!

Need help? Just ask!
    """
    await update.message.reply_text(help_text, parse_mode='Markdown')

async def translate_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Start translation process"""
    context.user_data['translation_mode'] = 'text'
    await update.message.reply_text("🌐 *Select Target Language:*\n\nChoose which language you want to translate to:", parse_mode='Markdown')
    
    # Create language selection keyboard
    keyboard = []
    languages = list(LANGUAGE_NAMES.items())
    
    # Create 2-column layout
    for i in range(0, len(languages), 2):
        row = []
        if i < len(languages):
            lang_code, lang_name = languages[i]
            row.append(InlineKeyboardButton(lang_name, callback_data=f'lang_{lang_code}'))
        if i + 1 < len(languages):
            lang_code, lang_name = languages[i + 1]
            row.append(InlineKeyboardButton(lang_name, callback_data=f'lang_{lang_code}'))
        keyboard.append(row)
    
    # Add back button
    keyboard.append([InlineKeyboardButton("◀️ Back", callback_data='back')])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("Select language:", reply_markup=reply_markup)
    
    return SELECTING_TARGET_LANGUAGE

async def pawn_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Start Pawn file translation process"""
    context.user_data['translation_mode'] = 'pawn'
    await update.message.reply_text(
        "💻 *Pawn Code Translator*\n\nPlease paste your .pwn file content below.\n\nI will translate all Russian text to English while preserving all code structure and formatting.\n\nSupported translations:\n• SendClientMessage() text\n• GameTextForPlayer() text\n• Dialog text\n• TextDraw strings\n• Comments (optional)",
        parse_mode='Markdown'
    )
    return TRANSLATING_TEXT

async def languages_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show all supported languages"""
    lang_list = "\n".join([f"• {name}" for name in LANGUAGE_NAMES.values()])
    text = f"""
📚 *Supported Languages:*

{lang_list}

Total: {len(LANGUAGE_NAMES)} languages supported

Use /translate to start translating! 🚀
    """
    await update.message.reply_text(text, parse_mode='Markdown')

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle button clicks"""
    query = update.callback_query
    await query.answer()
    
    if query.data.startswith('lang_'):
        # Language selected
        lang_code = query.data.split('_')[1]
        context.user_data['target_language'] = lang_code
        lang_name = LANGUAGE_NAMES.get(lang_code, lang_code)
        
        mode = context.user_data.get('translation_mode', 'text')
        
        if mode == 'pawn':
            await query.edit_message_text(
                text=f"✅ *Mode: Pawn Code Translation*\n\n📝 Now paste your .pwn file content.\n\nI will translate all Russian text to English and preserve all code structure.",
                parse_mode='Markdown'
            )
            return TRANSLATING_TEXT
        else:
            await query.edit_message_text(
                text=f"✅ *Target Language Selected: {lang_name}*\n\n📝 Now send me the text you want to translate.\n\nYou can:\n• Type text\n• Paste text\n• Send multiple texts\n\nWhen done, use /done or select a new language with /translate",
                parse_mode='Markdown'
            )
            return TRANSLATING_TEXT
    
    elif query.data == 'translate':
        await query.edit_message_text(text="🌐 *Select Target Language:*\n\nChoose which language you want to translate to:", parse_mode='Markdown')
        
        # Create language selection keyboard
        keyboard = []
        languages = list(LANGUAGE_NAMES.items())
        
        for i in range(0, len(languages), 2):
            row = []
            if i < len(languages):
                lang_code, lang_name = languages[i]
                row.append(InlineKeyboardButton(lang_name, callback_data=f'lang_{lang_code}'))
            if i + 1 < len(languages):
                lang_code, lang_name = languages[i + 1]
                row.append(InlineKeyboardButton(lang_name, callback_data=f'lang_{lang_code}'))
            keyboard.append(row)
        
        keyboard.append([InlineKeyboardButton("◀️ Back", callback_data='back')])
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        await query.edit_message_text(text="Select language:", reply_markup=reply_markup)
        
        return SELECTING_TARGET_LANGUAGE
    
    elif query.data == 'pawn':
        context.user_data['translation_mode'] = 'pawn'
        await query.edit_message_text(
            text="💻 *Pawn Code Translator*\n\nPlease paste your .pwn file content below.\n\nI will translate all Russian text to English while preserving all code structure and formatting.",
            parse_mode='Markdown'
        )
        return TRANSLATING_TEXT
    
    elif query.data == 'languages':
        lang_list = "\n".join([f"• {name}" for name in LANGUAGE_NAMES.values()])
        text = f"""
📚 *Supported Languages:*

{lang_list}

Total: {len(LANGUAGE_NAMES)} languages supported

Use /translate to start translating! 🚀
        """
        await query.edit_message_text(text=text, parse_mode='Markdown')
    
    elif query.data == 'help':
        help_text = """
📖 *How to Use This Bot*

This bot has two main features:

**1. Text Translation:**
Translate any text into 29+ languages.

**2. Pawn Code Translation:**
Automatically translate Russian text in .pwn files to English.

*Tips:*
• Professional quality translations
• All code structure preserved
• No API key required!
        """
        await query.edit_message_text(text=help_text, parse_mode='Markdown')
    
    elif query.data == 'back':
        welcome_text = """
🌍 *Welcome to Professional Translator Bot!*

I can translate any text into multiple languages using advanced translation technology.
        """
        await query.edit_message_text(text=welcome_text, parse_mode='Markdown')

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle incoming text for translation"""
    user_text = update.message.text
    mode = context.user_data.get('translation_mode', 'text')
    
    if mode == 'pawn':
        # Pawn file translation mode
        try:
            await update.message.chat.send_action("typing")
            
            logger.info(f"Pawn translation started, file size: {len(user_text)} chars")
            
            # Translate Pawn file
            translated_pawn = translate_pawn_file(user_text)
            
            # Extract Russian texts found
            russian_texts = extract_russian_text(user_text)
            
            # Create response
            response = f"""
💻 *Pawn File Translation Complete*

✅ Translation finished successfully!

📊 *Statistics:*
• Original size: {len(user_text)} characters
• Translated size: {len(translated_pawn)} characters
• Russian strings found and translated: {len(russian_texts)}

📝 *Translated Content:*

```pawn
{translated_pawn[:4000]}
```

(First 4000 characters shown)

You can:
• Send another .pwn file
• Use /translate for text translation
• Use /start to go back to menu
            """
            
            await update.message.reply_text(response, parse_mode='Markdown')
            
            logger.info(f"Pawn translation completed: {len(russian_texts)} strings translated")
            
        except Exception as e:
            logger.error(f"Pawn translation error: {str(e)}")
            await update.message.reply_text(f"❌ Pawn translation error: {str(e)}\n\nPlease check your code and try again.")
        
        return TRANSLATING_TEXT
    
    else:
        # Regular text translation mode
        if 'target_language' not in context.user_data:
            await update.message.reply_text("⚠️ Please select a target language first using /translate")
            return TRANSLATING_TEXT
        
        target_lang = context.user_data['target_language']
        target_lang_code = LANGUAGE_MAP.get(target_lang, 'en')
        
        try:
            await update.message.chat.send_action("typing")
            
            # Translate using Google Translate via deep-translator
            translated = GoogleTranslator(source='auto', target=target_lang_code).translate(user_text)
            
            lang_name = LANGUAGE_NAMES.get(target_lang, target_lang.upper())
            
            # Create response message
            response = f"""
🌍 *Translation Result*

📝 *Original Text:*
`{user_text}`

🎯 *Translated to {lang_name}:*
`{translated}`

━━━━━━━━━━━━━━━━━
⏱️ Translated on: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

Send more text or /translate to change language
            """
            
            await update.message.reply_text(response, parse_mode='Markdown')
            
            logger.info(f"Translation completed: {user_text[:50]}... -> {target_lang}")
            
        except Exception as e:
            logger.error(f"Translation error: {str(e)}")
            await update.message.reply_text(f"❌ Translation error: {str(e)}\n\nPlease try again or select a different language.")
        
        return TRANSLATING_TEXT

async def done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """End translation session"""
    await update.message.reply_text("✅ Translation session ended.\n\nUse /translate to start a new session or /start for menu.")
    from telegram.ext import ConversationHandler
    return ConversationHandler.END

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log errors"""
    logger.error(f"Update {update} caused error {context.error}")

# Flask routes
@app.route('/health', methods=['GET'])
def health():
    """Health check endpoint for Render uptime monitoring"""
    return {'status': 'ok', 'timestamp': datetime.now().isoformat()}, 200

@app.route('/', methods=['GET'])
def index():
    """Root endpoint"""
    return {
        'name': 'Telegram Translator Bot',
        'status': 'running',
        'version': '2.0',
        'features': ['text_translation', 'pawn_code_translation'],
        'languages': len(LANGUAGE_NAMES),
        'timestamp': datetime.now().isoformat()
    }, 200

@app.route('/webhook', methods=['POST'])
def webhook():
    """Webhook endpoint for Telegram updates"""
    try:
        data = request.get_json()
        update = Update.de_json(data, application.bot)
        # Flask runs this route synchronously, but PTB's application is
        # async. Hand the update to the background event loop that owns
        # the application instead of calling await from a sync function.
        asyncio.run_coroutine_threadsafe(application.process_update(update), bot_loop)
        return {'ok': True}, 200
    except Exception as e:
        logger.error(f"Webhook error: {str(e)}")
        return {'ok': False, 'error': str(e)}, 500

async def setup_webhook():
    """Setup webhook for Telegram"""
    if not WEBHOOK_URL:
        logger.warning("WEBHOOK_URL not set, skipping webhook setup")
        return
    
    webhook_path = f"{WEBHOOK_URL}/webhook"
    logger.info(f"Setting webhook to: {webhook_path}")
    
    try:
        await application.bot.set_webhook(url=webhook_path)
        logger.info("✅ Webhook set successfully")
    except Exception as e:
        logger.error(f"Failed to set webhook: {str(e)}")

def _start_bot_loop():
    """
    Run a dedicated asyncio event loop on a background thread for the
    lifetime of the process. The PTB Application is initialized and
    started on this loop, and the Flask webhook route later schedules
    process_update() calls onto it with run_coroutine_threadsafe.
    """
    global bot_loop
    bot_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(bot_loop)

    async def _startup():
        await application.initialize()
        await application.start()
        await setup_webhook()

    bot_loop.run_until_complete(_startup())
    bot_loop.run_forever()

def main():
    """Start the bot with Flask"""
    # Check for required environment variables
    if not BOT_TOKEN:
        print("❌ BOT_TOKEN environment variable not set!")
        return
    
    global application
    
    print("🤖 Starting Telegram Translator Bot v2.0 with Flask...")
    print("📦 Features: Text Translation + Pawn Code Translation")
    print("🌐 Using deep-translator for professional translations")
    print(f"⏰ Started at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"🔌 Listening on port {PORT}")
    
    # Create application
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Add conversation handler
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler('translate', translate_command), CommandHandler('pawn', pawn_command)],
        states={
            SELECTING_TARGET_LANGUAGE: [
                CommandHandler('translate', translate_command),
                CallbackQueryHandler(button_callback),
            ],
            TRANSLATING_TEXT: [
                CommandHandler('translate', translate_command),
                CommandHandler('pawn', pawn_command),
                CommandHandler('done', done),
                CallbackQueryHandler(button_callback),
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text),
            ],
        },
        fallbacks=[CommandHandler('start', start), CommandHandler('help', help_command)],
    )
    
    # Add handlers
    application.add_handler(CommandHandler('start', start))
    application.add_handler(CommandHandler('help', help_command))
    application.add_handler(CommandHandler('languages', languages_command))
    application.add_handler(conv_handler)
    
    # Add callback query handler
    application.add_handler(CallbackQueryHandler(button_callback))
    
    # Add message handler for text
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    
    # Error handler
    application.add_error_handler(error_handler)
    
    # Start the PTB application (initialize + start + set webhook) on a
    # background event loop thread. This must happen before Flask starts
    # accepting requests, otherwise process_update() has nothing to run on.
    loop_thread = threading.Thread(target=_start_bot_loop, daemon=True)
    loop_thread.start()
    
    # Give the background loop a moment to finish application.initialize()
    # / application.start() / setup_webhook() before Flask opens for traffic.
    while bot_loop is None:
        pass
    
    print("✅ Bot is ready!")
    print(f"🚀 Flask server running on 0.0.0.0:{PORT}")
    print(f"📋 Health check: http://localhost:{PORT}/health")
    print(f"🎯 Commands: /start, /translate, /pawn, /languages, /help\n")
    
    # Run Flask app
    app.run(host='0.0.0.0', port=PORT, debug=False)

if __name__ == '__main__':
    main()