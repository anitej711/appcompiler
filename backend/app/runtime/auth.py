"""Runtime auth middleware + role / business-rule enforcement.

Identity is resolved from an `X-User: <user_id>` header (looked up in the users
table to obtain role + plan). Authorization is driven entirely by the spec:

  - RBAC:  a request to (entity, action) must be granted by some
           auth.permission for the caller's role.
  - Row scope: a 'own'-scoped grant restricts rows to those the caller owns.
  - Business rules: declarative rules (e.g. premium gating) can deny a
           capability when their condition holds.

Condition evaluation is intentionally restricted to a safe
`user.<field> <op> <literal>` grammar — no arbitrary code execution.
"""

from __future__ import annotations

import operator
import re
from typing import Dict, Optional, Type

from fastapi import Header, HTTPException

from ..ir.appspec import AppSpec
from ..naming import table_name

_OPS = {
    "==": operator.eq, "!=": operator.ne,
    ">=": operator.ge, "<=": operator.le,
    ">": operator.gt, "<": operator.lt,
}
_CONDITION = re.compile(r"\s*user\.(\w+)\s*(==|!=|>=|<=|>|<)\s*(.+?)\s*$")

ANONYMOUS = {"id": None, "role": "anonymous", "plan": "free"}


def eval_condition(when: str, user: Dict) -> bool:
    """Evaluate a single `user.<field> <op> <literal>` comparison safely."""
    m = _CONDITION.match(when or "")
    if not m:
        return False
    field, op, literal = m.groups()
    literal = literal.strip().strip("'\"")
    left = str(user.get(field, ""))
    try:
        return _OPS[op](left, literal)
    except Exception:
        return False


def make_auth_dependency(spec: AppSpec, models: Dict[str, Type], session_factory):
    """Build the FastAPI dependency that resolves the current user."""
    users_table = table_name("User")
    UserModel = models.get(users_table)

    def get_current_user(x_user: Optional[str] = Header(default=None, alias="X-User")) -> Dict:
        if not x_user or UserModel is None:
            return dict(ANONYMOUS)
        with session_factory() as session:
            obj = session.get(UserModel, x_user)
        if obj is None:
            return {"id": x_user, "role": "anonymous", "plan": "free"}
        data = {c.name: getattr(obj, c.name) for c in UserModel.__table__.columns}
        data.setdefault("role", "user")
        data.setdefault("plan", "free")
        return data

    return get_current_user


def authorize(spec: AppSpec, user: Dict, entity: str, action: str) -> str:
    """Enforce RBAC + business rules. Returns the row scope ('all' | 'own').

    Raises HTTPException(403) when denied.
    """
    grants = [
        p for p in spec.auth.permissions
        if p.role == user.get("role") and p.entity == entity and action in p.actions
    ]
    if not grants:
        raise HTTPException(
            status_code=403,
            detail=f"Role '{user.get('role')}' is not permitted to {action} {entity}.",
        )

    capability = f"{entity}.{action}"
    for rule in spec.auth.rules:
        if capability in rule.deny and eval_condition(rule.when, user):
            raise HTTPException(status_code=403, detail=rule.message)

    # Most permissive scope wins if multiple grants apply.
    return "all" if any(p.scope == "all" for p in grants) else "own"
