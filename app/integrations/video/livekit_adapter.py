"""LiveKit SDK Adapter for generating signed WebRTC room JWTs."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from livekit import api

from app.config import settings


def create_livekit_jwt(
    *,
    identity: str,
    name: str,
    room: str,
    can_publish: bool,
    can_subscribe: bool,
    can_publish_data: bool,
    room_admin: bool,
    metadata: dict[str, Any],
    ttl_minutes: int,
) -> tuple[str, datetime]:
    """Build and sign a LiveKit AccessToken JWT without coupling to domain ORM models."""
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=ttl_minutes)

    grants = api.VideoGrants(
        room=room,
        room_join=True,
        can_publish=can_publish,
        can_subscribe=can_subscribe,
        can_publish_data=can_publish_data,
        room_admin=room_admin,
    )

    token = (
        api.AccessToken(settings.LIVEKIT_API_KEY, settings.LIVEKIT_API_SECRET)
        .with_identity(identity)
        .with_name(name)
        .with_metadata(json.dumps(metadata))
        .with_grants(grants)
        .with_ttl(timedelta(minutes=ttl_minutes))
    )
    return token.to_jwt(), expires_at


class LiveKitAdapter:
    """Thin adapter exposing LiveKit token generation."""

    create_token = staticmethod(create_livekit_jwt)
