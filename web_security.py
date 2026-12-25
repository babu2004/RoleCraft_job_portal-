"""Small request-safe redirect helpers shared by protected routes."""

from urllib.parse import urlsplit

from flask import request, url_for


def safe_referrer_or(endpoint, **values):
    """Keep validation redirects on this origin; never trust an arbitrary Referer."""
    fallback = url_for(endpoint, **values)
    referrer = request.referrer
    if not referrer:
        return fallback
    try:
        parsed = urlsplit(referrer)
        if parsed.scheme or parsed.netloc:
            if parsed.scheme.lower() not in {"http", "https"} or parsed.netloc.lower() != request.host.lower():
                return fallback
            return referrer
        if parsed.path.startswith("/") and not parsed.path.startswith("//") and "\\" not in parsed.path:
            return referrer
    except ValueError:
        pass
    return fallback
