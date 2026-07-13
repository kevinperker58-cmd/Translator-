import telebot
from config import TELEGRAM_BOT_TOKEN
from utils import split_into_chunks
from translator import translate_chunks
import time

bot = telebot.TeleBot(TELEGRAM_BOT_TOKEN)

@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    bot.reply_to(message, "Привет! আমাকে যেকোনো রাশিয়ান টেক্সট পাঠান, আমি কোনো লাইন বাদ না দিয়ে সম্পূর্ণ ইংলিশে অনুবাদ করে দেব।")

@bot.message_handler(func=lambda message: True)
def handle_translation(message):
    user_text = message.text
    processing_msg = bot.reply_to(message, "অনুবাদ করা হচ্ছে... সময় নিয়ে প্রতিটি লাইন নিখুঁতভাবে চেক করা হচ্ছে। অনুগ্রহ করে অপেক্ষা করুন।")
    
    # ৩০টি লাইন করে এক একটি চ্যাংক তৈরি হবে
    chunks = split_into_chunks(user_text, chunk_size=30)
    final_translations = []

    for index, chunk in enumerate(chunks):
        # অনুবাদ প্রক্রিয়া
        translated_chunk = translate_chunks(chunk)
        final_translations.extend(translated_chunk)
        
        # Gemini API Rate limit (RPM) এড়াতে প্রতি চ্যাংকের মাঝে একটু পজ দেওয়া (Shomoy niye kaj)
        if index < len(chunks) - 1:
            time.sleep(2) 

    # ফাইনাল আউটপুট তৈরি
    output_text = "\n".join(final_translations)
    
    # টেলিগ্রামের মেসেজ লিমিট (৪০০০ ক্যারেক্টার) হ্যান্ডেল করা
    if len(output_text) > 4000:
        for x in range(0, len(output_text), 4000):
            bot.send_message(message.chat.id, output_text[x:x+4000])
    else:
        bot.send_message(message.chat.id, output_text)
        
    bot.delete_message(message.chat.id, processing_msg.message_id)

if __name__ == "__main__":
    print("Bot is running...")
    bot.infinity_polling()
    
