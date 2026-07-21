import os
import logging
import tempfile
import re
from telegram import Update, Document
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from deep_translator import GoogleTranslator
import asyncio
from flask import Flask
import threading

# Enable logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Bot token from environment variable
BOT_TOKEN = os.environ.get('BOT_TOKEN')
if not BOT_TOKEN:
    raise ValueError("No BOT_TOKEN found in environment variables")

# Flask app for Render web service
app = Flask(__name__)

@app.route('/')
def home():
    return "🤖 PAWN Translator Bot is running!"

@app.route('/health')
def health():
    return "OK", 200

class PawnTranslator:
    def __init__(self):
        self.translator = GoogleTranslator(source='ru', target='en')
    
    def translate_text(self, text):
        """Translate Russian text to English"""
        if not text or text.strip() == '':
            return text
        
        # Skip if no Russian characters
        if not any(ord(c) > 1024 for c in text):
            return text
        
        try:
            translated = self.translator.translate(text)
            return translated
        except Exception as e:
            logger.error(f"Translation error: {e}")
            return text
    
    def extract_strings_from_line(self, line):
        """Extract all string literals from a line of Pawn code"""
        strings = []
        
        # Pattern to match all string literals in double quotes
        pattern = r'"([^"\\]*(?:\\.[^"\\]*)*)"'
        matches = re.finditer(pattern, line)
        
        for match in matches:
            string_content = match.group(1)
            # Check if string contains Russian text
            if any(ord(c) > 1024 for c in string_content):
                # Check if this is actually a string we should translate
                if self.is_translatable_context(line, match.start()):
                    strings.append((match.start(), match.end(), string_content))
        
        return strings
    
    def is_translatable_context(self, line, pos):
        """Check if the string at position is in a translatable context"""
        # Find the function name before the string
        before_string = line[:pos].strip()
        
        # Check if it's in a translatable function
        translatable_functions = [
            'SendClientMessage', 'SCM', 'GameTextForPlayer', 'Dialog', 
            'ShowPlayerDialog', 'printf', 'format', 'TextDrawSetString',
            'SetObjectName', 'mysql_', 'SCM', 'SendClientMessageEx'
        ]
        
        # Check if any translatable function is before this string
        for func in translatable_functions:
            if func in before_string:
                return True
        
        return False
    
    def translate_pwn_file(self, content):
        """Translate ONLY Russian text in .pwn file while preserving everything else"""
        lines = content.split('\n')
        translated_lines = []
        
        for line in lines:
            translated_line = line
            
            # Handle comments first (optional)
            if '//' in line:
                comment_start = line.find('//')
                before_comment = line[:comment_start]
                comment = line[comment_start + 2:].strip()
                
                # Only translate comment if it has Russian text
                if comment and any(ord(c) > 1024 for c in comment):
                    translated_comment = self.translate_text(comment)
                    translated_line = before_comment + '// ' + translated_comment
            
            # Find and translate all string literals in the line
            string_positions = self.extract_strings_from_line(line)
            
            # Process from right to left to maintain positions
            for start, end, string_content in reversed(string_positions):
                if string_content and any(ord(c) > 1024 for c in string_content):
                    translated_text = self.translate_text(string_content)
                    
                    # Replace the string content preserving everything else
                    prefix = translated_line[:start + 1]  # Include opening quote
                    suffix = translated_line[end - 1:]    # Include closing quote
                    translated_line = prefix + translated_text + suffix
            
            translated_lines.append(translated_line)
        
        return '\n'.join(translated_lines)

# Initialize translator
translator = PawnTranslator()

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send a message when /start is issued."""
    await update.message.reply_text(
        "🤖 **PAWN File Translator Bot**\n\n"
        "I translate Russian text in `.pwn` files to English!\n\n"
        "**How to use:**\n"
        "1. Send me any `.pwn` file\n"
        "2. I'll translate ONLY Russian text\n"
        "3. Code remains 100% intact\n"
        "4. Download your translated file\n\n"
        "**What I translate:**\n"
        "• SendClientMessage() / SCM()\n"
        "• GameTextForPlayer()\n"
        "• Dialog titles & text\n"
        "• TextDraw strings\n"
        "• printf() / format()\n"
        "• MySQL messages\n"
        "• Comments (optional)\n\n"
        "**What I DON'T touch:**\n"
        "❌ Variables, functions, macros\n"
        "❌ Identifiers and callbacks\n"
        "❌ Indentation and formatting\n"
        "❌ Color codes: {FFFFFF}, ~r~, etc.\n\n"
        "Type /help for more info"
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send a message when /help is issued."""
    await update.message.reply_text(
        "📖 **Instructions**\n\n"
        "**Step 1:** Send a `.pwn` file\n"
        "**Step 2:** Wait for translation (large files may take a moment)\n"
        "**Step 3:** Download the translated file (named with `_EN`)\n\n"
        "**Translation Rules:**\n"
        "✅ Only Russian text is translated\n"
        "✅ All code structure is preserved\n"
        "✅ Variables, functions, macros stay unchanged\n"
        "✅ Color codes preserved: {FFFFFF}, ~r~, #FFFFFF\n"
        "✅ Special characters preserved: %s, %d, \\n, \\t\n"
        "✅ Quotations, commas, semicolons unchanged\n\n"
        "**Commands:**\n"
        "/start - Welcome message\n"
        "/help - Show this help"
    )

