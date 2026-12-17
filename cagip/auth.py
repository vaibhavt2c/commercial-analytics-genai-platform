from __future__ import annotations

from fastapi import HTTPException

ROLES = ("Admin", "Analyst", "Manager")
PERMISSIONS = {
    "upload": {"Admin", "Analyst"},
    "audit": {"Admin"},
    "admin": {"Admin"},
    "analytics": {"Admin", "Analyst", "Manager"},
    "copilot": {"Admin", "Analyst", "Manager"},
    "reports": {"Admin", "Analyst", "Manager"},
    "review": {"Admin", "Analyst"},
}


def require_role(role: str, permission: str) -> str:
    normalized = role.title()
    if normalized not in ROLES or normalized not in PERMISSIONS.get(permission, set()):
        raise HTTPException(status_code=403, detail=f"Role is not authorized for {permission}.")
    return normalized


def require_role_value(role: str, permission: str) -> str:
    normalized = role.title()
    if normalized not in ROLES or normalized not in PERMISSIONS.get(permission, set()):
        raise PermissionError(f"Role is not authorized for {permission}.")
    return normalized
