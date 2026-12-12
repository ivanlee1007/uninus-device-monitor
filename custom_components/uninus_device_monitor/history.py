"""Advanced history/export projections over the three durable ledgers.

Pure module: no Home Assistant imports. One deterministic timeline merges
alerting records, acknowledgement audit rows and policy audit rows. Filters
compose with AND; pagination is a float-safe keyset — the cursor compares
parsed datetimes and string tie-breaks, never a boundary-exact float delta
against a >= gate (M6_RELEASE flake root cause). Export bytes are canonical:
the same filtered records always render identical UTF-8 bytes, hashed sha256.
"""

import base64
import binascii
import csv
import hashlib
import io
import json
import re
from copy import deepcopy

from .alerting import ValidationError
from .operations import _utc

HISTORY_SCHEMA_VERSION = 1
DEFAULT_HISTORY_LIMIT = 100
MAX_HISTORY_LIMIT = 500
MAX_CURSOR_LENGTH = 2048
MAX_EXPORT_RECORDS = 1500
CURSOR_VERSION = 1
KIND_RANKS = {"alert": 0, "acknowledge": 1, "policy": 2}
SCOPES = ("rule", "device", "incident")
EXPORT_FORMATS = ("json", "csv")
_QUERY_KEYS = frozenset({"start", "end", "rule_id", "scope", "limit", "cursor"})
_FILTER_KEYS = frozenset({"start", "end", "rule_id", "scope"})
_TIEBREAK = re.compile(r"(?:[a-f0-9]{32}|sys:[0-9]{16})\Z")
_RULE_ID = re.compile(r"[a-z0-9_-]{1,64}\Z")
CSV_COLUMNS = (
    "kind",
    "record_id",
    "name",
    "rule_id",
    "entity_id",
    "severity",
    "status",
    "opened_at",
    "updated_at",
    "resolved_at",
    "value",
    "reason",
    "action_status",
    "request_id",
    "alert_id",
    "actor_kind",
    "actor_user_id",
    "action",
    "target_scope",
    "target_id",
    "parameters",
    "expected_revision",
    "revision",
    "occurred_at",
    "outcome",
)


def _require(condition):
    if not condition:
        raise ValidationError("Invalid history data")


def _time(value):
    """Parse a ledger UTC timestamp; never a float delta, never a guess."""
    try:
        return _utc(value)
    except ValidationError:
        raise ValidationError("Invalid history data") from None


def encode_cursor(when, kind, tiebreak):
    """Opaque versioned keyset token: [version, ISO UTC time, kind rank, tie-break]."""
    payload = [CURSOR_VERSION, when, kind, tiebreak]
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(token):
    _require(type(token) is str and 1 <= len(token) <= MAX_CURSOR_LENGTH)
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError, binascii.Error, OverflowError):
        raise ValidationError("Invalid history data") from None
    _require(type(payload) is list and len(payload) == 4)
    version, when, kind, tiebreak = payload
    _require(type(version) is int and version == CURSOR_VERSION)
    parsed = _time(when)
    _require(type(kind) is int and kind in KIND_RANKS.values())
    _require(type(tiebreak) is str and _TIEBREAK.fullmatch(tiebreak))
    return parsed, kind, tiebreak


def validate_query(source):
    """Strict wire validation; unknown keys and wrong types never pass.

    Explicit ``null`` for an optional filter equals absence. Returns the
    normalized filters echo plus parsed datetimes, the limit and the decoded
    cursor key. No float arithmetic is involved anywhere.
    """
    _require(type(source) is dict and set(source) <= _QUERY_KEYS)
    start, end = source.get("start"), source.get("end")
    start = None if start is None else _time(start)
    end = None if end is None else _time(end)
    if start is not None and end is not None:
        _require(start <= end)
    rule_id = source.get("rule_id")
    if rule_id is not None:
        _require(type(rule_id) is str and _RULE_ID.fullmatch(rule_id) is not None)
    scope = source.get("scope")
    if scope is not None:
        _require(scope in SCOPES)
    limit = source.get("limit")
    if limit is None:
        limit = DEFAULT_HISTORY_LIMIT
    _require(type(limit) is int and 1 <= limit <= MAX_HISTORY_LIMIT)
    cursor = source.get("cursor")
    if cursor is not None:
        cursor = decode_cursor(cursor)
    return {
        "filters": {
            "start": source.get("start"),
            "end": source.get("end"),
            "rule_id": rule_id,
            "scope": scope,
        },
        "start": start,
        "end": end,
        "limit": limit,
        "cursor": cursor,
    }


