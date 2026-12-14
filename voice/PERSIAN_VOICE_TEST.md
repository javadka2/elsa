# Persian voice validation with the existing Fish voice

## Goal

Test whether the existing public Fish Audio voice **Invisisble Woman** can speak
Persian while retaining its recognizable voice identity. This is a validation
step only: it does not create or clone a new voice, and it does not change the
production TTS configuration.

- Fish voice page: https://fish.audio/m/ca3cbbf1948741f5a5b1eccf6acc28ce
- Voice model ID: `ca3cbbf1948741f5a5b1eccf6acc28ce`
- The repository's current `voice/config.yaml` already contains this same ID.
- The Fish voice page identifies its demo as powered by S3 Pro.
- S3 Pro lists Persian as a Fluent language.

## Generate the Persian samples

From the repository root, update the branch and install the existing voice
dependencies if needed:

```bash
git checkout feature/emotion-engine
git pull origin feature/emotion-engine
voice/venv/bin/python -m pip install -r voice/requirements.txt
```

Ensure `FISH_API_KEY` is set in `voice/.env`. Do not paste the key into chat.

Run the six Persian samples (baseline plus five emotional deliveries):

```bash
voice/venv/bin/python -m voice.fish_emotion_smoke
```

The script defaults to:

- Existing configured Fish voice ID (the Invisisble Woman ID above)
- Model `s3-pro-free` by default, the free test tier serving the same S3 Pro model
- Language `fa`
- Six short requests, with an explicit confirmation prompt

Generated WAV files and `manifest.json` are written under
`voice/emotion_samples/<timestamp>/`. That directory is git-ignored.

To compare the old model with the same voice and Persian text, run:

```bash
voice/venv/bin/python -m voice.fish_emotion_smoke --model s2.1-pro
```

To test the English control samples too:

```bash
voice/venv/bin/python -m voice.fish_emotion_smoke --language both
```

The model, voice ID, language, first-audio latency and total generation time are
recorded in the manifest. The free tier has no latency or uptime guarantee; it is
for evaluation, not production. Fish currently lists the free S3 Pro tier through
December 31, 2026. Use `--model s3-pro` for the paid production endpoint or
`--model s2.1-pro` for comparison.

## Evaluation checklist

Listen for:

1. Correct Persian pronunciation and stress, including joined speech.
2. Natural Iranian Persian prosody, not an English-accented reading.
3. Similarity of timbre, pitch range and vocal identity to the existing English
   voice.
4. Whether the five emotional deliveries are audibly distinct without becoming
   exaggerated.
5. Whether the S3 Pro result is better than S2.1 Pro for this exact voice ID.

## Important boundaries

- Do not change `voice/config.yaml` or the production model based on the
  smoke-test result alone.
- Do not replace the English voice ID.
- If the public voice model does not preserve the desired identity in Persian,
  the next experiment is a consented, Persian-language reference recording or a
  separately created Persian voice. Do not assume a clone is necessary until
  this direct cross-language test has been heard.
- This is a real API test and may consume Fish Audio credits. The script asks
  before sending requests.
