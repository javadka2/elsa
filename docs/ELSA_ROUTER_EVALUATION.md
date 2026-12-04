# ELSA Stage 2.6 — Router evaluation

This is a dry-run evaluation. It does not execute tools or change files.

From the engine directory, with a Groq API key configured in macOS Keychain and internet access:

```bash
python3 evaluate_router.py
```

Enter any Persian or English sentence, including new paraphrases that are not
prewritten in the source. ELSA prints whether it would answer normally, route
to Expert, or request a registered tool. A proposed tool call is only displayed;
it is never executed by this script.

Use this to evaluate the configured model's actual intent understanding on the
target Mac. The offline regression suite validates safety gates and data flow,
but cannot prove the language model will classify every unseen sentence correctly.
