"""Turns whatever a malformed file makes a reader trip over into that reader's own error.
Shared by every byte-level reader (Android and iOS formats).

Readers walk untrusted bytes with offsets taken from the same bytes, so truncated or crafted
input can fail anywhere (struct.error, IndexError, bad encodings...). Callers should only
ever have to catch one error type per format.
"""

from __future__ import annotations

import functools
import struct
from collections.abc import Callable
from typing import Any

# What reading crafted bytes can raise. MemoryError and KeyboardInterrupt are not caught.
MALFORMED = (
    struct.error,
    IndexError,
    KeyError,
    ValueError,
    OverflowError,
    UnicodeError,
    RecursionError,
    TypeError,
)


def guarded[F: Callable[..., Any]](error: type[Exception]) -> Callable[[F], F]:
    def wrap(fn: F) -> F:
        @functools.wraps(fn)
        def inner(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except error:
                raise
            except MALFORMED as e:
                raise error(f"malformed data ({type(e).__name__}: {e})") from e

        return inner  # type: ignore[return-value]

    return wrap
