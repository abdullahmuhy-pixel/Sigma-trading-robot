"""Sigma / PipsTribe."""
import logging as _logging
import re as _re

# Secrets must never reach the logs: data providers put API keys in their URLs, and a failed request
# logs the URL. Every log message is cleaned before it is written, whichever library wrote it.
_SECRET = _re.compile(r"(?i)\b(apikey|api_key|api-key|key|token|access_token|secret|password|signature|sig)=([^&\s'\")\]]+)")


def redact(text: str) -> str:
    return _SECRET.sub(lambda m: f"{m.group(1)}=***", text)


_make = _logging.getLogRecordFactory()


def _record(*args, **kwargs):
    rec = _make(*args, **kwargs)
    plain = rec.getMessage

    def get_message() -> str:
        try:
            return redact(plain())
        except Exception:
            return plain()
    rec.getMessage = get_message
    return rec


_logging.setLogRecordFactory(_record)
