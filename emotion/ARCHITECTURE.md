# Emotion Engine architecture and integration contract

## Design goals

1. Keep all Emotion implementation, tests and documentation within **emotion/**.
2. Model stable personality separately from changing emotional state.
3. Let semantic appraisal choose whether a message changes anything and how much.
4. Appraise emotions jointly with relationship context, not as keyword scores.
5. Preserve important relational events without turning every message into memory.
6. Produce response-style guidance without taking ownership of response content.
7. Keep host integration narrow and dependency-injected; do not couple the module to ALEXA internals.

## Components

- **models.py**: emotion vocabulary, stable personality traits, appraisal inputs,
  emotional memories, immutable snapshots and response profile contracts.
- **engine.py**: direct model-selected state changes, time decay, memory storage,
  relational-mode derivation, response profile and JSON-compatible persistence.
- **integration.py**: narrow synchronous adapter contract.
- **runtime.py**: asynchronous model-backed appraisal and local persistence.
- **voice.py**: provider-neutral speech direction and subtle pacing derived from the full emotional snapshot.
- **prompting.py**: appraisal instructions, appraisal context and response-style context.
- **tests/**: independent unit, runtime and adapter contract tests.

## Two-layer state

### Stable personality

PersonalityProfile is configured independently from mood. It contains traits such
as sensitivity, warmth, playfulness, patience, assertiveness, curiosity,
forgiveness, trust-proneness, emotional reactivity, independence, pride, empathy,
jealousy-proneness, sociability and resilience.

Normal interactions do not mutate these traits. A future, explicit personality
development feature would need its own rules and tests; it must not be an accidental
side effect of mood changes.

### Dynamic emotional state

Emotion contains 33 initial dimensions. Every value is bounded to 0..100. The
engine stores the current level of each dimension, while the appraiser reasons
about the entire vector.

## Appraisal and direct changes

Data flow:

~~~text
Message + conversation context
              |
              v
Current snapshot + stable personality + emotional memories
              |
              v
      Host-provided EmotionAppraiser
              |
              v
        EmotionAssessment
        changes: {emotion: signed points}
              |
              v
          EmotionEngine
           /       \
    New snapshot   Updated memory
           |
           v
    Response profile context
           |
           v
  Host response-generation prompt
           |
           +----> WebSocket emotion snapshot ---> HUD panel
           |
           +----> Voice expression profile ---> Fish Audio / local TTS
~~~

EmotionAssessment.changes is already the model's selected direct change in points.
Missing dimensions and an empty mapping mean no change. There is no fixed
per-message maximum step, sensitivity multiplier, forced salience scale or
automatic polarity rule. The engine validates the proposal, applies the chosen
changes, and clamps resulting state to 0..100.

The model receives the current state and personality because an identical message
can have different meanings at different times. A reconciliation attempt during
a high-trust interaction may be welcomed; the same wording after repeated
dismissals may worsen hurt and distrust. The appraiser returns a coordinated
vector of changes, including interactions between related emotions.

## Emotional memory lifecycle

A memory is model-proposed, not automatically created for every message.
EmotionMemoryDraft contains a summary, importance, tags, event type, behavioral
stance and release condition. The engine stores it only if it passes
memory_min_importance and has a non-empty summary. The appraiser can propose a
repair only with a memory ID, a compatible repair type and an exact quote from
the current user message; the engine validates that evidence and the stored
release condition before resolving it.

EmotionalMemoryEntry stores a compact event summary, timestamp, importance, tags,
event type, emotional context, resolution status and durable behavioral stance. The engine bounds the number
of stored entries. Persistence and user identity association remain the host's
responsibility.

## Persistent behavioral commitments

A meaningful unresolved relationship memory may carry a durable `reserved`,
`guarded` or `firm` stance and a memory-specific release condition. The stance
is stored with the memory, survives natural mood decay and process restarts, and
is injected into every ordinary response context plus voice expression. The
appraiser cannot clear it with a bare memory ID: a repair must target the memory,
use an allowed repair type, quote exact evidence from the current user message,
meet the confidence threshold and satisfy the stored release condition. A
trust-repair commitment can require completed follow-through rather than a promise.
This continuity affects expression only; it never changes facts, permissions,
safety decisions or the level of assistance.

## Time dynamics

Each emotion has a configurable baseline and exponential half-life. Mood deviations
fade toward baseline at different speeds. Short-lived arousal and surprise decay
faster than trust, affection, hurt, resentment and admiration. Time decay is
independent from semantic message appraisal.

## Response-style contract

EmotionSnapshot.response_profile exposes:

- **tone**: balanced, upbeat, warm, gentle, reassuring, firm, reserved, cautious
  or curious.
- **warmth**, **playfulness**, **directness**, **brevity**, **teasing**,
  **emotional_openness** and **engagement**: 0..100 style controls.
- **relational_mode**: open, affectionate, guarded, sulking, angry or anxious.
- **style_markers**: contextual instructions such as acknowledge unresolved hurt,
  reduce cognitive load or express appreciation naturally.
- **guardrails**: no humiliation, threats, manipulation, emotional punishment or
  withholding help.

The response model should use this profile to adjust phrasing, word choice,
enthusiasm, openness and rhythm. It must not change facts, permissions, safety
decisions or the level of assistance. A serious or vulnerable user message
takes precedence over playful style.

## State persistence and compatibility

EmotionEngine.export_state() stores values, personality, memories, timestamp and
last cause. State version 3 persists each memory's behavioral stance and release
condition. from_state() remains compatible with version 1 and 2 state files;
older memories default to an open stance and acknowledgement-or-apology release.

## Current host integration

- The host injects its existing Groq chat client into EmotionRuntime; the runtime
  does not create another client or connection.
- Before routing each user turn, the host asks the appraiser to evaluate the new
  message against the complete current state, personality and recent context.
- The appraiser's direct point changes are applied without a fixed delta or
  confidence multiplier. An empty changes map leaves the mood unchanged.
- The resulting response context is added to the ordinary chat system prompt,
  so it affects phrasing, warmth, humor, directness and engagement.
- The host emits a structured emotion event after appraisal. The bridge includes
  the saved snapshot in the initial hello frame for the HUD.
- State is persisted locally outside the repository; no emotion state is committed.

## Isolation boundaries

- No edits to **web_search/** or **voice/**.
- No launcher or primary settings changes.
- The only ELSA host changes are the minimal conversation lifecycle seam and
  bridge handshake/event publication.
- No merge into the Web Search development branch.
- No new third-party dependency or database schema change.

Voice expression is derived by emotion/voice.py from the same immutable snapshot.
It produces a concise natural-language delivery direction and a subtle speed
multiplier. The host bridge attaches that profile to the matching response turn;
voice adapters apply it without owning or modifying the emotional state. Fish
Audio receives a private inline direction tag and speed setting. The macOS
fallback can apply speed only; it cannot reproduce provider-level emotional
intonation.
