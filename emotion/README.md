# ALEXA Emotion Engine

A standalone, dependency-free affect simulation module. It models gradual emotional
state changes, relational tension and response-style guidance without importing or
modifying the ALEXA runtime.

> The engine represents a consistent conversational persona state. It does not
> create literal human feelings or consciousness.

## Scope and isolation

- All implementation, tests and documentation live under **emotion/**.
- No changes are made to **ELSA/**, **web_search/**, **voice/**, launchers, settings or UI.
- There is no UI component and no automatic connection to the ALEXA conversation loop.
- The host integration is an explicit adapter contract and must be wired in a
  separately approved integration stage.

## Model

Every dimension uses a continuous 0..100 value. Dimensions are independent, so
joy can coexist with anxiety, and affection can coexist with resentment.

| Dimension | Meaning |
| --- | --- |
| joy | Positive mood and enjoyment |
| sadness | Low mood or disappointment |
| anger | Immediate anger |
| anxiety | Worry or uncertainty |
| stress | Pressure or overload |
| affection | Warmth and fondness in the relationship |
| trust | Confidence in the relationship |
| frustration | Friction or unmet expectations |
| hurt | Emotional hurt from an interaction |
| resentment | Lingering relational grievance |
| curiosity | Interest and eagerness to explore |
| calmness | Composure and steadiness |

A message is first converted into an EmotionAssessment by a host-side semantic
appraiser. Its signed signals are in [-1, 1]. The engine then applies confidence,
salience and per-dimension sensitivity to a maximum default step of eight points.
A representative positive message (**joy=0.7**, confidence **0.9**, salience **1.0**)
changes joy from 50 to approximately 55.04, not to an arbitrary extreme.

Each dimension decays exponentially toward its own baseline. Relationship signals
such as trust, affection and resentment have longer half-lives than short-lived
arousal signals. A high **hurt** + **resentment** combination produces a **sulking**
relationship mode; this changes style to reserved and brief, with tightly bounded,
gentle teasing. It never permits insults, emotional punishment or withholding help.

## Public API

~~~python
from datetime import datetime, timezone
from emotion import Emotion, EmotionAssessment, EmotionEngine

engine = EmotionEngine()
snapshot = engine.observe(
    EmotionAssessment(
        signals={Emotion.JOY: 0.7, Emotion.AFFECTION: 0.3},
        confidence=0.9,
        salience=1.0,
        cause="A kind, encouraging message",
    ),
    now=datetime.now(timezone.utc),
)

print(snapshot.value(Emotion.JOY))
print(snapshot.response_profile.tone)

# Persist this JSON-serialisable payload in host-owned storage.
payload = engine.export_state()
restored = EmotionEngine.from_state(payload)
~~~

### Host adapter

The host supplies an implementation of EmotionAppraiser.assess(message, ...).
It returns EmotionAssessment; the adapter passes that assessment into the
engine and exposes response_context() for the next response-generation call.
No LLM provider or network client is selected by this package.

See **ARCHITECTURE.md** for the interface contract and lifecycle.

## Tests

Run from the repository root:

~~~bash
python -m unittest discover -s emotion/tests -v
~~~

The tests use only the Python standard library and do not require API keys,
network access, voice services, UI dependencies or the ALEXA runtime.
