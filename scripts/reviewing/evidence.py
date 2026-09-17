"""Public rendered evidence for the opt-in, report-only event reviewer."""

import ipaddress
import json
import os
import re
import socket
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def canonical_url(url: str) -> str:
    """Normalize a public HTTP URL without losing event-identifying queries."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Evidence URL must be a nonempty public HTTP(S) URL")
    url = url.strip()
    if any(character.isspace() or ord(character) < 32 for character in url) or "\\" in url:
        raise ValueError("Evidence URL contains invalid characters")
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
        if parts.scheme not in {"http", "https"} or not host:
            raise ValueError
        if parts.username is not None or parts.password is not None:
            raise ValueError
        host = host.rstrip(".").lower()
        if not host or "%" in host:
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            # Chromium also interprets legacy forms such as 127.1 as IPs.
            try:
                address = ipaddress.ip_address(socket.inet_aton(host))
            except OSError:
                address = None
        if address is not None:
            if not address.is_global:
                raise ValueError
            host = str(address)
        else:
            host = host.encode("idna").decode("ascii")
            if "." not in host or host.endswith((".localhost", ".local", ".internal", ".lan", ".home")):
                raise ValueError
            if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label) for label in host.split(".")):
                raise ValueError
        authority = f"[{host}]" if ":" in host else host
        if port is not None:
            if port == 0:
                raise ValueError
            authority += f":{port}"
        return urlunsplit((parts.scheme, authority, parts.path.rstrip("/"), parts.query, ""))
    except (ValueError, UnicodeError):
        # Do not echo a rejected URL: it may contain embedded credentials.
        raise ValueError("Evidence URL must be public HTTP(S), without credentials or local/private addresses") from None


def event_urls(event: dict, sources_by_id: dict) -> list[str]:
    """Return distinct source, configured fallback, and direct event URLs."""
    source = sources_by_id.get(event.get("source"), {})
    fallback = source.get("url") if isinstance(source, dict) else None
    urls = []
    for value in (event.get("sourceUrl"), fallback, event.get("url")):
        if value is None or value == "":
            continue
        url = canonical_url(value)
        if url not in urls:
            urls.append(url)
    return urls


def evidence_for(event: dict, captures: list[dict], sources_by_id: dict) -> list[dict]:
    """Match exact source identities, including a capture's requested URL."""
    wanted = set(event_urls(event, sources_by_id))
    matched = []
    for capture in captures:
        for field in ("url", "requestedUrl", "finalUrl"):
            value = capture.get(field)
            if not value:
                continue
            if canonical_url(value) in wanted:
                matched.append(capture)
                break
    return matched


def _unavailable(title: str, text: str) -> bool:
    title = title.strip().lower()
    body = " ".join(text.lower().split())
    blocked_titles = (
        "access denied", "just a moment", "attention required", "verify you are human",
        "security check", "403 forbidden", "page not found", "404 not found",
    )
    if any(marker in title for marker in blocked_titles):
        return True
    if re.fullmatch(r"(?:log ?in|sign ?in)(?:\s*[-|–:].*)?", title):
        return True
    return any(marker in body for marker in (
        "verify you are human", "checking your browser before accessing",
        "enable javascript and cookies to continue", "you have been blocked",
        "log in to continue", "login to continue", "sign in to continue",
        "you must be logged in to view", "please log in to view",
    ))


def load_evidence(paths) -> list[dict]:
    """Load raw capture arrays, not scraped/generated calendar event records."""
    captures = []
    for path in paths:
        try:
            payload = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise ValueError(f"Cannot load evidence file ({type(error).__name__})") from None
        if not isinstance(payload, list):
            raise ValueError("Evidence files must contain raw capture arrays")
        for record in payload:
            if not isinstance(record, dict):
                raise ValueError("Each evidence capture must be an object")
            error = record.get("error")
            if error is not None and (not isinstance(error, str) or not error.strip()):
                raise ValueError("Capture error must be a nonempty string")
            if not isinstance(record.get("url"), str):
                raise ValueError("Each capture must contain a URL")
            if record["url"] or not error:
                canonical_url(record["url"])
            for field in ("requestedUrl", "finalUrl"):
                if field in record and record[field]:
                    canonical_url(record[field])
            if not error:
                for field in ("title", "text", "capturedAt"):
                    if not isinstance(record.get(field), str):
                        raise ValueError("Evidence requires title, text, and capturedAt strings; event JSON is not evidence")
                try:
                    timestamp = datetime.fromisoformat(record["capturedAt"].replace("Z", "+00:00"))
                    if timestamp.tzinfo is None:
                        raise ValueError
                except ValueError:
                    raise ValueError("Capture capturedAt must be an ISO timestamp with timezone") from None
            capture = dict(record)
            if not error:
                if not capture["text"].strip():
                    capture["error"] = "empty_page: no rendered source text"
                elif _unavailable(capture["title"], capture["text"]):
                    capture["error"] = "unavailable_page: blocked, missing, or login-only source"
            captures.append(capture)
    return captures


