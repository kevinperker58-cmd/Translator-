# 🌍 Professional Telegram Translator Bot

A powerful Telegram bot that translates text into 29+ languages using the professional DeepL translation API.

## ✨ Features

- 🌐 **Multi-Language Support**: 29+ languages including English, Spanish, French, German, Russian, Chinese, Japanese, Arabic, and more
- 🚀 **Professional Translations**: Uses DeepL API for high-quality, human-like translations
- 💬 **Interactive Interface**: Beautiful Telegram UI with inline buttons and keyboard layouts
- ⚡ **Fast & Reliable**: Instant translation responses
- 🔄 **Continuous Sessions**: Translate multiple texts without restarting
- 📝 **Clean Format**: Well-organized translation output with timestamps
- 🛡️ **Error Handling**: Robust error management and user-friendly error messages

## 🚀 Deployment on Render

### Prerequisites

- Telegram Bot Token from [BotFather](https://t.me/botfather)
- DeepL API Key (Free tier available at [deepl.com](https://www.deepl.com/en/docs-api))
- GitHub account for code hosting

### Step-by-Step Deployment

1. **Fork/Clone this repository** to your GitHub account

2. **Create a Render Account**
   - Go to [render.com](https://render.com)
   - Sign up with your GitHub account

3. **Create a New Service**
   - Click "New +"
   - Select "Web Service"
   - Connect your GitHub repository
   - Select the Telegram repository

4. **Configure Environment Variables**
   - Name: `translator-bot`
   - Runtime: `Python 3.11`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `python bot.py`

5. **Add Environment Variables**
   - Click "Environment"
   - Add the following:
     ```
     BOT_TOKEN=your_telegram_bot_token
     DEEPL_API_KEY=your_deepl_api_key
     ```

6. **Deploy**
   - Click "Create Web Service"
   - Wait for deployment to complete
   - Your bot will be live!

## 💻 Local Development

### Installation

1. Clone the repository:
```bash
git clone https://github.com/dg6746843-cmyk/Telegram.git
cd Telegram
```

2. Create a virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
```

3. Install dependencies:
```bash
pip install -r requirements.txt
```

4. Create `.env` file:
```bash
cp .env.example .env
```

5. Add your credentials to `.env`:
```
BOT_TOKEN=your_telegram_bot_token
DEEPL_API_KEY=your_deepl_api_key
```

6. Run the bot:
```bash
python bot.py
```

## 📖 How to Use

1. **Start the Bot**: Send `/start` command
2. **Select Language**: Click `/translate` and choose your target language
3. **Send Text**: Type or paste the text you want to translate
4. **Get Translation**: The bot will instantly translate your text
5. **Continue**: Send more text or use `/translate` to change language

## 🎯 Supported Languages

- 🇬🇧 English
- 🇪🇸 Spanish
- 🇫🇷 French
- 🇩🇪 German
- 🇮🇹 Italian
- 🇵🇹 Portuguese
- 🇷🇺 Russian
- 🇯🇵 Japanese
- 🇨🇳 Chinese
- 🇸🇦 Arabic
- 🇮🇳 Hindi
- 🇰🇷 Korean
- 🇹🇷 Turkish
- 🇵🇱 Polish
- 🇳🇱 Dutch
- 🇸🇪 Swedish
- 🇩🇰 Danish
- 🇫🇮 Finnish
- 🇳🇴 Norwegian
- 🇬🇷 Greek
- 🇺🇦 Ukrainian
- 🇧🇬 Bulgarian
- 🇨🇿 Czech
- 🇭🇺 Hungarian
- 🇷🇴 Romanian
- 🇸🇰 Slovak
- 🇸🇮 Slovenian
- And more...

## 🛠️ Technologies Used

- **python-telegram-bot** (v20.7) - Telegram Bot API wrapper
- **deepl** (v1.17.0) - DeepL translation API
- **python-dotenv** (v1.0.0) - Environment variable management

## 📊 API Information

### DeepL API
- **Website**: [deepl.com](https://www.deepl.com)
- **Free Tier**: 500,000 characters per month
- **Paid Tier**: Higher limits available

### Telegram Bot API
- **Documentation**: [core.telegram.org/bots/api](https://core.telegram.org/bots/api)
- **Get Token**: [BotFather](https://t.me/botfather)

## 🔒 Security Tips

- ✅ Never commit `.env` file to GitHub
- ✅ Keep API keys private and secure
- ✅ Use environment variables for sensitive data
- ✅ Rotate API keys regularly
- ✅ Monitor bot usage for suspicious activity

## 📝 Commands

- `/start` - Show welcome message and main menu
- `/translate` - Start translation process
- `/languages` - View all supported languages
- `/help` - Show help information
- `/done` - End current translation session

## 🐛 Troubleshooting

### Bot not responding
- Check if BOT_TOKEN is correct
- Verify internet connection
- Check Render service status

### Translation errors
- Verify DEEPL_API_KEY is correct
- Check your DeepL API quota
- Ensure text is not empty

### Render deployment issues
- Check build logs in Render dashboard
- Verify environment variables are set correctly
- Ensure requirements.txt is properly formatted

## 📞 Support

For issues and questions:
1. Check existing GitHub issues
2. Create a new GitHub issue with detailed description
3. Include error messages and bot logs

## 📄 License

This project is open source and available under the MIT License.

## 🙏 Acknowledgments

- DeepL for providing professional translation API
- Telegram Bot API documentation
- Python Telegram Bot library developers

---

**Made with ❤️ by dg6746843-cmyk**

**Last Updated**: 2026-07-22

*Your bot is now running 24/7 on Render with professional translations!* 🚀
