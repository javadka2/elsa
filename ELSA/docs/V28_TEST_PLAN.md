# ELSA v28 test plan

1. Ask for a multi-paragraph Persian explanation. Text should keep streaming while ELSA starts speaking after the first completed sentence, before the full answer has finished printing.
2. Ask a mixed Persian/English explanation containing `Deep Learning`, `FastAPI`, and `Python`.
3. Ask: `فولدر airbar-telegram-data-collector داخل مسیر downloads وجود داره؟`
4. Ask: `خب الان فولدر Telegram تو مسیر downloads وجود داره؟`
5. Ask: `تو مسیر Downloads چه فایل‌ها و فولدرهایی دارم؟` Results should show names only.
6. Ask to list the contents of one returned folder. Again, names only should be shown and spoken.
7. Confirm there are no huge Hugging Face signed URLs in the terminal. If MOSS cannot initialize, ELSA should quietly switch to OmniVoice fallback and log the full error to `~/Library/Logs/ELSA/voice-errors.log`.
