def split_into_chunks(text: str, chunk_size: int = 30) -> list[list[str]]:
    """টেক্সটকে লাইন বাই লাইন ভেঙে নির্দিষ্ট সাইজের চ্যাংকে রূপান্তর করে"""
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    return [lines[i:i + chunk_size] for i in range(0, len(lines), chunk_size)]
  
