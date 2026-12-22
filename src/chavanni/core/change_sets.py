"""Extensible change-set validation, savepoint preview, atomic apply, and atomic undo (issue #212).

Issue #212 registers the `"corporate_action"` operation handler. Future issues (#217, #5, #214,
#215, #213) can register additional operation kinds in `OPERATION_HANDLERS`.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

from chavanni.core.account_labels import account_label as format_account_label
from chavanni.core.clock import today_ist
from chavanni.core.ledger import corporate_actions as corp_actions
from chavanni.core.ledger.engine import load_ledger, replay_lots
from chavanni.core.ledger.isin_history import (
    canonical_instrument_id,
    clean_isin,
    resolve_isin_row,
    stored_instrument_row_by_isin,
    valid_isin_format,
)
from chavanni.core.ledger.models import ZERO
from chavanni.core.log_redaction import redact_text_keep_example
from chavanni.core.secrets import mask_pan

MAX_OPS_PER_OPTION = 20
MAX_CHOICES = 10
MAX_EVIDENCE_ITEMS = 10
MAX_EVIDENCE_SOURCE_CHARS = 300
MAX_EVIDENCE_QUOTE_CHARS = 1000
MAX_EVIDENCE_URL_CHARS = 500
MAX_LABEL_CHARS = 200

_STRICT_DECIMAL_KEYS = frozenset({"ratio_num", "ratio_den", "retained_cost_pct", "new_cost_pct"})
_ALLOWED_CA_OP_KEYS = frozenset(
    {
        "op",
        "action_kind",
        "instrument_id",
        "isin",
        "ex_date",
        "record_date",
        "allotment_date",
        "ratio_num",
        "ratio_den",
        "retained_cost_pct",
        "new_cost_pct",
        "new_instrument_id",
        "new_isin",
        "new_name",
    }
)


class ChangeSetValidationError(ValueError):
    """Syntactic or domain validation failure on a change-set proposal (redacted)."""

    def __init__(self, message: str) -> None:
        super().__init__(redact_text_keep_example(message))


class ChangeSetUndoBlockedError(ValueError):
    """Raised when an applied change set cannot be safely undone (HTTP 409)."""

    def __init__(self, message: str) -> None:
        super().__init__(redact_text_keep_example(message))


@dataclass(frozen=True, slots=True)
class OperationHandler:
    """Handler contract for one change-set operation kind (`#217`-ready)."""

    kind: str
    validate: Callable[[Mapping[str, Any], str], dict[str, Any]]
    canonicalize: Callable[[Mapping[str, Any]], dict[str, Any]]
    describe: Callable[[Mapping[str, Any]], str]


def _require_decimal_string(raw: Any, path: str, *, default: str | None = None) -> str | None:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (bool, int, float)) or not isinstance(raw, str):
        raise ChangeSetValidationError(
            f"{path} must be a decimal string (e.g. '2' or '50.00'), not a JSON {type(raw).__name__}."
        )
    text = raw.strip()
    if not text:
        return default
    return text


def _validate_evidence_item(raw: Any, path: str) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        raise ChangeSetValidationError(f"{path} must be a JSON object.")
    unknown = sorted(set(raw.keys()) - {"source", "url", "quote"})
    if unknown:
        raise ChangeSetValidationError(f"{path}: unknown field(s): {', '.join(unknown)}.")
    source = raw.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ChangeSetValidationError(f"{path}.source must be a non-empty string.")
    source_clean = source.strip()
    if len(source_clean) > MAX_EVIDENCE_SOURCE_CHARS:
        raise ChangeSetValidationError(
            f"{path}.source exceeds {MAX_EVIDENCE_SOURCE_CHARS} characters."
        )
    out: dict[str, str] = {"source": source_clean}
    url = raw.get("url")
    if url is not None and url != "":
        if not isinstance(url, str):
            raise ChangeSetValidationError(f"{path}.url must be a string.")
        url_clean = url.strip()
        if len(url_clean) > MAX_EVIDENCE_URL_CHARS:
            raise ChangeSetValidationError(
                f"{path}.url exceeds {MAX_EVIDENCE_URL_CHARS} characters."
            )
        parsed = urlparse(url_clean)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ChangeSetValidationError(f"{path}.url must be an http(s) URL.")
        out["url"] = url_clean
    quote = raw.get("quote")
    if quote is not None and quote != "":
        if not isinstance(quote, str):
            raise ChangeSetValidationError(f"{path}.quote must be a string.")
        quote_clean = quote.strip()
        if len(quote_clean) > MAX_EVIDENCE_QUOTE_CHARS:
            raise ChangeSetValidationError(
                f"{path}.quote exceeds {MAX_EVIDENCE_QUOTE_CHARS} characters."
            )
        out["quote"] = quote_clean
    return out


def validate_evidence(evidence: Any, path: str = "evidence") -> list[dict[str, str]]:
    """Validate optional evidence (single object or list of objects)."""
    if evidence is None:
        return []
    if isinstance(evidence, Mapping):
        return [_validate_evidence_item(evidence, path)]
    if isinstance(evidence, list):
        if len(evidence) > MAX_EVIDENCE_ITEMS:
            raise ChangeSetValidationError(
                f"{path} can have at most {MAX_EVIDENCE_ITEMS} items."
            )
        return [_validate_evidence_item(item, f"{path}[{i}]") for i, item in enumerate(evidence)]
    raise ChangeSetValidationError(f"{path} must be an object or array of objects.")


def _validate_corporate_action_op(raw: Mapping[str, Any], path: str) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ChangeSetValidationError(f"{path} must be a JSON object.")
    unknown = sorted(set(raw.keys()) - _ALLOWED_CA_OP_KEYS)
    if unknown:
        raise ChangeSetValidationError(f"{path}: unknown field(s): {', '.join(unknown)}.")

    action_kind = str(raw.get("action_kind") or "").strip().upper()
    if action_kind not in corp_actions.SUPPORTED_KINDS:
        raise ChangeSetValidationError(
            f"{path}.action_kind must be one of: {', '.join(corp_actions.SUPPORTED_KINDS)}."
        )

    raw_isin = raw.get("isin")
    raw_inst_id = raw.get("instrument_id")
    isin: str | None = None
    inst_id: int | None = None
    if raw_isin is not None and raw_isin != "":
        if not isinstance(raw_isin, str):
            raise ChangeSetValidationError(f"{path}.isin must be a string.")
        cleaned = clean_isin(raw_isin)
        if not valid_isin_format(cleaned):
            raise ChangeSetValidationError(
                f"{path}.isin '{raw_isin}' is not a valid 12-character ISIN."
            )
        isin = cleaned
    if raw_inst_id is not None:
        if isinstance(raw_inst_id, bool) or not isinstance(raw_inst_id, int) or raw_inst_id <= 0:
            raise ChangeSetValidationError(f"{path}.instrument_id must be a positive integer.")
        inst_id = raw_inst_id
    if isin is None and inst_id is None:
        raise ChangeSetValidationError(f"{path}: provide either 'isin' or 'instrument_id'.")

    ratio_num = _require_decimal_string(raw.get("ratio_num"), f"{path}.ratio_num", default="1")
    ratio_den = _require_decimal_string(raw.get("ratio_den"), f"{path}.ratio_den", default="1")
    retained_cost_pct = _require_decimal_string(
        raw.get("retained_cost_pct"), f"{path}.retained_cost_pct", default=None
    )
    new_cost_pct = _require_decimal_string(
        raw.get("new_cost_pct"), f"{path}.new_cost_pct", default=None
    )

    new_isin_raw = raw.get("new_isin")
    new_isin: str | None = None
    if new_isin_raw is not None and new_isin_raw != "":
        if not isinstance(new_isin_raw, str):
            raise ChangeSetValidationError(f"{path}.new_isin must be a string.")
        cleaned_new = clean_isin(new_isin_raw)
        if not valid_isin_format(cleaned_new):
            raise ChangeSetValidationError(
                f"{path}.new_isin '{new_isin_raw}' is not a valid 12-character ISIN."
            )
        new_isin = cleaned_new

    new_inst_id_raw = raw.get("new_instrument_id")
    new_inst_id: int | None = None
    if new_inst_id_raw is not None:
        if (
            isinstance(new_inst_id_raw, bool)
            or not isinstance(new_inst_id_raw, int)
            or new_inst_id_raw <= 0
        ):
            raise ChangeSetValidationError(f"{path}.new_instrument_id must be a positive integer.")
        new_inst_id = new_inst_id_raw

    new_name_raw = raw.get("new_name")
    new_name: str | None = None
    if new_name_raw is not None and new_name_raw != "":
        if not isinstance(new_name_raw, str):
            raise ChangeSetValidationError(f"{path}.new_name must be a string.")
        new_name = new_name_raw.strip()
        if len(new_name) > MAX_LABEL_CHARS:
            raise ChangeSetValidationError(
                f"{path}.new_name exceeds {MAX_LABEL_CHARS} characters."
            )

    # Purely syntactic validation via parse_draft (no DB access, no holding-existence oracle).
    try:
        draft = corp_actions.parse_draft(
            instrument_id=inst_id or 1,
            action_kind=action_kind,
            ex_date=raw.get("ex_date"),
            record_date=raw.get("record_date"),
            allotment_date=raw.get("allotment_date"),
            ratio_num=ratio_num,
            ratio_den=ratio_den,
            retained_cost_pct=retained_cost_pct,
            new_cost_pct=new_cost_pct,
            new_instrument_id=new_inst_id,
            new_isin=new_isin,
            new_name=new_name,
        )
    except corp_actions.CorporateActionError as exc:
        raise ChangeSetValidationError(f"{path}: {exc}") from exc

    normalized: dict[str, Any] = {
        "op": "corporate_action",
        "action_kind": draft.action_kind,
        "ex_date": draft.ex_date.isoformat(),
        "ratio_num": corp_actions.plain(draft.ratio_num),
        "ratio_den": corp_actions.plain(draft.ratio_den),
    }
    if isin is not None:
        normalized["isin"] = isin
    if inst_id is not None:
        normalized["instrument_id"] = inst_id
    if draft.record_date is not None:
        normalized["record_date"] = draft.record_date.isoformat()
    if draft.allotment_date is not None:
        normalized["allotment_date"] = draft.allotment_date.isoformat()
    if draft.retained_cost_pct is not None:
        normalized["retained_cost_pct"] = corp_actions.plain(draft.retained_cost_pct)
    if draft.new_instrument_id is not None:
        normalized["new_instrument_id"] = draft.new_instrument_id
    if draft.new_isin is not None:
        normalized["new_isin"] = draft.new_isin
    if draft.new_name is not None:
        normalized["new_name"] = draft.new_name
    return normalized


def _canonicalize_corporate_action_op(op: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "op": "corporate_action",
        "action_kind": str(op.get("action_kind") or "").upper(),
        "isin": op.get("isin"),
        "instrument_id": op.get("instrument_id"),
        "ex_date": op.get("ex_date"),
        "record_date": op.get("record_date"),
        "allotment_date": op.get("allotment_date"),
        "ratio_num": str(op.get("ratio_num", "1")),
        "ratio_den": str(op.get("ratio_den", "1")),
        "retained_cost_pct": op.get("retained_cost_pct"),
        "new_instrument_id": op.get("new_instrument_id"),
        "new_isin": op.get("new_isin"),
        "new_name": op.get("new_name"),
    }


def _describe_corporate_action_op(op: Mapping[str, Any]) -> str:
    kind = str(op.get("action_kind") or "").upper()
    target = op.get("isin") or f"instrument #{op.get('instrument_id')}"
    ex = op.get("ex_date", "")
    rnum = op.get("ratio_num", "1")
    rden = op.get("ratio_den", "1")
    if kind == "SPLIT":
        return f"Split {target} ({rnum}:{rden}) on {ex}"
    if kind == "BONUS":
        return f"Bonus {target} ({rnum} for {rden}) on {ex}"
    if kind == "ISIN_CHANGE":
        return f"ISIN change {target} → {op.get('new_isin') or op.get('new_name') or 'new ISIN'} on {ex}"
    if kind == "DEMERGER":
        new_co = op.get("new_name") or op.get("new_isin") or "resulting company"
        pct = op.get("retained_cost_pct")
        pct_text = f", {pct}% cost retained" if pct is not None else ""
        return f"Demerger {target} → {new_co} ({rnum}:{rden}{pct_text}) on {ex}"
    if kind == "MERGER":
        new_co = op.get("new_name") or op.get("new_isin") or "merged company"
        return f"Merger {target} → {new_co} ({rnum}:{rden}) on {ex}"
    return f"{kind} {target} on {ex}"


OPERATION_HANDLERS: dict[str, OperationHandler] = {
    "corporate_action": OperationHandler(
        kind="corporate_action",
        validate=_validate_corporate_action_op,
        canonicalize=_canonicalize_corporate_action_op,
        describe=_describe_corporate_action_op,
    ),
}


def validate_operations(
    operations: Any,
    *,
    path: str = "operations",
    default_op: str = "corporate_action",
) -> list[dict[str, Any]]:
    """Syntactically validate a list of change-set operations without DB lookups."""
    if not isinstance(operations, list) or not operations:
        raise ChangeSetValidationError(f"{path} must be a non-empty array of operations.")
    if len(operations) > MAX_OPS_PER_OPTION:
        raise ChangeSetValidationError(
            f"{path} can have at most {MAX_OPS_PER_OPTION} operations."
        )
    out: list[dict[str, Any]] = []
    for idx, raw in enumerate(operations):
        if not isinstance(raw, Mapping):
            raise ChangeSetValidationError(f"{path}[{idx}] must be a JSON object.")
        op_kind = str(raw.get("op") or default_op).strip().lower()
        handler = OPERATION_HANDLERS.get(op_kind)
        if handler is None:
            raise ChangeSetValidationError(
                f"{path}[{idx}].op '{op_kind}' is not supported. "
                f"Supported: {', '.join(sorted(OPERATION_HANDLERS))}."
            )
        out.append(handler.validate(raw, f"{path}[{idx}]"))
    return out


def validate_change_set_payload(
    *,
    operations: Any,
    evidence: Any = None,
    choices: Any = None,
    default_op: str = "corporate_action",
) -> dict[str, Any]:
    """Validate and normalize a change-set submission payload (no DB access)."""
    norm_ops = validate_operations(operations, path="operations", default_op=default_op)
    norm_evidence = validate_evidence(evidence, path="evidence")
    options: list[dict[str, Any]] = []

    if choices is not None:
        if not isinstance(choices, list) or not choices:
            raise ChangeSetValidationError("choices must be a non-empty array when provided.")
        if len(choices) > MAX_CHOICES:
            raise ChangeSetValidationError(f"choices can have at most {MAX_CHOICES} options.")
        seen_ids: set[str] = set()
        for idx, raw_choice in enumerate(choices):
            cpath = f"choices[{idx}]"
            if not isinstance(raw_choice, Mapping):
                raise ChangeSetValidationError(f"{cpath} must be a JSON object.")
            unknown = sorted(set(raw_choice.keys()) - {"id", "label", "operations", "evidence"})
            if unknown:
                raise ChangeSetValidationError(f"{cpath}: unknown field(s): {', '.join(unknown)}.")
            label = raw_choice.get("label")
            if not isinstance(label, str) or not label.strip():
                raise ChangeSetValidationError(f"{cpath}.label must be a non-empty string.")
            label_clean = label.strip()
            if len(label_clean) > MAX_LABEL_CHARS:
                raise ChangeSetValidationError(
                    f"{cpath}.label exceeds {MAX_LABEL_CHARS} characters."
                )
            cid_raw = raw_choice.get("id")
            if cid_raw is not None and (not isinstance(cid_raw, str) or not cid_raw.strip()):
                raise ChangeSetValidationError(f"{cpath}.id must be a non-empty string.")
            cid = cid_raw.strip() if isinstance(cid_raw, str) else f"option-{idx + 1}"
            if cid in seen_ids:
                raise ChangeSetValidationError(f"{cpath}.id '{cid}' is duplicated.")
            seen_ids.add(cid)
            choice_ops = validate_operations(
                raw_choice.get("operations"), path=f"{cpath}.operations", default_op=default_op
            )
            choice_ev = validate_evidence(raw_choice.get("evidence"), path=f"{cpath}.evidence")
            options.append(
                {
                    "id": cid,
                    "label": label_clean,
                    "operations": choice_ops,
                    "evidence": choice_ev or norm_evidence,
                    "ops_fingerprint": canonical_ops_fingerprint(choice_ops),
                }
            )
    else:
        primary_label = " + ".join(describe_operation(op) for op in norm_ops)
        options.append(
            {
                "id": "option-1",
                "label": primary_label[:MAX_LABEL_CHARS],
                "operations": norm_ops,
                "evidence": norm_evidence,
                "ops_fingerprint": canonical_ops_fingerprint(norm_ops),
            }
        )

    return {
        "operations": norm_ops,
        "evidence": norm_evidence,
        "options": options,
    }


def describe_operation(op: Mapping[str, Any]) -> str:
    handler = OPERATION_HANDLERS.get(str(op.get("op") or "corporate_action"))
    if handler is None:
        return str(op.get("op") or "operation")
    return handler.describe(op)


def _canonical_target_token(conn: sqlite3.Connection | None, op: Mapping[str, Any]) -> str | None:
    """Canonical target instrument token for MERGER/DEMERGER/ISIN_CHANGE."""
    new_id = op.get("new_instrument_id")
    new_isin = op.get("new_isin")
    if conn is not None:
        if isinstance(new_id, int):
            row = conn.execute("SELECT id, isin FROM instruments WHERE id = ?", (new_id,)).fetchone()
            if row is not None:
                canon = canonical_instrument_id(conn, int(row["id"]))
                crow = conn.execute("SELECT isin FROM instruments WHERE id = ?", (canon,)).fetchone()
                if crow is not None and crow["isin"]:
                    return f"ISIN:{str(crow['isin']).upper()}"
                return f"ID:{canon}"
        if isinstance(new_isin, str) and new_isin:
            cleaned = clean_isin(new_isin)
            row = resolve_isin_row(conn, cleaned)
            if row is not None:
                canon = canonical_instrument_id(conn, int(row["id"]))
                crow = conn.execute("SELECT isin FROM instruments WHERE id = ?", (canon,)).fetchone()
                if crow is not None and crow["isin"]:
                    return f"ISIN:{str(crow['isin']).upper()}"
                return f"ID:{canon}"
            return f"ISIN:{cleaned}"
    if isinstance(new_isin, str) and new_isin:
        return f"ISIN:{clean_isin(new_isin)}"
    if isinstance(new_id, int):
        return f"ID:{new_id}"
    return None


def canonical_ops_fingerprint(
    ops: Sequence[Mapping[str, Any]],
    *,
    conn: sqlite3.Connection | None = None,
) -> str:
    """Deterministic SHA-256 fingerprint of a normalized operation sequence.

    When `conn` is supplied, `instrument_id` and `isin` (and `new_instrument_id`/`new_isin`) are
    canonicalized to the same token so proposals naming the same instrument either way match.
    """
    canonical: list[dict[str, Any]] = []
    for op in ops:
        entry = OPERATION_HANDLERS[str(op.get("op") or "corporate_action")].canonicalize(op)
        if conn is not None and entry.get("op") == "corporate_action":
            entry["instrument"] = _canonical_instrument_token(conn, entry)
            entry.pop("isin", None)
            entry.pop("instrument_id", None)
            target_tok = _canonical_target_token(conn, entry)
            if target_tok is not None:
                entry["target_instrument"] = target_tok
                entry.pop("new_isin", None)
                entry.pop("new_instrument_id", None)
        canonical.append(entry)
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _canonical_instrument_token(conn: sqlite3.Connection, op: Mapping[str, Any]) -> str:
    """Canonical instrument identifier for dedup keys (collapses linked ISINs when known)."""
    inst_id = op.get("instrument_id")
    isin = op.get("isin")
    if isinstance(inst_id, int):
        row = conn.execute("SELECT id, isin FROM instruments WHERE id = ?", (inst_id,)).fetchone()
        if row is not None:
            canon = canonical_instrument_id(conn, int(row["id"]))
            canon_row = conn.execute("SELECT isin FROM instruments WHERE id = ?", (canon,)).fetchone()
            if canon_row is not None and canon_row["isin"]:
                return f"ISIN:{str(canon_row['isin']).upper()}"
            return f"ID:{canon}"
        return f"ID:{inst_id}"
    if isinstance(isin, str) and isin:
        cleaned = clean_isin(isin)
        row = resolve_isin_row(conn, cleaned)
        if row is not None:
            canon = canonical_instrument_id(conn, int(row["id"]))
            canon_row = conn.execute("SELECT isin FROM instruments WHERE id = ?", (canon,)).fetchone()
            if canon_row is not None and canon_row["isin"]:
                return f"ISIN:{str(canon_row['isin']).upper()}"
            return f"ID:{canon}"
        return f"ISIN:{cleaned}"
    return "UNKNOWN"


def change_set_dedup_key(conn: sqlite3.Connection, ops: Sequence[Mapping[str, Any]]) -> str:
    """Compute an accurate dedup key for a corporate-action change set.

    - Single op: `ca:<canonical_instrument>:<action_kind>:<ex_date>` (plus target for DEMERGER/MERGER),
      so same-day SPLIT and BONUS stay separate and different demergers stay separate!
    - Multi-op: `ca-set:<canonical_primary_instrument>:<sorted_action_kinds>:<ex_date>`
    """
    if len(ops) == 1:
        op = ops[0]
        inst_tok = _canonical_instrument_token(conn, op)
        kind = str(op.get("action_kind") or "").upper()
        ex_date = str(op.get("ex_date") or "")
        key = f"ca:{inst_tok}:{kind}:{ex_date}"
        if kind in ("DEMERGER", "MERGER"):
            target = (
                str(op.get("new_isin") or "").upper()
                or (f"ID:{op['new_instrument_id']}" if op.get("new_instrument_id") else "")
                or str(op.get("new_name") or "").strip().upper()
            )
            if target:
                key = f"{key}:{target}"
        return key
    primary = _canonical_instrument_token(conn, ops[0])
    kinds = "+".join(sorted(str(op.get("action_kind") or "").upper() for op in ops))
    ex_date = str(ops[0].get("ex_date") or "")
    return f"ca-set:{primary}:{kinds}:{ex_date}"


def _resolve_op_instrument_id(conn: sqlite3.Connection, op: Mapping[str, Any]) -> int | None:
    inst_id = op.get("instrument_id")
    if isinstance(inst_id, int):
        row = conn.execute("SELECT id FROM instruments WHERE id = ?", (inst_id,)).fetchone()
        return int(row["id"]) if row is not None else None
    isin = op.get("isin")
    if isinstance(isin, str) and isin:
        cleaned = clean_isin(isin)
        # Prefer exact stored ISIN first (matters for ISIN_CHANGE); fall back to resolved link.
        row = stored_instrument_row_by_isin(conn, cleaned) or resolve_isin_row(conn, cleaned)
        return int(row["id"]) if row is not None else None
    return None


def all_ops_already_recorded(conn: sqlite3.Connection, ops: Sequence[Mapping[str, Any]]) -> bool:
    """Return True if every corporate action op in `ops` is already live in `corporate_actions`."""
    if not ops:
        return False
    for op in ops:
        if str(op.get("op") or "corporate_action") != "corporate_action":
            return False
        inst_id = _resolve_op_instrument_id(conn, op)
        if inst_id is None:
            return False
        canon_id = canonical_instrument_id(conn, inst_id)
        kind = str(op.get("action_kind") or "").upper()
        ex_date = str(op.get("ex_date") or "")
        rows = conn.execute(
            """
            SELECT * FROM corporate_actions
            WHERE retired_at IS NULL
              AND action_kind = ?
              AND ex_date = ?
              AND instrument_id IN (?, ?)
            """,
            (kind, ex_date, inst_id, canon_id),
        ).fetchall()
        matched = False
        for row in rows:
            if Decimal(str(row["ratio_num"])) != Decimal(str(op.get("ratio_num", "1"))):
                continue
            if Decimal(str(row["ratio_den"])) != Decimal(str(op.get("ratio_den", "1"))):
                continue
            row_allot = str(row["allotment_date"] or "") or None
            op_allot = str(op.get("allotment_date") or "") or None
            if row_allot != op_allot:
                continue
            detail = json.loads(row["detail"] or "{}")
            if kind in ("DEMERGER", "MERGER", "ISIN_CHANGE"):
                target_isin = str(op.get("new_isin") or "").upper() or None
                target_id = op.get("new_instrument_id")
                row_new_id = row["new_instrument_id"]
                if target_id is not None and row_new_id != target_id:
                    continue
                if target_isin is not None:
                    row_new_isin: str | None = None
                    if row_new_id is not None:
                        trow = conn.execute(
                            "SELECT isin FROM instruments WHERE id = ?", (int(row_new_id),)
                        ).fetchone()
                        if trow is not None and trow["isin"]:
                            row_new_isin = str(trow["isin"]).upper()
                    if row_new_isin is None and detail.get("new_isin"):
                        row_new_isin = str(detail["new_isin"]).upper()
                    if row_new_isin != target_isin:
                        continue
            if kind == "DEMERGER":
                row_pct = detail.get("retained_cost_pct")
                op_pct = op.get("retained_cost_pct")
                if (row_pct is None) != (op_pct is None):
                    continue
                if row_pct is not None and Decimal(str(row_pct)) != Decimal(str(op_pct)):
                    continue
            matched = True
            break
        if not matched:
            return False
    return True


def _build_draft_for_op(conn: sqlite3.Connection, op: Mapping[str, Any]) -> corp_actions.ActionDraft:
    inst_id = _resolve_op_instrument_id(conn, op)
    if inst_id is None:
        target = op.get("isin") or f"instrument #{op.get('instrument_id')}"
        raise corp_actions.CorporateActionNotFound(
            f"Instrument {target} is not in your portfolio yet."
        )
    return corp_actions.parse_draft(
        instrument_id=inst_id,
        action_kind=str(op["action_kind"]),
        ex_date=op["ex_date"],
        record_date=op.get("record_date"),
        allotment_date=op.get("allotment_date"),
        ratio_num=op.get("ratio_num", "1"),
        ratio_den=op.get("ratio_den", "1"),
        retained_cost_pct=op.get("retained_cost_pct"),
        new_instrument_id=op.get("new_instrument_id"),
        new_isin=op.get("new_isin"),
        new_name=op.get("new_name"),
    )


def _summarize_holdings_by_account(
    ledger: Any, replay: Any
) -> dict[tuple[int, int], tuple[Decimal, Decimal]]:
    """Map (account_id, canonical_instrument_id) -> (units, total_cost) across ALL accounts."""
    totals: dict[tuple[int, int], tuple[Decimal, Decimal]] = {}
    for lot in replay.open_lots:
        key = (lot.account_id, lot.instrument_id)
        prev_u, prev_c = totals.get(key, (ZERO, ZERO))
        totals[key] = (prev_u + lot.remaining_units, prev_c + lot.remaining_cost)
    return totals


def preview_change_set(
    conn: sqlite3.Connection,
    ops: Sequence[Mapping[str, Any]],
    *,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Preview a change set inside a rolled-back SAVEPOINT and return combined before -> after rows."""
    effective_as_of = as_of or today_ist()
    before_ledger = load_ledger(conn, as_of=effective_as_of)
    before_replay = replay_lots(before_ledger)
    before_map = _summarize_holdings_by_account(before_ledger, before_replay)

    op_effects: list[dict[str, Any]] = []
    warnings: list[str] = []
    blocking_errors: list[str] = []
    created_ids: list[int] = []

    sp_name = "chavanni_cs_preview"
    started_tx = not conn.in_transaction
    if started_tx:
        conn.execute("BEGIN IMMEDIATE")
    conn.execute(f"SAVEPOINT {sp_name}")
    try:
        for idx, op in enumerate(ops):
            desc = describe_operation(op)
            try:
                draft = _build_draft_for_op(conn, op)
                aid = corp_actions.create_action(conn, draft)
                created_ids.append(aid)
                op_effects.append(
                    {
                        "index": idx,
                        "action_kind": str(op.get("action_kind") or ""),
                        "description": desc,
                        "status": "ready",
                        "message": "Will be recorded as a user-approved corporate action.",
                    }
                )
            except (
                corp_actions.CorporateActionNotFound,
                corp_actions.CorporateActionError,
                corp_actions.CorporateActionConflict,
            ) as exc:
                msg = redact_text_keep_example(str(exc))
                if isinstance(exc, corp_actions.CorporateActionNotFound):
                    warnings.append(msg)
                blocking_errors.append(msg)
                op_effects.append(
                    {
                        "index": idx,
                        "action_kind": str(op.get("action_kind") or ""),
                        "description": desc,
                        "status": "blocked",
                        "message": msg,
                    }
                )

        after_ledger = load_ledger(conn, as_of=effective_as_of)
        after_replay = replay_lots(after_ledger)
        after_map = _summarize_holdings_by_account(after_ledger, after_replay)
    finally:
        conn.execute(f"ROLLBACK TO {sp_name}")
        conn.execute(f"RELEASE {sp_name}")
        if started_tx and conn.in_transaction:
            conn.execute("ROLLBACK")

    # Build combined multi-account before -> after rows across EVERY affected account
    # (including hand-entered holdings where owner_pan is None).
    all_keys = sorted(set(before_map.keys()) | set(after_map.keys()))
    account_impacts: list[dict[str, Any]] = []
    for acc_id, inst_id in all_keys:
        b_units, b_cost = before_map.get((acc_id, inst_id), (ZERO, ZERO))
        a_units, a_cost = after_map.get((acc_id, inst_id), (ZERO, ZERO))
        if b_units == a_units and b_cost == a_cost:
            continue
        acc = after_ledger.accounts.get(acc_id) or before_ledger.accounts.get(acc_id)
        inst = after_ledger.instruments.get(inst_id) or before_ledger.instruments.get(inst_id)
        acc_label = (
            format_account_label(acc.institution, acc.external_id, acc.kind)
            if acc is not None
            else f"Account #{acc_id}"
        )
        owner_pan_masked = mask_pan(acc.owner_pan) if acc is not None and acc.owner_pan else None
        account_impacts.append(
            {
                "account_id": acc_id,
                "account_label": acc_label,
                "owner_pan_masked": owner_pan_masked,
                "instrument_id": inst_id,
                "instrument_name": inst.name if inst is not None else f"Instrument #{inst_id}",
                "isin": inst.isin if inst is not None else None,
                "before_units": corp_actions.units_text(b_units),
                "after_units": corp_actions.units_text(a_units),
                "delta_units": corp_actions.units_text(a_units - b_units),
                "before_cost": f"{b_cost:.2f}",
                "after_cost": f"{a_cost:.2f}",
            }
        )

    if not blocking_errors and not account_impacts:
        warnings.append(
            "This change set has no unit or cost-basis impact on your current open holdings as of "
            f"{effective_as_of.isoformat()}."
        )

    return {
        "as_of": effective_as_of.isoformat(),
        "can_apply": len(blocking_errors) == 0 and len(created_ids) == len(ops),
        "blocking_errors": blocking_errors,
        "warnings": warnings,
        "operations": op_effects,
        "account_impacts": account_impacts,
    }


