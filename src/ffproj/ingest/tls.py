"""One set of trusted certificates for every outgoing request.

httpx loads its certificate bundle each time it opens a client, which can take most of a
second: longer than the requests themselves.
"""

import ssl
from functools import lru_cache


@lru_cache(maxsize=1)
def certificates() -> ssl.SSLContext:
    """Pass as `verify=` to httpx. The same checks as httpx's default, loaded once."""
    import httpx
    return httpx.create_ssl_context()
