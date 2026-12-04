# ELSA v26 focused test plan

1. Chat streaming
   - Ask a multi-paragraph question. Text should appear token-by-token after `ELSA:` instead of all at once.

2. Voice smoothness/pronunciation
   - `درباره صفحه نمایش و نتیجه جست‌وجو چند پاراگراف توضیح بده.`
   - Listen specifically for «صفحه» and for gaps/stuttering across a long reply.

3. Malloc noise
   - Run several chat/search/tool requests. The Terminal should not print `MallocStackLogging: can't turn off...` child-process warnings.

4. Folder contents
   - Find a real folder, then say: `فایل‌ها و فولدرهای درونش رو نشون بده.`
   - It must list immediate children, including folders.
   - Ask: `روی Desktop چه فایل و فولدرهایی دارم؟`
   - It must list all visible immediate Desktop items up to the configured limit.

5. Trash safety
   - Create `elsa_v26_trash_test.txt` on Desktop.
   - Say: `فایل elsa_v26_trash_test.txt رو بنداز تو Trash.`
   - ELSA must ask for confirmation and must NOT move it yet.
   - Say: `تأیید می‌کنم.`
   - Only then should the file move to `~/.Trash`.
