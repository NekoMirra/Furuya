from typing import Final, List, Literal, Optional

import re

from .config_base import ConfigBase, Field

RULE_TYPE_OPTION_DESCRIPTIONS = {
    "group": "群聊聊天流，item_id 填群号或群聊 ID",
    "private": "私聊聊天流，item_id 填用户 ID",
}

VISUAL_MODE_OPTION_DESCRIPTIONS = {
    "auto": "根据模型信息自动选择文本或多模态模式",
    "text": "纯文本模式，不向模型发送视觉输入",
    "multimodal": "多模态模式，会向模型发送视觉输入",
}

OVERSIZED_IMAGE_HANDLE_METHOD_DESCRIPTIONS = {
    "compress": "压缩图片并继续处理",
    "discard": "丢弃超过最大大小的图片组件",
}

REPLY_TRIGGER_MODE_OPTION_DESCRIPTIONS = {
    "frequency": "按照新消息数量决定思考",
    "reply_necessity": "综合新消息数量、内容、过往发言决定思考",
}

REPLY_TRIGGER_MODE_OPTION_LABELS = {
    "frequency": "频率触发",
    "reply_necessity": "必要性触发",
}

EMOTION_TRAIT_OPTION_LABELS = {
    "rational_calm": "理性冷静",
    "neutral": "中性",
    "sentimental": "多愁善感",
}

EMOTION_TRAIT_OPTION_DESCRIPTIONS = {
    "rational_calm": "情绪表达更克制，优先保持客观、清晰和稳定。",
    "neutral": "不追加额外情绪特点描述，完全使用原人格设定。",
    "sentimental": "情绪表达更细腻敏感，更容易被聊天氛围触动。",
}

PERSONALITY_EMOTION_SUFFIXES: Final[dict[str, str]] = {
    "rational_calm": "你整体理性冷静，回应时更偏向客观、克制和清晰判断，少用强烈情绪表达。",
    "neutral": "",
    "sentimental": "你更敏感细腻，容易被聊天氛围触动，会自然表现出一点惆怅、共情或情绪波动，但不要过度煽情。",
}


def build_personality_emotion_suffix(emotion_trait: str) -> str:
    """根据实验性情绪特点档位生成追加到人格后的提示词。"""

    return PERSONALITY_EMOTION_SUFFIXES[emotion_trait]


ATTENTION_DRIFT_LEVEL_OPTION_LABELS = {
    "subtle": "轻微漂移",
    "active": "活跃联想",
    "scattered": "明显发散",
    "wild": "强烈跳跃",
}

ATTENTION_DRIFT_LEVEL_OPTION_DESCRIPTIONS = {
    "subtle": "只在很自然的触发点上轻轻联想一句，整体仍跟随当前话题。",
    "active": "允许更主动地抓有趣支线，但回复仍应保持清楚、短促、可追溯。",
    "scattered": "会更明显地抓支线和突然联想，回复里可以出现可理解的拐弯。",
    "wild": "强实验档位；可以有更强的跳跃、插话和突然联想，但必须能从最近消息找到触发点。",
}

ATTENTION_DRIFT_ANCHOR_OPTION_LABELS = {
    "strict": "严格回钩",
    "balanced": "自然回钩",
    "loose": "宽松关联",
}

ATTENTION_DRIFT_ANCHOR_OPTION_DESCRIPTIONS = {
    "strict": "每次联想后都要快速拉回当前话题，适合技术群或严肃场景。",
    "balanced": "可以短暂支线联想，但通常要让回复和最近消息保持明显关系。",
    "loose": "允许更自由的相关联想，但仍必须能从最近消息找到触发点。",
}

ATTENTION_DRIFT_REACTION_OPTION_LABELS = {
    "reserved": "少量短反应",
    "natural": "自然短反应",
    "lively": "活泼短反应",
}

ATTENTION_DRIFT_REACTION_OPTION_DESCRIPTIONS = {
    "reserved": "短反应很少出现，只在特别好接的话题上使用。",
    "natural": "偶尔先用短句、吐槽或语气词接住话题，再继续回复。",
    "lively": "更容易先用短促反应开头，但不能把回复拆得太碎。",
}

"""
须知：
1. 本文件中记录了所有的配置项
2. 所有新增的class都需要继承自ConfigBase
3. 所有新增的class都应在official_configs.py中的Config类中添加字段
4. 对于新增的字段，若为可选项，则应在其后添加Field()并设置default_factory或default
5. 所有的配置项都应该按照如下方法添加字段说明：
class ExampleConfig(ConfigBase):
    example_field: str
    \"""This is an example field\"""
    - 注释前面增加_warp_标记可以实现配置文件中注释在配置项前面单独一行显示
"""


