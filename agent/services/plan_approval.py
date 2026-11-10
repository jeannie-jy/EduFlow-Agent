"""Version-bound approval identities; no model or database access."""

import hashlib
import json
import uuid

PROTOCOL = "plan-approval-v1"


def plan_digest(plan: dict) -> str:
    return hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def new_identity(plan: dict) -> dict:
    return {"approval_id": str(uuid.uuid4()), "plan_digest": plan_digest(plan),
            "approval_protocol": PROTOCOL}


def validate_identity(plan: dict, identity: dict | None) -> None:
    if not isinstance(identity, dict) or identity.get("approval_protocol") != PROTOCOL:
        raise ValueError("LEGACY_APPROVAL_REQUIRES_REPLAN")
    if (not identity.get("approval_id") or identity.get("plan_digest") != plan_digest(plan)):
        raise ValueError("STALE_PLAN_APPROVAL")
