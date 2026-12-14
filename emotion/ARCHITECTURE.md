# Emotion Engine architecture and integration contract

## Design goals

1. Keep all source code and tests within **emotion/**.
2. Make emotional changes continuous, bounded and explainable.
3. Separate language understanding from deterministic state transitions.
4. Keep short-lived moods distinct from persistent relationship signals.
5. Produce style guidance without taking ownership of response content.
6. Require explicit host integration; do not import ALEXA internals.

## Components

- **models.py**: emotion dimensions, appraisal input, immutable snapshots and
  response profile contracts.
- **engine.py**: deterministic state transition, saturation, time decay,
  relationship-mode derivation and JSON-compatible persistence.
- **integration.py**: the narrow adapter and EmotionAppraiser protocol expected
  from a future host-side LLM adapter.
- **prompting.py**: appraisal instructions and response-style context builder.
- **tests/**: isolated unit and contract tests.

## Data flow

~~~text
User message + relevant conversation context
                    |
                    v
        Host-provided EmotionAppraiser
                    |
                    v
             EmotionAssessment
                    |
                    v
              EmotionEngine
              /          \
       EmotionSnapshot   export_state()
              |
              v
      build_response_context()
              |
              v
   Host response-generation prompt
~~~

The appraisal model interprets the sentence and returns signed emotion signals.
The engine does not classify raw text, call an LLM, read chat history, or access
persistent storage. This separation makes the transition logic deterministic and
testable while allowing the host to choose its own model and persistence layer.

## Appraisal schema

EmotionAssessment fields:

- **signals**: map of supported dimensions to signed values in [-1, 1]. Positive
  raises a dimension; negative lowers it. Omitted dimensions do not change due to
  this interaction.
- **confidence**: confidence in the semantic interpretation, [0, 1].
- **salience**: emotional importance of this particular message, [0, 1]. Routine
  messages should have low salience.
- **repair_quality**: [0, 1], reserved for a credible apology or meaningful repair
  attempt. It gradually lowers hurt, resentment, anger and frustration, and can
  slightly restore trust and affection.
- **cause**: short, human-readable reason for the state change.
- **interaction_id**: optional host-generated trace identifier.

Default per-turn impact is **8 × confidence × salience × signal × sensitivity**.
The engine eases changes near 0 and 100, but does not suppress ordinary movement
near the midpoint. This makes small changes common and extreme jumps difficult.

## Time and persistence

The host should persist EmotionEngine.export_state() alongside its own
conversation/user state, keyed by the relationship or user identity according to
its privacy policy. Restore it with EmotionEngine.from_state(payload).
The host should pass timezone-aware UTC timestamps when deterministic replay or
testing is needed. The engine rejects time moving backwards.

Decay uses exponential half-lives. Short-term signals (for example stress,
curiosity and joy) relax relatively quickly. Relationship signals (trust,
affection and resentment) relax much more slowly. The defaults are tunable through
EmotionConfig without editing the host application.

## Response-style contract

EmotionSnapshot.response_profile exposes:

- **tone**: balanced, upbeat, warm, gentle, reassuring, firm or reserved.
- **warmth**, **playfulness**, **directness**, **brevity** and **teasing**: 0..100 controls.
- **relational_mode**: open, guarded or sulking.
- **guardrails**: constraints that prevent style from becoming hostile or coercive.

The host response model should use this profile to adjust phrasing, not to change
facts, permissions, safety decisions or the level of assistance. In a sulking
mode, reserved wording and mild affectionate teasing are allowed; humiliation,
threats, manipulation, prolonged silent treatment and withholding help are not.
A serious or vulnerable user message always takes precedence over playful style.

## Explicit non-goals for this branch

- No UI or Emotion indicator.
- No edits to ALEXA core, launchers, settings, **web_search/** or **voice/**.
- No automatic wiring into the conversation loop.
- No merge into the Web Search development branch.
- No external model/API or database dependency.

Those activities require a later, separately approved integration step.