def apply_change_set(
    conn: sqlite3.Connection,
    ops: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Atomically apply all operations in `ops` inside the caller's `write_tx`."""
    action_ids: list[int] = []
    for op in ops:
        draft = _build_draft_for_op(conn, op)
        aid = corp_actions.create_action(conn, draft)
        action_ids.append(aid)
    return {"corporate_action_ids": action_ids}


def undo_change_set(
    conn: sqlite3.Connection,
    applied_result: Mapping[str, Any],
) -> dict[str, Any]:
    """Atomically undo an applied corporate-action change set inside the caller's `write_tx`.

    Pre-checks every `action_id` is still live (`retired_at IS NULL`) and unreplaced, then calls
    `delete_action` in reverse creation order (preserving ISIN-link delete blockers).
    """
    raw_ids = applied_result.get("corporate_action_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise ChangeSetUndoBlockedError("No recorded corporate actions found to undo.")
    action_ids = [int(x) for x in raw_ids]

    for aid in action_ids:
        row = conn.execute(
            "SELECT id, retired_at, retired_reason FROM corporate_actions WHERE id = ?",
            (aid,),
        ).fetchone()
        if row is None:
            raise ChangeSetUndoBlockedError(
                f"Corporate action #{aid} no longer exists and cannot be undone."
            )
        if row["retired_at"] is not None:
            reason = str(row["retired_reason"] or "retired")
            raise ChangeSetUndoBlockedError(
                f"Corporate action #{aid} was already {reason} and cannot be undone from Inbox."
            )
        replacement = conn.execute(
            "SELECT id FROM corporate_actions WHERE replaces_id = ? LIMIT 1",
            (aid,),
        ).fetchone()
        if replacement is not None:
            raise ChangeSetUndoBlockedError(
                f"Corporate action #{aid} was later edited (replaced by #{replacement['id']}) and "
                "cannot be undone from Inbox."
            )

    for aid in reversed(action_ids):
        try:
            corp_actions.delete_action(conn, aid)
        except (
            corp_actions.CorporateActionError,
            corp_actions.CorporateActionNotFound,
        ) as exc:
            raise ChangeSetUndoBlockedError(str(exc)) from exc

    return {"undone_corporate_action_ids": list(reversed(action_ids))}
