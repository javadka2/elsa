# ELSA v25 test plan

Run ELSA normally:

```bash
/usr/local/bin/python3 ~/Desktop/ELSA/main.py
```

## 1. Voice pronunciation / long reply

Ask:

```text
السا، در مورد صفحه نمایش و نتیجه جست‌وجو چند جمله توضیح بده.
```

Expected: `صفحه` should sound like `صَفحِه`, and a longer Persian answer should stay Persian instead of drifting into another language.

Then trigger a search result that prints paths. The exact paths should remain visible in Terminal, but TTS should say a short screen-reference sentence instead of reading `/Users/...`, underscores, extensions, or dates.

## 2. Rename follow-up

```text
روی Desktop یه فایل به اسم elsa_tool_test.txt بساز.
اسمش رو بکن elsa_tool_test_renamed.txt.
```

Expected: the real file on Desktop is renamed.

## 3. Trash safety

```text
فایل elsa_tool_test_renamed.txt رو بنداز تو Trash.
```

Expected: ELSA asks for confirmation and does NOT move it yet.

Then:

```text
تأیید می‌کنم.
```

Expected: file moves to macOS Trash.

## 4. Grounded existence search

Ask for a folder name that definitely does not exist:

```text
روی Desktop فولدر definitely_not_real_123 وجود داره؟
```

Expected: ELSA says it found nothing; it must not invent a folder.

Then ask about a real folder by its actual name and verify the returned path exists.

## 5. Python project discovery

```text
پروژه‌های پایتونم رو پیدا کن.
```

A directory containing `.py` files can now count as a Python project even if it has no `requirements.txt`.

## 6. Code content search without ripgrep dependency

```text
بین فایل‌هام بگرد ببین کجا FastAPI نوشته شده.
```

Expected: source-code matches are found even when `rg` is not installed, as long as the file is inside the requested search root.

## Regression checks (should remain unchanged)

```text
ولوم الان چنده؟
ولوم رو بذار روی ۳۰ درصد.
از کل صفحه اسکرین‌شات بگیر.
وضعیت باتری، رم، CPU و فضای دیسک رو بگو.
```

These were already working in v24 and were not redesigned in v25.
