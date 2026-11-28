"""Reads yt-dlp download output: which part failed and why, and a short log instead of a flood of retries."""
from collections import Counter
import re

# "[download] Got error: HTTP Error 503: Service Unavailable. Retrying (1/3)..." bzw. "... Giving up after 3 retries";
# bei Teilstück-Wiederholungen steht zusätzlich "Retrying fragment 56 (1/10)".
GOT_ERROR = re.compile(r"\[download\] Got error: (?P<error>.+?)\. (?:(?P<retry>Retrying)\b|Giving up after \d+)")
NOT_FOUND = re.compile(r"fragment (\d+) not found, unable to continue")
# Liest yt-dlp ein ausgebliebenes Teil, fehlt dessen Datei: die Nummer steht nur im Dateinamen.
MISSING_FILE = re.compile(r"\[Errno 2\] .*-Frag(\d+)'?$")
DESTINATION = re.compile(r"^\[download\] Destination: ")
ALREADY_THERE = re.compile(r"^\[download\] .+-Frag\d+ has already been downloaded$")
HTTP_STATUS = re.compile(r"HTTP Error (\d{3})")
# Folgefehler, nachdem ein Teilstück ausblieb: sie sagen nichts über die Ursache.
FOLLOW_UP = re.compile(r"fragment \d+ not found|\[Errno 2\]|Giving up after|^$")


def describe(error):
    """Short German name of a download error, e.g. "Server-Fehler 503"."""
    status = HTTP_STATUS.search(error)
    if not status:
        return error[:60]
    return f"server error {status[1]}" if status[1].startswith("5") else f"error {status[1]}"


def fragment_failure(lines):
    """(fragment, error) that ended an attempt; fragment is None if yt-dlp did not name it, None if no part failed."""
    gave_up = retried = fragment = None
    for line in lines:
        if match := GOT_ERROR.search(line):
            if match["retry"]:
                retried = match["error"]
            else:
                gave_up = match["error"]
        elif match := NOT_FOUND.search(line) or MISSING_FILE.search(line):
            fragment = int(match[1])
    error = gave_up or retried
    return (fragment, error) if error else None


def last_error(lines):
    errors = [line.removeprefix("ERROR:").strip() for line in lines if line.startswith("ERROR")]
    return next((error for error in reversed(errors) if error), None)


def missing_part_cause(lines):
    """HTTP status of the part the server would not deliver, if that – not something else – ended the download."""
    last = last_error(lines)
    failure = fragment_failure(lines)
    if last is not None and not FOLLOW_UP.search(last) or not failure:
        return None
    status = HTTP_STATUS.search(failure[1])
    return status[1] if status else None


class LogSummary:
    """Bundles yt-dlp's per-retry lines into one line per error kind and adds a progress line every 10 %."""

    def __init__(self):
        self.retries = Counter()
        self.given_up = Counter()
        self.present = 0
        self.kind = None
        self.shown = 0

    def line(self, line):
        """Log lines to show for one output line (often none)."""
        if line.rstrip(":") == "ERROR":
            return []
        if match := GOT_ERROR.search(line):
            self.kind = describe(match["error"])
            (self.retries if match["retry"] else self.given_up)[self.kind] += 1
            return []
        if ALREADY_THERE.match(line):
            self.present += 1
            return []
        if DESTINATION.match(line):
            self.shown = 0
        if match := NOT_FOUND.search(line) or MISSING_FILE.search(line):
            cause = f" ({self.kind})" if self.kind else ""
            return [*self.flush(), f"Part {match[1]} is missing{cause} – download stops"]
        return [*self.flush(), line]

    def progress(self, percent):
        """Every 10 % of the current file; 100 % says nothing (subtitles get there at once, "Fertig" follows)."""
        step = int(percent // 10) * 10
        if step <= self.shown or step >= 100:
            return []
        self.shown = step
        return [*self.flush(), f"Progress: {step} %"]

    def flush(self):
        lines = []
        if self.present:
            lines.append(f"{self.present} {'part' if self.present == 1 else 'parts'} already there")
        for kind in dict.fromkeys([*self.retries, *self.given_up]):
            parts = []
            if count := self.retries[kind]:
                parts.append(f"{count} {'retry' if count == 1 else 'retries'}")
            if count := self.given_up[kind]:
                parts.append(f"{count} {'part' if count == 1 else 'parts'} given up")
            lines.append(f"{kind}: {', '.join(parts)}")
        self.retries.clear()
        self.given_up.clear()
        self.present = 0
        return lines
