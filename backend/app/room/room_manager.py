# room_manager.py
import json
import traceback
from datetime import datetime
from typing import Dict
from fastapi import WebSocket, WebSocketDisconnect

from .room import Room

class RoomManager:
    def __init__(self):
        # Stores all active rooms
        self.rooms: Dict[str, Room] = {}
        # Maps active websockets to their room for easy lookup
        self.ws_to_room: Dict[WebSocket, Room] = {}
        # Maps active websockets to their user_id
        self.ws_to_user: Dict[WebSocket, str] = {}

    async def handle_connect(self, websocket: WebSocket):
        """Handles a new, unauthenticated websocket connection."""
        await websocket.accept()
        await websocket.send_json({
            "type": "hello",
            "payload": {"message": "connected to Shanghai Mahjong WS, please join"},
        })

    async def handle_disconnect(self, websocket: WebSocket):
        """Handles a websocket disconnection."""
        room = self.ws_to_room.pop(websocket, None)
        user_id = self.ws_to_user.pop(websocket, None)
        
        if room and user_id:
            # Tell the room this user disconnected
            await room.handle_disconnect(websocket, user_id)
            
            # If room is now empty (no clients at all), remove it
            if room.all_players_offline():
                self.rooms.pop(room.room_id, None)
                print(f"Room {room.room_id} closed.")

    async def handle_message(self, websocket: WebSocket, data: dict):
        """Routes an incoming message from a websocket."""
        msg_type = data.get("type")
        payload = data.get("payload") or {}

        if msg_type == "ping":
            await websocket.send_json({"type": "pong", "payload": {"ts": datetime.utcnow().isoformat()}})
            return

        if msg_type == "join":
            room_id = str(payload.get("roomId", "lobby")).strip() or "lobby"
            user_id = str(payload.get("userId", "")).strip()
            name = str(payload.get("name", "guest")).strip() or "guest"
            
            if not user_id:
                await websocket.send_json({"type": "error", "payload": {"message": "userId is required for join"}})
                return

            # If this websocket was already in a room, disconnect it first
            if websocket in self.ws_to_room:
                await self.handle_disconnect(websocket)
                
            # Get or create the room
            room = self.rooms.get(room_id)
            if not room:
                room = Room(room_id)
                self.rooms[room_id] = room
                print(f"Room {room_id} created.")
            
            # Add user to maps
            self.ws_to_room[websocket] = room
            self.ws_to_user[websocket] = user_id
            
            # Let the room handle the join logic
            await room.handle_join(websocket, user_id, name)
            await websocket.send_json({
                "type": "joined",
                "payload": {"roomId": room_id, "name": name, "userId": user_id},
            })

        else:
            # Route other messages (discard, start, etc.) to the correct room
            room = self.ws_to_room.get(websocket)
            user_id = self.ws_to_user.get(websocket)
            
            if room and user_id:
                await room.handle_message(user_id, msg_type, payload)
            else:
                await websocket.send_json({
                    "type": "error",
                    "payload": {"message": "not joined or unknown message type"},
                })
    
    async def check_reaction_timeouts(self):
        """Periodically check all active rooms for timeouts."""
        # This is more efficient than checking on every message
        for room in self.rooms.values():
            await room.check_reaction_timeout()

# Create the singleton instance
room_manager = RoomManager()