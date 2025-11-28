# rules.py
from __future__ import annotations
from collections import Counter
from typing import Dict, List, Tuple

# Tile definitions
SUITS = ['B', 'C', 'D']  # B=bamboo, C=characters, D=dots
NUMBERS = list(range(1, 10))
WINDS = ['WE', 'WS', 'WW', 'WN']
DRAGONS = ['DR', 'DG', 'DW']
SEASONS = ['F1', 'F2', 'F3', 'F4','F5', 'F6', 'F7', 'F8']  # 春夏秋冬 菊兰梅竹(1..4)

ALL_UNIQUE_TILES: List[str] = [
    *[f"{s}{n}" for s in SUITS for n in NUMBERS],
    *WINDS,
    *DRAGONS,
]

SUIT_ORDER = {s: i for i, s in enumerate(SUITS)}
WIND_ORDER = {w: i for i, w in enumerate(WINDS)}
DRAGON_ORDER = {d: i for i, d in enumerate(DRAGONS)}

def build_wall() -> List[str]:
    tiles: List[str] = []
    for s in SUITS:
        for n in NUMBERS:
            tiles.extend([f"{s}{n}"] * 4)
    for honor in WINDS + DRAGONS:
        tiles.extend([honor] * 4)
    # Flowers/seasons: one each
    for f in SEASONS:
        tiles.append(f)
    # Note: Shuffling is done in GameState or when wall is built
    return tiles

def tile_sort_key(tile: str) -> Tuple[int, int, int]:
    # Return a tuple for sorting tiles consistently: (group, suitIndex/honorGroup, rank)
    # group: 0 for suited, 1 for winds, 2 for dragons
    if len(tile) >= 2 and tile[0] in SUIT_ORDER and tile[1:].isdigit():
        suit = tile[0]
        num = int(tile[1:])
        return (0, SUIT_ORDER[suit], num)
    if tile in WIND_ORDER:
        return (1, 0, WIND_ORDER[tile])
    if tile in DRAGON_ORDER:
        return (2, 0, DRAGON_ORDER[tile])
    if tile in SEASONS:
        return (3, 0, SEASONS.index(tile))
    # unknown falls last
    return (4, 0, 0)

# --- Winning / Tenpai helpers (basic standard hand: 4 melds + 1 pair) ---

def is_honor(tile: str) -> bool:
    return tile in WINDS or tile in DRAGONS

