# ALEXA Emotion Engine

A standalone, personality-driven affect simulation module. It models a stable
conversational persona, a changing multi-dimensional emotional state, relationship
history and response-style guidance without importing or modifying the ALEXA runtime.

> This is a simulation of a consistent emotional persona, not literal human
> feelings, consciousness or sentience.

## Scope and isolation

- All implementation, tests and documentation live under **emotion/**.
- No changes are made to **ELSA/**, **web_search/**, **voice/**, launchers, settings or UI.
- There is no UI component and no automatic connection to the ALEXA conversation loop.
- The host integration is an explicit adapter contract for a later approved stage.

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

## Natural time dynamics

Each emotion has its own exponential half-life. Short-lived states such as
surprise, curiosity, irritation and stress generally fade faster. Relationship
signals such as affection, trust, hurt, resentment and admiration fade much more
slowly. Half-lives and baselines are configurable; these affect time dynamics,
not the model's chosen per-message change.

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

## Host adapter contract

EmotionAppraiser.assess receives the message, current snapshot, stable personality,
emotional memories and conversation context. It returns EmotionAssessment.
EmotionAdapter passes the appraiser's chosen changes into the engine and exposes
response_context() for the next response-generation call.

No model provider, database, network client, UI, voice service or ALEXA singleton
is created by this package.

## Tests

Run from the repository root:

~~~bash
python -m unittest discover -s emotion/tests -v
~~~

Tests use only the Python standard library. They do not require API keys, network
access, voice services, UI dependencies or the ALEXA runtime.
