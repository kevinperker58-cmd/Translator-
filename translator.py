import google.generativeai as genai
from config import GEMINI_API_KEY
import typing_extensions as typing
import time

# Gemini কনফিগারেশন
genai.configure(api_key=GEMINI_API_KEY)

# স্ট্রাকচার্ড আউটপুটের জন্য স্কিমা তৈরি (যাতে লাইন মিস না হয়)
class TranslationResponse(typing.TypedDict):
    translated_lines: list[str]

def translate_chunks(lines: list[str], max_retries=3) -> list[str]:
    """রাশিয়ান লাইনের একটি লিস্টকে ইংলিশে ট্রান্সলেট করে"""
    if not lines:
        return []

    # সিস্টেম ইন্সট্রাকশন: তাকে কঠোরভাবে নির্দেশ দেওয়া হচ্ছে
    system_instruction = (
        "You are a precise Russian-to-English translator. "
        "Your task is to translate each line in the provided list. "
        "CRITICAL RULES:\n"
        "1. DO NOT skip, omit, or delete any line.\n"
        "2. The output list MUST have the exact same number of elements as the input list.\n"
        "3. Maintain the original meaning and context perfectly."
    )

    model = genai.GenerativeModel(
        model_name="gemini-1.5-flash", # নিখুঁত ও দ্রুত কাজের জন্য ফ্ল্যাশ বেস্ট, বেশি বড় ফাইলের জন্য Pro ব্যবহার করতে পারেন
        system_instruction=system_instruction,
        generation_config={
            "response_mime_type": "application/json",
            "response_schema": TranslationResponse,
            "temperature": 0.3, # ক্রিয়েটিভিটি কমিয়ে একুরেসি বাড়ানোর জন্য low temperature
        }
    )

    prompt = f"Translate this list of Russian lines to English: {str(lines)}"

    for attempt in range(max_retries):
        try:
            response = model.generate_content(prompt)
            # JSON রেজাল্ট পার্স করা
            result = eval(response.text) # অথবা import json করে json.loads(response.text)
            translated_list = result.get("translated_lines", [])

            # ভ্যালিডেশন: ইনপুট আর আউটপুট লাইনের সংখ্যা সমান কিনা
            if len(translated_list) == len(lines):
                return translated_list
            else:
                print(f"Line mismatch detected. Retrying... (Attempt {attempt + 1})")
        
        except Exception as e:
            print(f"Error during translation: {e}. Waiting before retry...")
            time.sleep(5) # রেট লিমিট এড়াতে বা এরর হলে ৫ সেকেন্ড ওয়েট করবে (shomoy niye kaj korbe)
            
    # সব রিট্রাই ফেইল করলে সেফটি হিসেবে অরিজিনাল লাইনই ব্যাক দেওয়া বা এরর হ্যান্ডেল করা
    return ["[Translation Failed] " + line for line in lines]
  
