# ELSA v29 test plan

1. Prepare MOSS cache once:
   `~/ELSA-OmniVoiceLab/.venv/bin/python voice/cache_moss_model.py`
2. Start ELSA normally.
3. Confirm startup says Voice ready before `You:` appears.
4. Ask a 4–6 sentence Persian question. Confirm:
   - text still streams immediately;
   - voice starts after the first complete phrase;
   - no multi-second stop at every period;
   - Persian marks such as `اَ اِ اُ اً اٍ اٌ اّ اْ` survive TTS normalization.
5. Ask a mixed Persian/English sentence containing `Python`, `FastAPI`, and `Deep Learning`.
6. Search for a known file without naming Desktop/Downloads; it should use Mac-wide search.
7. Search/read a file in `~/Library` or another readable location outside Desktop/Documents/Downloads.
8. Open/reveal that result. Confirm read-only actions work outside Home aliases.
9. Re-test rename/trash inside Home and verify confirmation behavior is unchanged.