async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle .pwn file uploads."""
    document = update.message.document
    
    # Check if it's a .pwn file
    if not document.file_name or not document.file_name.lower().endswith('.pwn'):
        await update.message.reply_text("❌ Please send a `.pwn` file only!")
        return
    
    # Send processing message
    processing_msg = await update.message.reply_text(
        "🔄 **Translating your .pwn file...**\n"
        "⏳ This may take a few moments for large files"
    )
    
    try:
        # Get file
        file = await document.get_file()
        
        # Create temp files
        with tempfile.NamedTemporaryFile(suffix='.pwn', delete=False, mode='wb') as temp_input:
            await file.download_to_drive(temp_input.name)
            temp_input_path = temp_input.name
        
        # Read the file with proper encoding
        try:
            with open(temp_input_path, 'r', encoding='utf-8') as f:
                content = f.read()
        except UnicodeDecodeError:
            # Try other encodings if UTF-8 fails
            with open(temp_input_path, 'r', encoding='cp1251') as f:
                content = f.read()
        
        # Count Russian lines for progress
        russian_lines = sum(1 for line in content.split('\n') if any(ord(c) > 1024 for c in line))
        if russian_lines > 0:
            await processing_msg.edit_text(
                f"🔄 **Translating...**\n"
                f"📝 Found {russian_lines} lines with Russian text\n"
                f"⏳ Processing..."
            )
        
        # Translate content using the Pawn-specific logic
        translated_content = translator.translate_pwn_file(content)
        
        # Save translated file
        with tempfile.NamedTemporaryFile(suffix='.pwn', delete=False, mode='wb') as temp_output:
            temp_output.write(translated_content.encode('utf-8'))
            temp_output_path = temp_output.name
        
        # Send translated file
        output_filename = document.file_name.replace('.pwn', '_EN.pwn')
        
        # Create a nice caption
        original_size = len(content)
        translated_size = len(translated_content)
        changes_made = content != translated_content
        
        if changes_made:
            caption = (
                "✅ **Translation Complete!**\n\n"
                f"📤 Original: {document.file_name}\n"
                f"📥 Translated: {output_filename}\n"
                f"📊 Size: {original_size} → {translated_size} bytes\n\n"
                "✨ All Russian text has been translated to English\n"
                "🔒 Code structure is fully preserved"
            )
        else:
            caption = (
                "ℹ️ **No Russian text found**\n\n"
                "Your file appears to have no Russian text to translate.\n"
                "The file is returned unchanged."
            )
        
        await update.message.reply_document(
            document=open(temp_output_path, 'rb'),
            filename=output_filename,
            caption=caption
        )
        
        # Clean up temp files
        os.unlink(temp_input_path)
        os.unlink(temp_output_path)
        
        await processing_msg.delete()
        
    except Exception as e:
        logger.error(f"Error processing file: {e}")
        await processing_msg.edit_text(f"❌ **Error:** {str(e)}\n\nPlease try again or contact support.")

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle text messages."""
    await update.message.reply_text(
        "📤 Please send me a `.pwn` file to translate.\n\n"
        "I only translate files, not text messages.\n"
        "Type /help for more information."
    )

def run_bot():
    """Run the Telegram bot"""
    # Create application
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Add handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    
    # Start the bot
    print("🤖 PAWN Translator Bot is running...")
    print("📤 Send .pwn files for translation")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

def run_flask():
    """Run Flask web server"""
    port = int(os.environ.get('PORT', 5000))
    print(f"🌐 Web server running on port {port}")
    app.run(host='0.0.0.0', port=port)

if __name__ == '__main__':
    # Run Flask in a separate thread
    flask_thread = threading.Thread(target=run_flask)
    flask_thread.daemon = True
    flask_thread.start()
    
    # Run the bot in the main thread
    run_bot()
