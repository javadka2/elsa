# ELSA v27 test plan

## 1. Persian + English code-switching

Ask:

`یادگیری عمیق یا Deep Learning چطور کار می‌کنه؟ FastAPI و Python رو هم مثال بزن.`

Expected: Persian stays natural, while Deep Learning / FastAPI / Python are not
forced through Persian spelling rules.

## 2. Long smooth Persian speech

Ask for 3–4 paragraphs in Persian. Listen for continuous playback across paragraph
and internal streaming boundaries. Small natural punctuation pauses are expected;
large synthetic gaps are not.

## 3. Persian command containing a long Latin filename

`روی Desktop یه فایل به اسم elsa_v27_long_test_filename.txt بساز.`

Expected response language: Persian.

## 4. Folder resolution

First ask:

`روی Desktop چه فایل و فولدرهایی دارم؟`

Then:

`فایل و فولدرهای درون پوشه پایتون رو برام بخون.`

If both `py` and `python` exist, the request must choose `python` for «پایتون».
Then test the correction:

`نه نه فولدر python منظورمه`

Expected: a real `list_directory` result from that exact path, never an invented
README or remembered directory listing.

## 5. Regression checks

Confirm v26 behavior still works: Trash asks for confirmation, Volume works,
System Info works, Screenshot works, typed response streaming still works.
