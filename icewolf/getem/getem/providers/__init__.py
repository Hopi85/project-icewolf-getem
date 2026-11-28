"""Name search and show/season/episode lists. Providers know nothing about yt-dlp:
they only hand out stable page links, which the downloader resolves later."""
from urllib.error import HTTPError, URLError

from .common import (group_episodes, normalized, page_image, page_meta, plain_text, proxied_request, sort_shows,
                     web_url)
from .mediathek import Mediathek
from .pluto import Pluto
from .tubi import Tubi

PROVIDERS = {"Tubi": "tubi", "Pluto TV": "pluto", "ORF ON (MediathekView)": "ORF", "ARD (MediathekView)": "ARD",
             "ZDF (MediathekView)": "ZDF", "ARTE (MediathekView)": "ARTE", "3sat (MediathekView)": "3sat"}

__all__ = ["PROVIDERS", "US_PROVIDERS", "Mediathek", "Pluto", "Tubi", "client_for", "friendly_error",
           "group_episodes", "normalized", "page_image", "page_meta", "plain_text", "proxied_request", "sort_shows",
           "web_url"]

# Nur diese Anbieter laufen beim US-Zugang über die USA; die Mediatheken sperren US-Zugriffe oft.
US_PROVIDERS = ("tubi", "pluto")


def client_for(provider, request=None):
    """The provider's client; ``request`` (e.g. through the US route) only reaches Tubi and Pluto."""
    if provider not in PROVIDERS.values():
        raise ValueError("Unknown provider.")
    extra = {"request": request} if request and provider in US_PROVIDERS else {}
    if provider == "pluto":
        return Pluto(**extra)
    return Tubi(**extra) if provider == "tubi" else Mediathek(provider)


def friendly_error(exc, tunnel=False):
    """No request headers, session tokens, or signed URLs in user-facing errors.
    With ``tunnel`` an HTTP refusal most likely means the provider blocks the US route's address."""
    if tunnel and isinstance(exc, HTTPError) and exc.code in (403, 429, 451, 503):
        return "The provider blocks this route. Try again later or switch the route in Settings."
    if tunnel and isinstance(exc, (URLError, TimeoutError)):
        return "Provider not reachable through the US access. Try again later."
    if isinstance(exc, HTTPError):
        return f"Provider answers with HTTP {exc.code}. Check region, availability or interface."
    if isinstance(exc, (URLError, TimeoutError)):
        return "Provider not reachable. Check your internet connection and try again."
    return str(exc)
