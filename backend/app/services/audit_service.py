"""审计留痕写入助手（`audit_logs` 只增不改）。"""

from __future__ import annotations

import json
from typing import Any

from ..models import AuditLog

SYSTEM_ACTOR_ID = "system"
SYSTEM_ACTOR_NAME = "系统风控引擎"


def _dump(state: Any | None) -> str | None:
    if state is None:
        return None
    return json.dumps(state, ensure_ascii=False, default=str)


def log_audit(
    db,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    detail: str,
    actor_id: str = SYSTEM_ACTOR_ID,
    actor_name: str = SYSTEM_ACTOR_NAME,
    actor_role: str = "SYSTEM",
    before_state: Any | None = None,
    after_state: Any | None = None,
    commit: bool = True,
) -> AuditLog:
    """写入一条审计日志，默认立即提交（风控拦截场景需先留痕再抛错）。"""
    record = AuditLog(
        entity_type=entity_type,
        entity_id=str(entity_id),
        action=action,
        actor_id=actor_id,
        actor_name=actor_name,
        actor_role=actor_role,
        before_state_json=_dump(before_state),
        after_state_json=_dump(after_state),
        detail=detail,
    )
    db.add(record)
    if commit:
        db.commit()
    return record


__all__ = ["log_audit", "SYSTEM_ACTOR_ID", "SYSTEM_ACTOR_NAME"]