def _records(alert_document, operations_document, policy_document):
    """Whitelisted projection; alerting-only fields never leak into history."""
    try:
        alerts = alert_document["alerts"]
        acks = operations_document["audit"]
        pols = policy_document["audit"]
        _require(type(alerts) is list and type(acks) is list and type(pols) is list)
        records = []
        for alert in alerts:
            records.append(
                {
                    "kind": "alert",
                    "id": alert["id"],
                    "rule_id": alert["rule_id"],
                    "entity_id": alert["entity_id"],
                    "name": alert["name"],
                    "severity": alert["severity"],
                    "status": alert["status"],
                    "opened_at": alert["opened_at"],
                    "updated_at": alert["updated_at"],
                    "resolved_at": alert["resolved_at"],
                    "value": alert["value"],
                    "reason": alert["reason"],
                    "action_status": alert["action_status"],
                }
            )
        for row in acks:
            _require(type(row["revision"]) is int and type(row["expected_revision"]) is int)
            records.append(
                {
                    "kind": "acknowledge",
                    "request_id": row["request_id"],
                    "alert_id": row["alert_id"],
                    "actor_user_id": row["actor_user_id"],
                    "action": row["action"],
                    "expected_revision": row["expected_revision"],
                    "revision": row["revision"],
                    "occurred_at": row["occurred_at"],
                    "outcome": row["outcome"],
                }
            )
        for row in pols:
            _require(type(row["revision"]) is int and type(row["expected_revision"]) is int)
            _require(row["request_id"] is None or type(row["request_id"]) is str)
            records.append(
                {
                    "kind": "policy",
                    "request_id": row["request_id"],
                    "actor_kind": row["actor_kind"],
                    "actor_user_id": row["actor_user_id"],
                    "action": row["action"],
                    "target": {
                        "scope": row["target"]["scope"],
                        "target_id": row["target"]["target_id"],
                    },
                    "parameters": deepcopy(row["parameters"]),
                    "expected_revision": row["expected_revision"],
                    "revision": row["revision"],
                    "occurred_at": row["occurred_at"],
                    "outcome": row["outcome"],
                }
            )
    except (KeyError, TypeError, IndexError):
        raise ValidationError("Invalid history data") from None
    return records


def _time_of(record):
    return _time(record["opened_at"] if record["kind"] == "alert" else record["occurred_at"])


def _tiebreak(record):
    if record["kind"] == "alert":
        return record["id"]
    if record["kind"] == "acknowledge":
        return record["request_id"]
    return record["request_id"] or "sys:%016d" % record["revision"]


def _sort_key(record):
    """Strict total order: parsed datetime, kind rank, unique tie-break.

    Datetime comparison is integer-microsecond exact; nothing here can round
    a boundary, so page edges are reproducible across runs and processes.
    """
    return (_time_of(record), KIND_RANKS[record["kind"]], _tiebreak(record))


def _matches(record, query, rule_index):
    start, end = query["start"], query["end"]
    if start is not None or end is not None:
        moment = _time_of(record)
        if start is not None and moment < start:
            return False
        if end is not None and moment > end:
            return False
    filters = query["filters"]
    scope = filters["scope"]
    if scope is not None:
        # Scope is a policy-ledger dimension; alert/acknowledgement records
        # carry no policy scope and are excluded while a scope filter is set.
        if record["kind"] != "policy" or record["target"]["scope"] != scope:
            return False
    rule_id = filters["rule_id"]
    if rule_id is not None:
        if record["kind"] == "alert":
            if record["rule_id"] != rule_id:
                return False
        elif record["kind"] == "acknowledge":
            # A pruned alert cannot be linked to a rule; exclude, never guess.
            if rule_index.get(record["alert_id"]) != rule_id:
                return False
        else:
            target = record["target"]
            if target["scope"] == "rule":
                if target["target_id"] != rule_id:
                    return False
            elif target["scope"] == "incident":
                if rule_index.get(target["target_id"]) != rule_id:
                    return False
            else:
                return False
    return True


