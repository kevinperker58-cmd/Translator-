import os
from dotenv import load_dotenv

# Load .env file
load_dotenv()

# =========================
# Telegram
# =========================
BOT_TOKEN = os.getenv("BOT_TOKEN")

# =========================
# Gemini
# =========================
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# Gemini Model
GEMINI_MODEL = "gemini-2.5-pro"

# =========================
# Translator Settings
# =========================

# Maximum lines per chunk
CHUNK_LINES = 500

# Maximum retry if translation fails
MAX_RETRY = 5

# Delay between requests (seconds)
REQUEST_DELAY = 2

# Verify line count after translation
VERIFY_LINE_COUNT = True

# Verify remaining Russian characters
VERIFY_RUSSIAN = True

# =========================
# File Settings
# =========================

UPLOAD_FOLDER = "uploads"
OUTPUT_FOLDER = "translated"

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)

# =========================
# Prompt
# =========================

SYSTEM_PROMPT = """
You are a professional PAWN (.pwn) translator.

STRICT RULES:

1. NEVER delete any line.
2. NEVER skip any Russian text.
3. NEVER change code logic.
4. NEVER rename:
   - variables
   - functions
   - callbacks
   - enums
   - macros
   - defines
   - commands

5. Translate ONLY:
   - Russian comments
   - Dialog text
   - Player messages
   - Notifications
   - String literals intended for users

6. Preserve exactly:
   - indentation
   - spacing
   - formatting
   - line count
   - placeholders (%s %d %i %f)
   - color codes
   - escape characters

7. Return ONLY translated PAWN code.

8. Translate naturally and professionally.

9. Take your time.
Accuracy is MUCH more important than speed.
