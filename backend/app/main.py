# main.py
from datetime import datetime
from typing import Any, Dict, List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Import the refactored handler and manager
from .ws.handlers import handle_ws
from .room.room_manager import room_manager


# API Models
class RoomInfo(BaseModel):
    room_id: str
    player_count: int
    game_in_progress: bool


app = FastAPI(title="Shanghai Mahjong Backend", version="1.0.0")

# ... (Ang iyong CORS middleware ay mananatiling pareho) ...
ALLOWED_ORIGINS = ['*']
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health() -> dict:
    """健康检查接口"""
    return {
        "status": "ok",
        "time": datetime.utcnow().isoformat(),
        "version": app.version
    }

@app.get("/api/rooms")
async def list_rooms() -> List[RoomInfo]:
    """获取所有房间信息 (Updated)"""
    rooms: List[RoomInfo] = []
    # Iterate over the manager's rooms
    for room_id, room in room_manager.rooms.items():
        rooms.append(RoomInfo(
            room_id=room_id,
            # Get player count from the room's client list
            player_count=len(room.clients),
            game_in_progress=bool(room.game and room.game.started)
        ))
    return rooms

@app.get("/api/rooms/{room_id}")
async def get_room_info(room_id: str) -> Dict[str, Any]:
    """获取特定房间信息 (Updated)"""
    room = room_manager.rooms.get(room_id)
    if not room:
        return Response(status_code=404, content="Room not found")
        
    game = room.game
    players = [
        {"name": client.name, "online": client.is_online}
        for client in room.clients.values()
    ]
    
    return {
        "room_id": room_id,
        "player_count": len(room.clients),
        "players": players,
        "game_in_progress": bool(game and game.started),
        "game_info": {
            "wall_count": len(game.wall),
            "turn_index": game.turn_index if game and game.started else None,
            "score_multiplier": game.score_multiplier,
        } if game else None
    }


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await handle_ws(websocket)


@app.websocket("/ws/")
async def websocket_endpoint_slash(websocket: WebSocket) -> None:
    await handle_ws(websocket)