def matched_history(alert_document, operations_document, policy_document, query):
    """Full filtered deterministic timeline (no pagination).

    ``query`` must come from :func:`validate_query`. The three documents are
    read-only inputs owned by their engines; callers must hold every owning
    lock so the projection is atomic.
    """
    _require(
        type(query) is dict
        and set(query) == {"filters", "start", "end", "limit", "cursor"}
    )
    records = _records(alert_document, operations_document, policy_document)
    rule_index = {alert["id"]: alert["rule_id"] for alert in alert_document["alerts"]}
    return sorted(
        (record for record in records if _matches(record, query, rule_index)),
        key=_sort_key,
    )


def query_history(alert_document, operations_document, policy_document, query):
    """One float-safe keyset page of :func:`matched_history`.

    Returns ``{records, next_cursor, total_matched}``; ``total_matched``
    counts the whole filtered set and is constant across pages of one filter
    set. The cursor skips records whose strict total-order key does not sort
    after the cursor key — parsed datetimes and string tie-breaks only, never
    a boundary-exact float delta.
    """
    matched = matched_history(alert_document, operations_document, policy_document, query)
    total = len(matched)
    cursor = query["cursor"]
    if cursor is not None:
        index = 0
        while index < total and _sort_key(matched[index]) <= cursor:
            index += 1
        matched = matched[index:]
    limit = query["limit"]
    page = matched[:limit]
    next_cursor = None
    if len(matched) > limit:
        last = page[-1]
        when = last["opened_at"] if last["kind"] == "alert" else last["occurred_at"]
        next_cursor = encode_cursor(when, KIND_RANKS[last["kind"]], _tiebreak(last))
    return {"records": page, "next_cursor": next_cursor, "total_matched": total}


def export_sha256(data):
    _require(type(data) is bytes)
    return hashlib.sha256(data).hexdigest()


def _csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    if isinstance(value, dict):
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    if isinstance(value, str):
        return value
    raise ValidationError("Invalid history data")


def _csv_fields(record):
    row = dict.fromkeys(CSV_COLUMNS)
    row["kind"] = record["kind"]
    row["record_id"] = _tiebreak(record)
    if record["kind"] == "alert":
        row["name"] = record["name"]
        for column in (
            "rule_id",
            "entity_id",
            "severity",
            "status",
            "opened_at",
            "updated_at",
            "resolved_at",
            "value",
            "reason",
            "action_status",
        ):
            row[column] = record[column]
    elif record["kind"] == "acknowledge":
        for column in (
            "request_id",
            "alert_id",
            "actor_user_id",
            "action",
            "expected_revision",
            "revision",
            "occurred_at",
            "outcome",
        ):
            row[column] = record[column]
    else:
        for column in (
            "request_id",
            "actor_kind",
            "actor_user_id",
            "action",
            "expected_revision",
            "revision",
            "occurred_at",
            "outcome",
        ):
            row[column] = record[column]
        row["target_scope"] = record["target"]["scope"]
        row["target_id"] = record["target"]["target_id"]
        row["parameters"] = record["parameters"]
    return row


def render_export(records, filters, fmt):
    """Canonical, reproducible export bytes for one filtered record set.

    JSON: one compact UTF-8 line (sorted keys, no trailing newline). CSV: a
    fixed 25-column header (always present), one row per record in timeline
    order, LF line endings, minimal quoting, sparse cells empty. No wall
    clock, no randomness: identical inputs always produce identical bytes.
    """
    _require(fmt in EXPORT_FORMATS)
    _require(type(filters) is dict and set(filters) == _FILTER_KEYS)
    for key in ("start", "end"):
        if filters[key] is not None:
            _time(filters[key])
    if filters["rule_id"] is not None:
        _require(type(filters["rule_id"]) is str and _RULE_ID.fullmatch(filters["rule_id"]) is not None)
    if filters["scope"] is not None:
        _require(filters["scope"] in SCOPES)
    _require(type(records) is list and len(records) <= MAX_EXPORT_RECORDS)
    try:
        if fmt == "json":
            payload = {
                "schema_version": HISTORY_SCHEMA_VERSION,
                "export": {
                    "format": fmt,
                    "filters": dict(filters),
                    "record_count": len(records),
                    "records": records,
                },
            }
            return json.dumps(
                payload, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for record in records:
            fields = _csv_fields(record)
            writer.writerow([_csv_cell(fields[column]) for column in CSV_COLUMNS])
        return buffer.getvalue().encode("utf-8")
    except ValidationError:
        raise
    except (TypeError, ValueError):
        raise ValidationError("Invalid history data") from None