def count_tiles(tiles: List[str]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for t in tiles:
        counts[t] = counts.get(t, 0) + 1
    return counts

def is_bonus_tile(tile: str) -> bool:
    """Check if a tile is a bonus tile."""
    return tile in SEASONS or tile in { 'DR', 'DG', 'DW' }

# ... (Lahat ng iba pang rule functions: can_form_melds, is_seven_pairs, is_pure_suit, 
# is_half_suit, is_all_pongs, can_win_hand, check_standard_hand, 
# can_form_melds_recursive, winning_tiles_for) ...
# (Kinopya mula sa ws.py)

def can_form_melds_recursive(counts: Counter) -> bool:
    """
    【核心】递归回溯函数：
    检查一个 Counter 中的牌是否能拆解成 N 个面子 (刻子或顺子)。
    """
    if not counts:
        return True

    first_tile = sorted(counts.keys())[0]

    # --- 尝试 1：用这张牌组“刻子” (Pong) ---
    if counts[first_tile] >= 3:
        new_counts = counts.copy()
        new_counts[first_tile] -= 3
        if new_counts[first_tile] == 0:
            del new_counts[first_tile]
        
        if can_form_melds_recursive(new_counts):
            return True

    # --- 尝试 2：用这张牌组“顺子” (Chow) ---
    suit = first_tile[0]
    num_str = first_tile[1:]
    
    if suit in 'BCD' and num_str.isdigit():
        num = int(num_str)
        if num <= 7: 
            n1 = f"{suit}{num + 1}"
            n2 = f"{suit}{num + 2}"
            
            if counts[n1] > 0 and counts[n2] > 0:
                new_counts = counts.copy()
                new_counts[first_tile] -= 1
                new_counts[n1] -= 1
                new_counts[n2] -= 1
                
                new_counts = Counter({k: v for k, v in new_counts.items() if v > 0})
                
                if can_form_melds_recursive(new_counts):
                    return True

    return False

def check_standard_hand(tiles: List[str]) -> bool:
    if not tiles:
        return True
    
    if len(tiles) % 3 != 2:
        return False

    counts = Counter(tiles)
    
    for tile, count in counts.items():
        if count >= 2:
            remaining_counts = counts.copy()
            remaining_counts[tile] -= 2
            
            if remaining_counts[tile] == 0:
                del remaining_counts[tile]
            
            if can_form_melds_recursive(remaining_counts):
                return True
                
    return False

def can_win_hand(hand_tiles: List[str], exposed_melds: List[Dict] = None) -> bool:
    exposed = exposed_melds or []
    if is_seven_pairs(hand_tiles, exposed):
        return True # Note: 'raise True' in original code is unusual, changed to 'return True'
        
    fixed_tiles_count = sum(
        len(meld['tiles']) if meld['type']=='chi' else 3 if meld['type']=='pong' else 4
        for meld in exposed
    )

    total_tiles = len(hand_tiles) + fixed_tiles_count
    if total_tiles != 14:
        return False

    return check_standard_hand(hand_tiles)

def winning_tiles_for(hand13: List[str], exposed_melds: List[Dict] = None, all_tiles: List[str] = None) -> List[str]:
    if all_tiles is None:
        all_tiles = ALL_UNIQUE_TILES

    wins = []
    for tile in all_tiles:
        if can_win_hand(hand13 + [tile], exposed_melds):
            wins.append(tile)
    return wins

# (I-paste ang lahat ng iba pang functions tulad ng is_seven_pairs, is_pure_suit, atbp. dito)
# ...
def is_seven_pairs(tiles14: List[str], exposed_melds: List[dict] = None) -> bool:
    if exposed_melds and len(exposed_melds) > 0:
        return False
    core = [t for t in tiles14 if t not in SEASONS]
    if len(core) != 14:
        return False
    counts = Counter(core)
    pairs = 0
    for count in counts.values():
        if count == 2:
            pairs += 1
        elif count == 4:
            pairs += 2
        else:
            return False
    return pairs == 7

def is_pure_suit(tiles: List[str], exposed_melds: List[dict] = None) -> bool:
    meld_tiles = []
    for meld in (exposed_melds or []):
        if meld['type'] == 'pong' or meld['type'] == 'kong':
            meld_tiles.extend([meld['tile']] * (4 if meld['type'] == 'kong' else 3))
        elif meld['type'] == 'chi':
            meld_tiles.extend(meld['tiles'])
    all_tiles = [t for t in tiles + meld_tiles if t not in SEASONS]
    if not all_tiles:
        return False
    first_tile = all_tiles[0]
    if not first_tile[0] in SUITS:
        return False
    suit = first_tile[0]
    for t in all_tiles:
        if not t[0] in SUITS or t[0] != suit:
            return False
    return True

def is_half_suit(tiles: List[str], exposed_melds: List[dict] = None) -> bool:
    meld_tiles = []
    for meld in (exposed_melds or []):
        if meld['type'] == 'pong' or meld['type'] == 'kong':
            meld_tiles.extend([meld['tile']] * (4 if meld['type'] == 'kong' else 3))
        elif meld['type'] == 'chi':
            meld_tiles.extend(meld['tiles'])
    all_tiles = [t for t in tiles + meld_tiles if t not in SEASONS]
    if not all_tiles:
        return False
    suited_tile = next((t for t in all_tiles if t[0] in SUITS), None)
    if not suited_tile:
        return False
    suit = suited_tile[0]
    for t in all_tiles:
        if t[0] in SUITS and t[0] != suit:
            return False
    return True

def is_all_pongs(tiles14: List[str], exposed_melds: List[dict] = None) -> bool:
    core = [t for t in tiles14 if t not in SEASONS]
    exposed = exposed_melds or []
    meld_tiles = []
    for meld in exposed:
        if meld['type'] == 'pong':
            meld_tiles.extend([meld['tile']] * 3)
        elif meld['type'] == 'kong':
            meld_tiles.extend([meld['tile']] * 4)
        elif meld['type'] == 'chi':
            return False
    all_tiles = core + meld_tiles
    if len(all_tiles) != 14:
        return False
    counts = Counter(all_tiles)
    pair_found = False
    for count in counts.values():
        if count == 2:
            if pair_found:
                return False
            pair_found = True
        elif count in [3, 4]:
            continue
        else:
            return False
    return pair_found