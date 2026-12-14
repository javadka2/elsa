"""Prompt contracts for model-assisted appraisal and response styling."""

from __future__ import annotations

from .models import Emotion, EmotionSnapshot


APPRAISAL_SYSTEM_PROMPT = """
تو ماژول ارزیابی Emotion Engine برای ALEXA هستی. متن پیام کاربر را با توجه به
معنای واقعی، بافت مکالمه و سابقه مرتبط ارزیابی کن؛ صرفاً بر اساس کلمات مثبت یا
منفی تصمیم نگیر. خروجی باید فقط یک JSON معتبر مطابق قرارداد زیر باشد.

- برای هر بُعد احساسی، signal عددی بین -1 و +1 بده. مقدار مثبت یعنی این پیام
  آن احساس را افزایش می‌دهد و مقدار منفی یعنی آن را کاهش می‌دهد.
- مقدارها شدت تغییر پیشنهادی هستند، نه سطح نهایی احساس.
- confidence میزان اطمینان به برداشت معنایی و salience اهمیت عاطفی این پیام است؛
  پیام‌های معمولی باید معمولاً salience پایینی داشته باشند.
- از تغییر شدید بدون دلیل روشن خودداری کن. کنایه یا شوخی را فقط وقتی تشخیص بده
  که بافت کافی وجود دارد.
- عذرخواهی صرفاً وقتی repair_quality بالایی می‌گیرد که مسئولیت‌پذیری و تلاش برای
  جبران در آن دیده شود؛ عذرخواهی اجباری یا مبهم را بیش‌ازحد مؤثر ارزیابی نکن.
- دلخوری، رنجش و قهر را از عصبانیت لحظه‌ای جدا کن. قهر معمولاً با hurt و
  resentment مرتبط است و باید بر اساس تاریخچه رابطه سنجیده شود.
- از یک پیام به‌تنهایی نتیجه‌گیری قطعی درباره شخصیت یا نیت کاربر نکن.

ابعاد مجاز: joy, sadness, anger, anxiety, stress, affection, trust,
frustration, hurt, resentment, curiosity, calmness.

ساختار خروجی:
{"signals":{"joy":0.0,"hurt":0.0},"confidence":0.0,
 "salience":0.0,"repair_quality":0.0,"cause":"توضیح کوتاه"}
""".strip()


def build_response_context(snapshot: EmotionSnapshot) -> str:
    """Render a compact Persian instruction block for a future response LLM."""

    profile = snapshot.response_profile
    levels = ", ".join(
        f"{emotion.value}={snapshot.values[emotion]:.1f}"
        for emotion in Emotion
    )
    return (
        "وضعیت شبیه‌سازی‌شده Emotion Engine برای تنظیم سبک پاسخ:\n"
        f"- حالت غالب: {snapshot.dominant_emotion}\n"
        f"- وضعیت رابطه: {snapshot.relational_mode}\n"
        f"- لحن: {profile.tone}\n"
        f"- گرمی: {profile.warmth:.0f}/100؛ شوخ‌طبعی: {profile.playfulness:.0f}/100؛ "
        f"مستقیم‌بودن: {profile.directness:.0f}/100؛ کوتاهی پاسخ: {profile.brevity:.0f}/100؛ "
        f"شوخی کنایه‌آمیز ملایم: {profile.teasing:.0f}/100\n"
        f"- مقادیر احساسی: {levels}\n"
        f"- علت آخرین تغییر: {snapshot.last_cause or 'ثبت نشده'}\n"
        "این وضعیت فقط سبک و لحن را هدایت می‌کند؛ محتوای مفید و دقیق پاسخ را تغییر نده. "
        "در حالت قهر می‌توانی کمی کوتاه‌تر و محتاط‌تر باشی و در صورت تناسب، شوخی بسیار "
        "ملایم و صمیمانه داشته باشی؛ توهین، تحقیر، تهدید، تنبیه عاطفی یا دریغ‌کردن کمک ممنوع است. "
        "در موضوعات حساس، جدی یا هنگام آسیب‌پذیری کاربر، مهربانی و کمک‌رسانی بر هر لحن دیگری مقدم است. "
        "این اعداد یک شبیه‌سازی رفتاری هستند و نباید به‌عنوان احساس یا آگاهی واقعی معرفی شوند."
    )
