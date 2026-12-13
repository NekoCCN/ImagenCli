"""Safe-by-default diagnostics; untrusted free text is never logged verbatim."""

import logging
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any, TextIO

_PRIVATE = re.compile(
    r"prompt|secret|token|key|signature|url|uri|response|base64|authorization|credential", re.I
)
# A model's `source` is a public licence page that the user is asked to review
# before downloading; redacting it removes the only thing the field is for.
_PUBLIC_FIELDS = {"source", "source_url", "homepage", "license_url", "note"}
# Usage counts are billing evidence, not credentials, even when named *Token*.
_USAGE = {
    "input_tokens",
    "output_tokens",
    "total_tokens",
    "promptTokenCount",
    "candidatesTokenCount",
    "totalTokenCount",
    "images",
}


def _private_field(key: str, value: object) -> bool:
    if key in _USAGE or key in _PUBLIC_FIELDS:
        return False
    # The promptscript agent ID indexes skill status. Keep free text private.
    if key == "promptscript":
        return not (
            value is None
            or isinstance(value, bool)
            or isinstance(value, str)
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value)
        )
    return bool(_PRIVATE.search(key))


def redact(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: (
                {name: redact(schema) for name, schema in item.items()}
                if key == "properties" and isinstance(item, Mapping)
                else "[redacted]"
                if _private_field(str(key), item)
                else redact(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, (tuple, list)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        if re.search(r"Bearer\s|data:image/|\x1b|(?:api_key|token|secret)=", value, re.I):
            return "[redacted]"
        # A bare URL is not a credential. Signed and tokenised URLs are, so only
        # those are dropped; a licence or documentation link the user is told to
        # open must survive, or the instruction becomes unactionable.
        if re.match(r"^https?://\S+$", value) and re.search(
            r"[?&](?:sig|signature|token|key|X-Amz-Signature|se|sp)=|//[^/]*@", value, re.I
        ):
            return "[redacted]"
    return value


class RedactedFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Exception strings and logging arguments may contain arbitrary provider payloads.
        record.msg = "diagnostic event"
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


@contextmanager
def diagnostic_context(stderr: TextIO) -> Iterator[logging.Logger]:
    handler = logging.StreamHandler(stderr)
    handler.addFilter(RedactedFilter())
    logger = logging.getLogger("imagen_cli")
    previous = logger.propagate
    logger.propagate = False
    logger.addHandler(handler)
    try:
        yield logger
    finally:
        logger.removeHandler(handler)
        logger.propagate = previous
