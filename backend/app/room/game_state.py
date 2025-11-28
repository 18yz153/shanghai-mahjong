# game_state.py
from __future__ import annotations
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Dict, Set, List, Optional, Tuple, Deque
import random
import time
import asyncio

# Import rules and client model
from ..rules.shanghai import *
from ..ws.client import Client

@dataclass
class GameState:
    started: bool = False
    wall: Deque[str] = field(default_factory=deque)
    turn_index: int = 0
    # IMPORTANT: All keys are now str (user_id) instead of WebSocket
    player_order: List[str] = field(default_factory=list)
    hands: Dict[str, List[str]] = field(default_factory=dict)
    expects_discard: bool = False
    discard_piles: Dict[str, List[str]] = field(default_factory=dict)
    bonus_piles: Dict[str, List[str]] = field(default_factory=dict)
    exposed_melds: Dict[str, List[dict]] = field(default_factory=dict)
    scores: Dict[str, int] = field(default_factory=dict)
    last_discard: Optional[Tuple[str, str]] = None # (user_id, tile)
    reaction_active: bool = False
    reaction_deadline_ts: float = 0.0
    reaction_actions: Dict[str, List[dict]] = field(default_factory=dict)
    reaction_claims: Dict[str, dict] = field(default_factory=dict)
    reaction_task: Optional[asyncio.Task] = None # This might be better handled by Room
    ting_flags: Dict[str, bool] = field(default_factory=dict)
    last_drawn: Dict[str, Optional[str]] = field(default_factory=dict)
    ting_pending: Dict[str, bool] = field(default_factory=dict)
    dice_values: List[int] = field(default_factory=list)
    score_multiplier: int = 1
    next_game_multiplier: int = 1
    last_winner: Optional[str] = None # user_id
    game_count: int = 0
    waiting_for_dice: bool = False
    dice_roller: Optional[str] = None # user_id

    def roll_dice(self) -> List[int]:
        return [random.randint(1, 6) for _ in range(2)]

    def calculate_dice_multiplier(self, dice_values: List[int]) -> Tuple[int, int]:
        if len(dice_values) != 2:
            return 1, 1
        current_multiplier = 2 if dice_values[0] == dice_values[1] else 1
        next_multiplier = 2 if abs(dice_values[0] - dice_values[1]) == 3 else 1
        return current_multiplier, next_multiplier

    def start(self, player_ids: List[str]) -> None:
        if self.started or not player_ids:
            return
            
        self.game_count += 1
        self.player_order = player_ids[:4]
        
        if self.game_count == 1:
            self.scores = {uid: 0 for uid in self.player_order}
            self.dice_values = self.roll_dice()
            current_mult, next_mult = self.calculate_dice_multiplier(self.dice_values)
            self.score_multiplier = current_mult
            self.next_game_multiplier = next_mult
            self._start_game()
            
    def _start_game(self) -> None:
        self.started = True
        wall_tiles = build_wall()
        random.shuffle(wall_tiles)
        self.wall = deque(wall_tiles)
        
        self.hands = {uid: [] for uid in self.player_order}
        self.bonus_piles = {uid: [] for uid in self.player_order}
        self.ting_flags = {uid: False for uid in self.player_order}
        self.last_drawn = {uid: None for uid in self.player_order}
        self.ting_pending = {uid: False for uid in self.player_order}
        self.exposed_melds = {uid: [] for uid in self.player_order}
        self.discard_piles = {uid: [] for uid in self.player_order}
        self.waiting_for_dice = False
        self.dice_roller = None
        self.last_discard = None
        self.reaction_active = False
        self.reaction_deadline_ts = 0.0
        self.reaction_actions = {}
        self.reaction_claims = {}
        
        for _ in range(13):
            for uid in self.player_order:
                if self.wall:
                    self.hands[uid].append(self.draw_from_tail())
                    self.process_bonus_chain(uid)
        for uid in self.player_order:
            self.hands[uid].sort(key=tile_sort_key)
            
        if self.last_winner and self.last_winner in self.player_order:
            self.turn_index = self.player_order.index(self.last_winner)
        else:
            self.turn_index = 0
            
        self.auto_draw_current()
        self.expects_discard = True

    def draw_from_tail(self) -> str:
        return self.wall.pop()

    def draw_from_head(self) -> str:
        return self.wall.popleft()

    def process_bonus_chain(self, user_id: str) -> None:
        while self.hands.get(user_id) and is_bonus_tile(self.hands[user_id][-1]):
            bonus = self.hands[user_id].pop()
            self.bonus_piles.setdefault(user_id, []).append(bonus)
            if not self.wall:
                break
            tile = self.draw_from_head()
            self.hands[user_id].append(tile)
            self.last_drawn[user_id] = tile

    def auto_draw_current(self) -> Optional[str]:
        if not self.started or not self.player_order:
            return None
        current_uid = self.player_order[self.turn_index]
        if not self.wall:
            return None
        tile = self.draw_from_tail()
        self.hands.setdefault(current_uid, []).append(tile)
        self.last_drawn[current_uid] = tile
        self.process_bonus_chain(current_uid)
        
        if self.can_win_on_self_draw(current_uid):
            self.reaction_active = True
            self.expects_discard = False
            self.reaction_actions = {
                current_uid: [{"id": f"self-win", "type": "self-win", "tile": tile}]
            }
            self.reaction_deadline_ts = time.time() + 5.0
        else:
            self.expects_discard = True
            
        return tile
        
    def can_win_on_self_draw(self, user_id: str) -> bool:
        if not self.ting_flags.get(user_id, False):
            return False
        hand = self.hands.get(user_id, [])
        exposed = list(self.exposed_melds.get(user_id, []))
        return can_win_hand(hand, exposed)

    def can_discard(self, user_id: str) -> bool:
        return self.started and self.player_order and \
               self.player_order[self.turn_index] == user_id and self.expects_discard

    def discard(self, user_id: str, tile: str) -> bool:
        if not self.can_discard(user_id):
            return False
        hand = self.hands.get(user_id, [])
        
        if self.ting_flags.get(user_id, False):
            must = self.last_drawn.get(user_id)
            if must is None or tile != must:
                return False
            self.last_drawn[user_id] = None
            
        if self.ting_pending.get(user_id, False):
            trial = list(hand)
            if tile not in trial:
                return False
            trial.remove(tile)
            exposed = list(self.exposed_melds.get(user_id, []))
            if len(winning_tiles_for(trial, exposed)) == 0:
                return False
                
        if tile not in hand:
            return False
            
        hand.remove(tile)
        hand.sort(key=tile_sort_key)
        self.discard_piles.setdefault(user_id, []).append(tile)
        self.last_discard = (user_id, tile)
        
        if self.ting_pending.get(user_id, False):
            self.ting_flags[user_id] = True
            self.ting_pending[user_id] = False
            
        self.start_reactions()
        return True

    def start_reactions(self) -> None:
        self.reaction_active = True
        self.expects_discard = False
        self.reaction_actions = {}
        self.reaction_claims = {}
        
        if not self.last_discard:
            return
        from_uid, tile = self.last_discard
        has_possible_reactions = False
        
        for uid in self.player_order:
            if uid == from_uid:
                continue
            actions = self.compute_actions_for(uid)
            if actions and not all(a['type'] == 'pass' for a in actions):
                has_possible_reactions = True
                break
        
        if has_possible_reactions:
            self.reaction_deadline_ts = time.time() + 5.0
        else:
            self.turn_index = (self.player_order.index(from_uid) + 1) % len(self.player_order)
            self.auto_draw_current()
            self.expects_discard = True
            self.clear_reactions()

    def compute_actions_for(self, user_id: str) -> List[dict]:
        actions: List[dict] = []
        if not self.reaction_active:
            return actions

        if not self.last_discard:
            return list(self.reaction_actions.get(user_id, []))

        from_uid, tile = self.last_discard
        if user_id == from_uid:
            return actions
            
        hand = self.hands.get(user_id, [])
        is_ting = self.ting_flags.get(user_id, False)
            
        if is_ting:
            exposed = list(self.exposed_melds.get(user_id, []))
            if can_win_hand(hand + [tile], exposed):
                actions.append({"id": f"win-{tile}", "type": "win", "tile": tile})
            return actions
            
        count = hand.count(tile)
        if count >= 2:
            actions.append({"id": f"pong-{tile}", "type": "pong", "tiles": [tile, tile]})
        if count >= 3:
            actions.append({"id": f"kong-{tile}", "type": "kong", "tiles": [tile, tile, tile]})
        
        if self.is_suited(tile) and self.next_player_is(user_id, from_uid):
            for needed in self.chi_options(tile):
                if all(x in hand for x in needed):
                    actions.append({"id": f"chi-{'-'.join(needed)}", "type": "chi", "tiles": needed})
        if actions:
            actions.append({"id": "pass", "type": "pass"})
        return actions

    def is_suited(self, tile: str) -> bool:
        return len(tile) >= 2 and tile[0] in SUITS and tile[1:].isdigit()

    def next_player_is(self, user_id: str, from_uid: str) -> bool:
        if from_uid not in self.player_order:
            return False
        idx = self.player_order.index(from_uid)
        nxt_uid = self.player_order[(idx + 1) % len(self.player_order)]
        return user_id == nxt_uid

    def chi_options(self, tile: str) -> List[List[str]]:
        suit = tile[0]
        n = int(tile[1:])
        opts: List[List[str]] = []
        def t(x: int) -> str: return f"{suit}{x}"
        if n-2 >= 1:
            opts.append([t(n-2), t(n-1)])
        if 1 <= n-1 and n+1 <= 9:
            opts.append([t(n-1), t(n+1)])
        if n+2 <= 9:
            opts.append([t(n+1), t(n+2)])
        return opts
        
    def calculate_score(self, user_id: str) -> int:
        score = 0
        hand = self.hands.get(user_id, [])
        exposed = list(self.exposed_melds.get(user_id, []))
        bonus_count = len(self.bonus_piles.get(user_id, []))
        score += bonus_count
        
        for meld in exposed:
            if meld['type'] == 'pong':
                if meld['tile'] in WINDS:
                    score += 1
            elif meld['type'] == 'kong':
                if meld['tile'] in WINDS:
                    score += 2
                else:
                    score += 1
        score = 10 if score == 0 else score
        
        multiplier = 1
        if is_seven_pairs(hand, exposed):
            multiplier *= 2
        if is_pure_suit(hand, exposed):
            multiplier *= 4
        elif is_half_suit(hand, exposed):
            multiplier *= 2
        if is_all_pongs(hand, exposed):
            multiplier *= 2
                    
        return score * multiplier

    def seating_priority(self, claimers: List[str], from_uid: str) -> List[str]:
        order: List[str] = []
        if from_uid not in self.player_order:
            return claimers
        start = (self.player_order.index(from_uid) + 1) % len(self.player_order)
        for i in range(len(self.player_order) - 1):
            uid = self.player_order[(start + i) % len(self.player_order)]
            if uid in claimers:
                order.append(uid)
        return order

    def resolve_reactions(self) -> Optional[str]:
        if not self.reaction_active:
            return None
            
        claims_by_type: Dict[str, List[str]] = {
            "self-win": [], "win": [], "kong": [], "pong": [], "chi": [], "pass": []
        }
        for uid, claim in self.reaction_claims.items():
            claims_by_type.get(claim["type"], claims_by_type["pass"]).append(uid)
            
        if claims_by_type["self-win"]:
            winner_id = claims_by_type["self-win"][0]
            base_score = self.calculate_score(winner_id)
            is_concealed = len(self.exposed_melds.get(winner_id, [])) == 0
            hand_multiplier = 2 if is_concealed else 1
            final_score = base_score * hand_multiplier * self.score_multiplier
            
            for uid in self.player_order:
                if uid != winner_id:
                    self.scores[uid] = self.scores.get(uid, 0) - final_score
                    self.scores[winner_id] = self.scores.get(winner_id, 0) + final_score
            
            self._end_game(winner_id)
            return "self-win"
            
        if claims_by_type["win"] and self.last_discard:
            winner_id = claims_by_type["win"][0]
            from_uid, _ = self.last_discard
            
            base_score = self.calculate_score(winner_id)
            is_concealed = len(self.exposed_melds.get(winner_id, [])) == 0
            hand_multiplier = 2 if is_concealed else 1
            final_score = base_score * hand_multiplier * self.score_multiplier
            
            self.scores[winner_id] = self.scores.get(winner_id, 0) + final_score
            self.scores[from_uid] = self.scores.get(from_uid, 0) - final_score
            
            self._end_game(winner_id)
            return "win"
            
        if self.last_discard:
            from_uid, discarded_tile = self.last_discard
            for action_type in ["kong", "pong", "chi"]:
                if claims_by_type[action_type]:
                    ordered = self.seating_priority(claims_by_type[action_type], from_uid)
                    winner_id = ordered[0]
                    self.apply_claim(winner_id, action_type, discarded_tile, self.reaction_claims[winner_id].get("tiles"))
                    self.clear_reactions()
                    return action_type
                    
            all_targets = [uid for uid in self.player_order if uid != from_uid]
            if time.time() >= self.reaction_deadline_ts or set(self.reaction_claims.keys()) == set(all_targets):
                self.turn_index = (self.player_order.index(from_uid) + 1) % len(self.player_order)
                self.auto_draw_current()
                self.expects_discard = True
                self.clear_reactions()
                return None
        elif time.time() >= self.reaction_deadline_ts:
            self.expects_discard = True
            self.clear_reactions()
            return None
            
        return None

    def apply_claim(self, user_id: str, action_type: str, tile: str, tiles: Optional[List[str]]) -> None:
        if self.last_discard:
            discarder_id, t = self.last_discard
            pile = self.discard_piles.get(discarder_id, [])
            if pile and pile[-1] == t:
                pile.pop()
        hand = self.hands.get(user_id, [])
        
        if user_id not in self.exposed_melds:
            self.exposed_melds[user_id] = []
            
        if action_type == 'pong':
            for _ in range(2):
                hand.remove(tile)
            hand.sort(key=tile_sort_key)
            self.turn_index = self.player_order.index(user_id)
            self.expects_discard = True
            self.exposed_melds[user_id].append({'type': 'pong', 'tile': tile})
            
        elif action_type == 'kong':
            for _ in range(3):
                hand.remove(tile)
            hand.sort(key=tile_sort_key)
            self.turn_index = self.player_order.index(user_id)
            if self.wall:
                hand.append(self.draw_from_head())
                self.process_bonus_chain(user_id)
            self.expects_discard = True
            self.exposed_melds[user_id].append({'type': 'kong', 'tile': tile})
            
        elif action_type == 'chi':
            need = tiles or []
            for x in need:
                hand.remove(x)
            hand.sort(key=tile_sort_key)
            self.turn_index = self.player_order.index(user_id)
            self.expects_discard = True
            self.exposed_melds[user_id].append({'type': 'chi', 'tiles': sorted([tile] + need, key=tile_sort_key)})

    def clear_reactions(self) -> None:
        self.reaction_active = False
        self.reaction_actions = {}
        self.reaction_claims = {}
        self.last_discard = None

    def _end_game(self, winner_id: str) -> None:
        self.last_winner = winner_id
        self.score_multiplier = self.next_game_multiplier
        self.next_game_multiplier = 1

        self.hands = {}
        self.discard_piles = {}
        self.exposed_melds = {}
        self.ting_flags = {}
        self.ting_pending = {}
        self.last_drawn = {}
        self.last_discard = None
        self.wall = deque()
        self.expects_discard = False
        self.reaction_active = False
        self.reaction_claims = {}

        self.waiting_for_dice = True
        self.dice_roller = winner_id

        self.clear_reactions()

    def serialize_for(self, recipient_id: str, clients: Dict[str, Client]) -> dict:
        player_id_list: List[str]
        
        if self.started:
            # 游戏已开始, "事实来源" 是 player_order
            player_id_list = list(self.player_order)
        else:
            # 游戏未开始, "事实来源" 是所有在房间里的客户端
            # 我们按 user_id 排序以保持显示顺序一致
            player_id_list = sorted(list(clients.keys()))

        # 现在, 旋转这个列表，让接收者 (recipient) 处在索引 0
        if recipient_id in player_id_list:
            idx = player_id_list.index(recipient_id)
        else:
            # 如果接收者不在列表上 (例如，一个刚加入的观战者)
            # 我们尝试将他们放在列表的开头
            if recipient_id in clients:
                player_id_list = [recipient_id] + [pid for pid in player_id_list if pid != recipient_id]
                idx = 0
            else:
                idx = 0 # 兜底
        
        rotated_ids = player_id_list[idx:] + player_id_list[:idx]
        players = []
        
        for i, user_id in enumerate(rotated_ids):
            client = clients.get(user_id)
            if not client:
                # 这种情况不应发生，但为了安全起见跳过
                continue 
            
            # 检查这个玩家是否在“官方”游戏列表中
            is_in_game_order = user_id in self.player_order

            players.append({
                "name": client.name,
                "index": i,
                # 如果游戏未开始，手牌数为 0
                "handCount": len(self.hands.get(user_id, [])) if self.started and is_in_game_order else 0,
                "you": user_id == recipient_id,
                # 轮转逻辑只在游戏开始后适用
                "turn": self.started and is_in_game_order and self.player_order[self.turn_index] == user_id,
                "score": self.scores.get(user_id, 0),
                "bonusTiles": list(self.bonus_piles.get(user_id, [])) if self.started else [],
                "ting": self.ting_flags.get(user_id, False),
                "exposedMelds": list(self.exposed_melds.get(user_id, [])) if self.started else [],
                "online": client.is_online # <-- 关键：实时在线状态
            })
            
        you_hand = self.hands.get(recipient_id, [])
        
        discards_by_player: List[dict] = []
        for i, user_id in enumerate(rotated_ids):
            client = clients.get(user_id)
            discards_by_player.append({
                "index": i,
                "name": client.name if client else f"player{i+1}",
                "tiles": list(self.discard_piles.get(user_id, [])),
            })
            
        your_actions = []
        if self.reaction_active:
            your_actions = self.compute_actions_for(recipient_id)
            
        can_ting = False
        ting_discardables: List[str] = []
        if self.started and self.player_order and \
           self.player_order[self.turn_index] == recipient_id and \
           self.expects_discard and not self.ting_flags.get(recipient_id, False):
            
            hand = list(self.hands.get(recipient_id, []))
            exposed = list(self.exposed_melds.get(recipient_id, []))
            for t in list(dict.fromkeys(hand)):
                trial = list(hand)
                trial.remove(t)
                if len(winning_tiles_for(trial, exposed)) > 0:
                    can_ting = True
                    ting_discardables.append(t)

        dice_roller_info = None
        if self.dice_roller:
            client = clients.get(self.dice_roller)
            if client:
                dice_roller_info = {"name": client.name}

        return {
            "started": self.started,
            "wallCount": len(self.wall),
            "turnIndex": self.turn_index,
            "expectsDiscard": self.expects_discard,
            "reactionActive": self.reaction_active,
            "reactionDeadlineTs": self.reaction_deadline_ts,
            "players": players,
            "yourHand": you_hand,
            "discardsByPlayer": discards_by_player,
            "yourActions": your_actions,
            "canTing": can_ting,
            "yourTingPending": self.ting_pending.get(recipient_id, False),
            "tingDiscardables": ting_discardables if self.ting_pending.get(recipient_id, False) else [],
            "diceValues": self.dice_values,
            "scoreMultiplier": self.score_multiplier,
            "nextGameMultiplier": self.next_game_multiplier,
            "waitingForDice": self.waiting_for_dice,
            "diceRoller": dice_roller_info,
            "gameCount": self.game_count,
        }