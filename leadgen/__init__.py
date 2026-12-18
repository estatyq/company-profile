"""Unified xCombine Leadgen & Outreach Hub backend package."""

from __future__ import annotations

from .blueprint import create_leadgen_blueprint, register_leadgen
from .db import LeadgenDB
from .jobs import DEFAULT_JOB_RUNNER, JobRunner

__all__ = [
    "DEFAULT_JOB_RUNNER",
    "JobRunner",
    "LeadgenDB",
    "create_leadgen_blueprint",
    "register_leadgen",
]
