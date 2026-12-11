import hashlib
import ipaddress
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import SecurityThrottle


# Failures counted per username regardless of the client address. The limit is
# deliberately higher than the per-address one: it stops distributed guessing
# without letting a single stranger lock a colleague out after a few typos.
GLOBAL_FAILURE_MULTIPLIER = 4


def _valid_ip(value):
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def client_ip(request):
    """Return the client address, trusting X-Forwarded-For only behind known proxies.

    The header is fully controlled by the client, so it is ignored unless
    TRUSTED_PROXY_COUNT says how many reverse proxies stand in front of Django.
    With N trusted proxies the real client is the N-th address from the right.
    """
    remote_addr = (request.META.get("REMOTE_ADDR") or "").strip()
    proxy_count = int(getattr(settings, "TRUSTED_PROXY_COUNT", 0) or 0)
    if proxy_count > 0:
        forwarded = [part.strip() for part in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if part.strip()]
        if len(forwarded) >= proxy_count and _valid_ip(forwarded[-proxy_count]):
            return forwarded[-proxy_count]
    return remote_addr or "unknown"


def _normalized_username(username):
    return str(username or "").strip().lower()


def throttle_key(kind, request, username=""):
    raw = f"{kind}|{client_ip(request)}|{_normalized_username(username)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _global_throttle_key(kind, username):
    raw = f"{kind}|*|{_normalized_username(username)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _throttle_keys(kind, request, username):
    keys = [throttle_key(kind, request, username)]
    if _normalized_username(username):
        keys.append(_global_throttle_key(kind, username))
    return keys


def is_locked(kind, request, username=""):
    now = timezone.now()
    remaining = 0
    rows = SecurityThrottle.objects.filter(key__in=_throttle_keys(kind, request, username), locked_until__gt=now)
    for row in rows:
        remaining = max(remaining, int((row.locked_until - now).total_seconds()))
    return remaining > 0, max(0, remaining)


def _bump(key, kind, *, limit, window_minutes, lock_minutes):
    now = timezone.now()
    with transaction.atomic():
        row, _ = SecurityThrottle.objects.select_for_update().get_or_create(key=key, defaults={"kind": kind})
        if now - row.window_started_at > timedelta(minutes=window_minutes):
            row.attempts = 0
            row.window_started_at = now
            row.locked_until = None
        row.attempts += 1
        if row.attempts >= limit:
            row.locked_until = now + timedelta(minutes=lock_minutes)
        row.save()
    return row


def record_failure(kind, request, username="", *, limit=5, window_minutes=15, lock_minutes=15):
    row = _bump(
        throttle_key(kind, request, username),
        kind,
        limit=limit,
        window_minutes=window_minutes,
        lock_minutes=lock_minutes,
    )
    if _normalized_username(username):
        global_row = _bump(
            _global_throttle_key(kind, username),
            kind,
            limit=limit * GLOBAL_FAILURE_MULTIPLIER,
            window_minutes=window_minutes,
            lock_minutes=lock_minutes,
        )
        if global_row.locked_until and not row.locked_until:
            return global_row
    return row


def clear_failures(kind, request, username=""):
    # Only the caller's own counter is reset: a correct password from one
    # address must not wipe the evidence of guessing from other addresses.
    SecurityThrottle.objects.filter(key=throttle_key(kind, request, username)).delete()


def consume_rate_limit(kind, request, username="", *, limit=3, window_minutes=15):
    locked, remaining = is_locked(kind, request, username)
    if locked:
        return False, remaining
    row = record_failure(
        kind,
        request,
        username,
        limit=limit + 1,
        window_minutes=window_minutes,
        lock_minutes=window_minutes,
    )
    if row.locked_until:
        return False, int((row.locked_until - timezone.now()).total_seconds())
    return True, 0
