# ALEXA Emotion Engine

A standalone, personality-driven affect simulation module. It models a stable
conversational persona, a changing multi-dimensional emotional state, relationship
history and response-style guidance. A narrow, dependency-injected adapter connects the standalone package to the ALEXA conversation lifecycle.

> This is a simulation of a consistent emotional persona, not literal human
> feelings, consciousness or sentience.

## Scope and isolation

- Emotion models, appraisal, runtime, persistence, tests and documentation live under **emotion/**.
- A minimal host seam in **ELSA/conversation/engine.py** calls the runtime and adds its response context.
- **ELSA/bridge.py** publishes snapshots to the existing HUD event channel.
- **web_search/**, launchers and primary settings remain untouched.
- **voice/** has narrow per-turn expression adapter changes; voice identity and provider configuration remain unchanged.
- The Emotion HUD is a separate UI component; it displays initial state and receives live snapshots.

## Two connected layers

### Stable personality

PersonalityProfile stores relatively stable traits such as sensitivity, warmth,
playfulness, patience, assertiveness, curiosity, forgiveness, trust-proneness,
emotional reactivity, independence, pride, empathy, jealousy-proneness, sociability
and resilience.

Ordinary user messages change the mood state, not the stable personality. The
personality is supplied to the semantic appraiser so the same sentence can have
different effects depending on ALEXA's character.

### Dynamic emotional state

Every dimension uses a continuous 0..100 scale. The initial vocabulary includes
joy, excitement, contentment, sadness, loneliness, disappointment, anger,
irritation, anxiety, stress, fear, affection, trust, distrust, frustration, hurt,
resentment, jealousy, pride, shame, guilt, curiosity, calmness, hope, motivation,
boredom, confusion, relief, gratitude, anticipation, insecurity, admiration and
surprise.

The enum is intentionally extensible. New dimensions can be added in models.py,
with a baseline and decay half-life in engine.py.

## No fixed per-message delta

A host-provided semantic appraiser receives:

- the full current emotional state;
- ALEXA's stable personality traits;
- relevant unresolved and resolved emotional memories;
- recent conversation context.

It returns an EmotionAssessment whose **changes** map contains only dimensions
that should actually change. Each signed value is the model's selected direct
point change. Omitted dimensions mean no change; an empty map is a valid result.
The engine does not multiply the model's choices by a fixed sensitivity, salience
or per-turn step. It only enforces the 0..100 state boundary and applies natural
time decay between interactions.

This allows a neutral message to change nothing, a meaningful event to create a
larger response, or the same sentence to have opposite effects in different
relationship states.

## Interconnected emotions

Emotions are appraised jointly, not as isolated keyword scores. The appraiser
must consider co-occurring and counteracting effects. For example, an insincere
attempt to reconcile while ALEXA is hurt may raise hurt and anger while lowering
trust; a sincere apology may reduce hurt while gradually restoring trust and
affection. These are contextual decisions, not a hard-coded correlation matrix.

## Emotional memory

The model may propose a concise memory for a genuinely meaningful event. The
engine stores it only when its importance passes a configurable threshold.
Memory entries include an identifier, summary, tags, event type, time, importance
and the emotional context at the time. The appraiser may mark a previous memory
as resolved when a meaningful repair has occurred.

The engine keeps a bounded number of memories. The host owns the persistence
location and privacy policy.

## Emotion persistence and behavioral consistency

Important unresolved relationship events can now carry a durable behavioral stance:
`reserved`, `guarded` or `firm`. This is separate from the 0..100 mood vector.
Transient emotions continue to decay naturally, but an unresolved behavioral
commitment remains active across later turns and process restarts. The response
profile, text prompt and voice direction all continue to reflect that stance.

A commitment is released only by a repair proposal that:
- targets the exact unresolved memory;
- names an allowed repair type compatible with that memory's release condition;
- includes an exact phrase from the current user message as evidence; and
- meets the minimum confidence threshold.

A generic apology, topic change, neutral message or passage of time cannot clear
the commitment. Trust concerns may require concrete completed follow-through,
not a promise. This is a simulated style-continuity mechanism, never a reason to
punish the user, manipulate them or withhold assistance. State format version 3
retains compatibility with version 1 and 2 state files.

## Natural time dynamics

Each emotion has its own exponential half-life. Short-lived states such as
surprise, curiosity, irritation and stress generally fade faster. Relationship
signals such as affection, trust, hurt, resentment and admiration fade much more
slowly. Half-lives and baselines are configurable; these affect time dynamics,
not the model's chosen per-message change.

## Groq request budget and response latency

The latest committed emotional state is included in every ordinary answer
through a compact local response context. Emotion is not switched off for
neutral questions, utility requests or everyday conversation.

Each user turn is also eligible for semantic appraisal, including ordinary
messages. The appraisal runs only after the current user-facing answer has
completed, so the extra Groq request is never a prerequisite for routing,
first-token delivery or the current reply. Its result updates the emotional
snapshot and HUD asynchronously for subsequent turns.

Emotion appraisal is a low-priority Groq request:

- At most **3 appraisals in a rolling 60-second window**.
- At least **8 seconds** between appraisal requests.
- Up to 4 deferred messages are coalesced into the next eligible appraisal.
- Emotion requests use a compact prompt, a **384-token output cap** and low
  reasoning effort where supported.
- Emotion requests use Groq's background admission budget and do not retry
  while foreground work is active.
- If a foreground request arrives during an emotion appraisal, the background
  request is cancelled and its messages are returned to the pending queue.
- A real Groq 429 response triggers exponential backoff: 30, 60, 120, 240 and
  then at most 300 seconds. Deferred events remain queued.
- Appraisal context uses compact JSON for the 33 emotion dimensions and 15
  personality traits, up to 4 short memories and the 2 latest conversation turns.
- The ordinary response prompt receives only the derived style profile, active
  behavioral commitment, up to 2 short unresolved memories and safety guidance—not
  the full emotion vector.

The request budget and interval can be tuned through the EmotionRuntime
constructor. The original user message remains intact in the main conversation;
only the separate emotional analysis payload is bounded.

## Public API

~~~python
from datetime import datetime, timezone
from emotion import Emotion, EmotionAssessment, EmotionEngine

engine = EmotionEngine()
snapshot = engine.observe(
    EmotionAssessment(
        changes={
            Emotion.JOY: 10.0,
            Emotion.EXCITEMENT: 7.0,
            Emotion.AFFECTION: 2.5,
        },
        cause="A meaningful and exciting shared success",
    ),
    now=datetime.now(timezone.utc),
)

print(snapshot.value(Emotion.JOY))
print(snapshot.response_profile.tone)
print(snapshot.personality.value("warmth"))

# Save state in host-owned storage.
payload = engine.export_state()
restored = EmotionEngine.from_state(payload)
~~~

## Host adapter and runtime

EmotionAppraiser.assess receives the message, current snapshot, stable personality,
emotional memories and conversation context. It returns EmotionAssessment.
EmotionAdapter remains available for independent synchronous integrations.

EmotionRuntime is the asynchronous host facade. It injects the existing chat
client into LLMEmotionAppraiser, loads and saves the emotional state locally, and
returns a fresh snapshot after each appraisal. The host adds response_context()
to the ordinary chat prompt before generating the reply.

The runtime does not create another provider, database, network client, voice
service or ALEXA singleton. State is stored outside the repository in the user's
Application Support/data directory (override with ALEXA_EMOTION_STATE_PATH).

## Tests

Run from the repository root:

~~~bash
python -m unittest discover -s emotion/tests -v
~~~

Tests use only the Python standard library. They do not require API keys, network
access, voice services, UI dependencies or the ALEXA runtime.


## Voice expression

`emotion/voice.py` maps the full emotional snapshot and derived response profile
to a provider-neutral `VoiceExpressionProfile`. It keeps the same voice identity
while describing delivery (for example reserved, reassuring, upbeat or firm)
and deriving a restrained speaking-speed multiplier.

The host bridge attaches this profile to the matching response turn. Voice
adapters consume it; they do not own, mutate or persist emotional state. Fish
Audio receives a private direction tag and speed setting. The macOS fallback
supports speed only, so it remains a simpler fallback rather than pretending to
reproduce full emotional prosody.
