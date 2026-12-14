"""One request per worker. JSON lines over stdin/stdout, no listening port."""
import json
import sys
from .security import WebError
from .service import collect


def emit(**payload):
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def main():
    try:
        raw = sys.stdin.readline(12000)
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) - {"query", "url", "site", "mode", "queries"}:
            raise WebError("invalid_request")
        result = collect(**data, progress=lambda **event: emit(type="progress", **event))
        emit(type="result", **result)
    except WebError as error:
        emit(type="error", code=str(error))
    except Exception:
        # Do not log request URLs, credentials or provider response bodies.
        emit(type="error", code="network_or_provider_error")


if __name__ == "__main__":
    main()
