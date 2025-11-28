# room.py
import asyncio
import time
from typing import Dict, List, Any
from fastapi import WebSocket

from ..ws.client import Client
from .game_state import GameState

class Room:
    def __init__(self, room_id: str):
        self.room_id = room_id
        self.clients: Dict[str, Client] = {} # user_id -> Client
        self.game: GameState = GameState()

    def all_players_offline(self) -> bool:
        """
        检查此房间中的所有客户端是否当前都处于离线状态。
        """
        if not self.clients:
            # 如果房间是空的 (没有客户端)
            # 这种情况理论上不应触发“杀死”，因为“空房间”本就该被清理
            # 但如果它发生了，它不算是“全部离线”，而是“无人”
            return False
            
        # 检查是否 *任何* 客户端处于在线状态
        # 如果没有任何一个在线，则返回 True (即全部离线)
        return not any(c.is_online for c in self.clients.values())

    def get_online_clients(self) -> List[Client]:
        """Get all clients with an active websocket."""
        return [c for c in self.clients.values() if c.is_online]

    async def handle_join(self, websocket: WebSocket, user_id: str, name: str):
        """Handles a user joining or rejoining the room."""
        if user_id in self.clients:
            # Reconnection
            client = self.clients[user_id]
            client.websocket = websocket
            client.name = name # Update name on reconnect
            client.room_id = self.room_id
            await self.broadcast({
                "type": "system",
                "payload": {"message": f"{name} reconnected to room {self.room_id}"},
            })
        else:
            # New connection
            client = Client(user_id=user_id, name=name, websocket=websocket, room_id=self.room_id)
            self.clients[user_id] = client
            await self.broadcast({
                "type": "system",
                "payload": {"message": f"{name} joined room {self.room_id}"},
            })
        
        # Always broadcast state on join/rejoin
        await self.broadcast_state()

    async def handle_disconnect(self, websocket: WebSocket, user_id: str):
        """Handles a client disconnecting (websocket closed)."""
        client = self.clients.get(user_id)
        if client and client.websocket == websocket:
            client.websocket = None # Mark as offline
            await self.broadcast({
                "type": "system",
                "payload": {"message": f"{client.name} disconnected"},
            })
            await self.broadcast_state() # Update UI for all to show offline status
            
            # Optional: If all players are offline, maybe pause/end game
            # ...

    async def handle_message(self, user_id: str, msg_type: str, payload: dict):
        """Handle incoming messages from an authenticated user in this room."""
        client = self.clients.get(user_id)
        if not client:
            return # Should not happen if RoomManager is correct

        # Game-related messages
        if msg_type == "start":
            if not self.game.started:
                # Start game with currently online players
                online_ids = [c.user_id for c in self.get_online_clients()]
                if online_ids:
                    self.game.start(online_ids)
                    await self.broadcast_state()
        
        elif msg_type == "discard":
            tile = str(payload.get("tile", "")).strip()
            ok = self.game.discard(user_id, tile)
            if not ok:
                await self.send_to_client(user_id, {
                    "type": "error",
                    "payload": {"message": "cannot discard now or tile not in hand"},
                })
            else:
                await self.broadcast_state() # Discard successful, broadcast new state
        
        elif msg_type == "ting":
            if self.game.started and self.game.player_order and \
               self.game.player_order[self.game.turn_index] == user_id and self.game.expects_discard:
                self.game.ting_pending[user_id] = True
                await self.broadcast_state()
            else:
                await self.send_to_client(user_id, {"type": "error", "payload": {"message": "ting only on your turn before discard"}})
        
        elif msg_type == "ting_cancel":
            if user_id in self.game.ting_pending:
                self.game.ting_pending[user_id] = False
                await self.broadcast_state()
            else:
                await self.send_to_client(user_id, {"type": "error", "payload": {"message": "no ting pending"}})

        elif msg_type == "roll_dice":
            if not self.game.waiting_for_dice or self.game.dice_roller != user_id:
                await self.send_to_client(user_id, {"type": "error", "payload": {"message": "not your turn to roll dice"}})
            else:
                self.game.dice_values = self.game.roll_dice()
                current_mult, next_mult = self.game.calculate_dice_multiplier(self.game.dice_values)
                self.game.score_multiplier = current_mult * self.game.score_multiplier
                self.game.next_game_multiplier = next_mult
                self.game._start_game()
                await self.broadcast_state()

        elif msg_type == "claim":
            claim = payload.get("claim") or {}
            if not self.game.reaction_active:
                await self.send_to_client(user_id, {"type": "error", "payload": {"message": "no reaction window"}})
            else:
                avail = self.game.compute_actions_for(user_id)
                claim_id = str(claim.get("id", ""))
                chosen = next((a for a in avail if a.get("id") == claim_id), None)
                if not chosen:
                    await self.send_to_client(user_id, {"type": "error", "payload": {"message": "invalid claim"}})
                else:
                    self.game.reaction_claims[user_id] = chosen
                    self.game.resolve_reactions() # Try to resolve
                    await self.broadcast_state()

    async def check_reaction_timeout(self):
        """Called periodically to resolve reactions if deadline passed."""
        if self.game.reaction_active and self.game.reaction_deadline_ts and \
           time.time() >= self.game.reaction_deadline_ts:
            
            resolved_action = self.game.resolve_reactions()
            if resolved_action is not None: # A resolution happened
                await self.broadcast_state()
            elif self.game.reaction_active: # No resolution, but still active (e.g. self-draw pass)
                # This case needs careful handling.
                # Let's assume resolve_reactions() handles all timeouts correctly.
                # The original logic in ws.py (line 919) was complex.
                # A simpler model:
                if self.game.last_discard:
                    # Timeout on discard
                    from_uid, _ = self.game.last_discard
                    all_targets = [uid for uid in self.game.player_order if uid != from_uid]
                    if set(self.game.reaction_claims.keys()) != set(all_targets):
                         # Not all passed, timeout means "pass" for remaining
                         self.game.resolve_reactions() # Force resolve
                else:
                    # Timeout on self-draw (e.g. self-win)
                    self.game.resolve_reactions() # Force resolve (will become pass)
                
                await self.broadcast_state()


    async def send_to_client(self, user_id: str, message: dict):
        """Send a JSON message to a specific client if they are online."""
        client = self.clients.get(user_id)
        if client and client.websocket:
            try:
                await client.websocket.send_json(message)
            except Exception:
                # Handle broken pipe, etc.
                await self.handle_disconnect(client.websocket, client.user_id)

    async def broadcast(self, message: dict):
        """Send a JSON message to all online clients in the room."""
        online_clients = self.get_online_clients()
        if not online_clients:
            return
        
        # Use asyncio.gather for concurrent sending
        tasks = [self.send_to_client(client.user_id, message) for client in online_clients]
        await asyncio.gather(*tasks)

    async def broadcast_state(self):
        """Send the current game state, serialized for each player."""
        if not self.game:
            return
            
        online_clients = self.get_online_clients()
        if not online_clients:
            return

        tasks = []
        for client in online_clients:
            # Generate the state specific to this client
            state_payload = self.game.serialize_for(client.user_id, self.clients)
            message = {"type": "state", "payload": state_payload}
            # Add task to send this specific state
            tasks.append(self.send_to_client(client.user_id, message))
        
        await asyncio.gather(*tasks)