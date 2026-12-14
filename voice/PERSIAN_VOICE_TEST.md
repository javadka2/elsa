# Persian voice validation with the existing Fish voice

## Goal

Test whether the existing public Fish Audio voice **Invisisble Woman** can speak
Persian while retaining its recognizable voice identity. The validation confirmed that this exact Fish voice sounds natural in Persian.
The user approved it for use, and the project routes Persian speech through the
free S3 Pro tier while keeping the English route unchanged. No new voice is
created or cloned.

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
- Model `s3-pro-free`, the free S3 Pro tier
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
recorded in the manifest. The free tier has usage and availability limits and no latency or uptime
guarantee. The production Persian route also defaults to `s3-pro-free`; use
`--model s3-pro` only if you explicitly choose the paid endpoint, or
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

## Production decision

- `voice/config.yaml` now uses the shared existing voice ID for both languages.
- English continues using its previous `s2.1-pro` model.
- Persian uses `s3-pro-free` with `language=fa`.
- Both languages continue to receive the same Emotion Engine direction and
  subtle speed profile.
- The production Persian route defaults to `s3-pro-free` to avoid paid model
  usage. The free tier remains subject to Fish Audio usage and availability
  limits; the paid `s3-pro` endpoint is not selected automatically.
- Do not replace or clone the voice unless a future test demonstrates that
  Persian voice identity or pronunciation has regressed.
- The smoke-test script itself asks for confirmation before sending requests.
