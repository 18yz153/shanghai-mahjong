from typing import List, Dict, Tuple

class BaseRules:
    """麻将规则基类，提供接口，GameState 会依赖这个类"""

    def build_wall(self) -> List[str]:
        """生成整副牌墙，含花牌/序列"""
        raise NotImplementedError

    def calculate_score(self, hand: List[str], exposed: List[dict]) -> int:
        """根据手牌和明杠/碰/吃计算分数"""
        raise NotImplementedError

    def is_bonus_tile(self, tile: str) -> bool:
        """判断是否花牌或额外奖励牌"""
        raise NotImplementedError

    def special_patterns(self, hand: List[str], exposed: List[dict]) -> List[str]:
        """返回手牌中特殊牌型名称，如七小对、清一色"""
        return []
