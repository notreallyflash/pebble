"""Liveness check (T2 Q7): no authentication, no database query and no connection.

A database readiness endpoint is deliberately not provided in T2; it is revisited during
hosting design, taking Neon scale-to-zero into account.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class Health(BaseModel):
    status: Literal["ok"]


@router.get("/health", response_model=Health, summary="Liveness")
def health() -> Health:
    return Health(status="ok")
