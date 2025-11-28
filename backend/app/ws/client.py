# client.py
from __future__ import annotations
from dataclasses import dataclass
from fastapi import WebSocket

@dataclass
class Client:
    user_id: str
    name: str
    websocket: WebSocket | None = None
    room_id: str | None = None
    
    @property
    def is_online(self) -> bool:
        """Check if the client has an active websocket connection."""
        return self.websocket is not None