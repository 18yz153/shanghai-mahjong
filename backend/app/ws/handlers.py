# handler.py
from typing import Any
import json
import traceback
from fastapi import WebSocket, WebSocketDisconnect

# Import the singleton manager
from ..room.room_manager import room_manager

async def handle_ws(websocket: WebSocket) -> None:
    """The main websocket handler, delegates all logic to the RoomManager."""
    await room_manager.handle_connect(websocket)
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                data: Any = json.loads(raw)
            except Exception:
                await websocket.send_json({
                    "type": "error",
                    "payload": {"message": "invalid JSON"},
                })
                continue
            
            # Delegate message handling to the manager
            await room_manager.handle_message(websocket, data)

            # The reaction check logic from original ws.py is better
            # handled by the room itself or a background task.
            # Let's check on every message for simplicity, 
            # though a background task is better.
            room = room_manager.ws_to_room.get(websocket)
            if room:
                await room.check_reaction_timeout()

    except WebSocketDisconnect:
        await room_manager.handle_disconnect(websocket)
    except Exception:
        traceback.print_exc()
        # Ensure disconnect is called even on other errors
        await room_manager.handle_disconnect(websocket)