"""Shared standard response envelopes."""

from pydantic import BaseModel


class MessageResponse(BaseModel):
    message: str


class StatusResponse(BaseModel):
    status: str
    message: str | None = None