def _browser_command(prefix: list[str], arguments: list[str], environment: dict, cwd: str):
    """Run one bounded command without exposing its output in errors."""
    try:
        result = subprocess.run(
            prefix + arguments, env=environment, cwd=cwd, capture_output=True,
            text=True, encoding="utf-8", timeout=45, check=False,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as error:
        raise RuntimeError(f"browser {arguments[0]} failed ({type(error).__name__})") from None
    if result.returncode != 0:
        raise RuntimeError(f"browser {arguments[0]} failed (exit {result.returncode})")
    try:
        response = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError):
        raise RuntimeError(f"browser {arguments[0]} returned invalid JSON") from None
    if not isinstance(response, dict) or response.get("success") is not True or "data" not in response:
        raise RuntimeError(f"browser {arguments[0]} returned an unsuccessful or malformed response")
    return response["data"]


def _string_result(data, field: str) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, dict):
        value = data.get(field, data.get("value"))
        if isinstance(value, str):
            return value
    raise RuntimeError(f"browser returned malformed {field} data")


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def capture_pages(urls: list[str]) -> list[dict]:
    """Capture public rendered pages in an owned, disposable browser session."""
    captures = []
    failures = {}
    seen = set()
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith("AGENT_BROWSER_") and key != "TYPESAFE_API_KEY"
    }
    session = f"calendar-review-{uuid.uuid4().hex}"
    with tempfile.TemporaryDirectory(prefix="calendar-review-browser-") as directory:
        config = Path(directory) / "config.json"
        config.write_text("{}", encoding="utf-8")
        prefix = ["agent-browser", "--config", str(config), "--session", session, "--json"]
        attempted = False
        try:
            for requested in urls:
                capture = {"url": "", "title": "", "capturedAt": _timestamp(), "text": ""}
                try:
                    url = canonical_url(requested)
                except ValueError as error:
                    capture["error"] = f"invalid_url: {error}"
                    captures.append(capture)
                    continue
                if url in seen:
                    continue
                seen.add(url)
                capture.update(url=url, requestedUrl=requested.strip())
                host = urlsplit(url).hostname
                if failures.get(host, 0) >= 2:
                    capture["error"] = "source_skipped: two prior capture failures on this hostname"
                    captures.append(capture)
                    continue
                try:
                    attempted = True
                    _browser_command(prefix, ["open", url], environment, directory)
                    _browser_command(prefix, ["wait", "--load", "networkidle"], environment, directory)
                    capture["snapshot"] = _string_result(
                        _browser_command(prefix, ["snapshot", "-i"], environment, directory), "snapshot",
                    )
                    text = _string_result(
                        _browser_command(prefix, ["get", "text", "body"], environment, directory), "text",
                    )
                    title = _string_result(
                        _browser_command(prefix, ["get", "title"], environment, directory), "title",
                    )
                    final_url = _string_result(
                        _browser_command(prefix, ["get", "url"], environment, directory), "url",
                    )
                    capture.update(url=canonical_url(final_url), title=title, text=text, capturedAt=_timestamp())
                    if not text.strip():
                        raise RuntimeError("empty_page: no rendered source text")
                    if _unavailable(title, text):
                        raise RuntimeError("unavailable_page: blocked, missing, or login-only source")
                except (RuntimeError, ValueError) as error:
                    capture["error"] = str(error)
                    failures[host] = failures.get(host, 0) + 1
                captures.append(capture)
        finally:
            if attempted:
                try:
                    _browser_command(prefix, ["close"], environment, directory)
                except RuntimeError as error:
                    cleanup_error = f"browser_cleanup_failed: {error}"
                    for capture in captures:
                        previous = capture.get("error")
                        capture["error"] = f"{previous}; {cleanup_error}" if previous else cleanup_error
    return captures
