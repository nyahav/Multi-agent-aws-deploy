"""Shared boto3 session.

Every module that talks to AWS builds its clients from this one session, so the
region and optional named profile are resolved in exactly one place.
"""

import boto3

from app.config import _clear_empty_aws_profile_env, settings

_clear_empty_aws_profile_env()

_session_kwargs = {"region_name": settings.region}
_profile = (settings.aws_profile or "").strip() or None
if _profile:
    _session_kwargs["profile_name"] = _profile

session = boto3.Session(**_session_kwargs)
