"""Keep state-changing browser journeys on explicitly local test servers."""

from urllib.parse import urlsplit


def validate_browser_target(url, *, ci=False):
    if not url:
        return
    if ci:
        raise RuntimeError('CI browser tests must start their own isolated local server.')
    parsed = urlsplit(url)
    if (
        parsed.scheme not in {'http', 'https'}
        or parsed.hostname not in {'127.0.0.1', 'localhost', '::1'}
        or parsed.username is not None or parsed.password is not None
    ):
        raise RuntimeError('Browser tests accept loopback URLs only. Production checks must be read-only.')
