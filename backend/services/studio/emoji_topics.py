"""Shared, bounded vocabulary for optional model hints and offline clone captions."""

import re

# The model chooses a concept from context. Glyphs are local assets of the
# renderer, never arbitrary model-provided strings or copied reference text.
TOPICS = {
    "education": "🎓",
    "research": "🔬",
    "technology": "⚙️",
    "music": "🎵",
    "travel": "✈️",
    "food": "🍽️",
    "fitness": "💪",
    "games": "🎮",
    "sports": "🏅",
    "creativity": "🎨",
    "photography": "📷",
    "nature": "🌿",
    "sleep": "😴",
    "celebration": "🎉",
    "surprise": "😮",
    "humor": "😂",
    "affection": "❤️",
    "question": "❓",
    "money": "💰",
    "warning": "⚠️",
    "time": "⏱️",
    "idea": "💡",
    "achievement": "🏆",
    "growth": "📈",
}

# Older drafts have no topic metadata. Prefer abstaining to filling every
# screen. Keep these rules separate from keyword ranking and legacy templates.
_OFFLINE = {
    "education": r"\b(?:learn(?:ing|ed|s)?|stud(?:y|ying|ied|ies)|lessons?|students?|education|scholarships?|university|courses?|curriculum|classroom)\b|学习|教学|教育|课程|学生|大学",
    "research": r"\b(?:research(?:ers?)?|experiments?|science|scientists?|laboratory)\b|研究|实验|科学",
    "technology": r"\b(?:technical|technology|engineering|software|hardware|algorithms?|robotics|automation|computers?|programming)\b|技术|工程师|算法|软件|硬件|编程|机器人",
    "music": r"\b(?:musicians?|music|melody|songs?|guitar|piano|concerts?)\b|音乐|演唱会|旋律|钢琴|吉他",
    "travel": r"\b(?:flights?|travel(?:ing|ling)?|airports?|vacation|tourism)\b|旅行|旅游|航班|机场",
    "food": r"\b(?:cook(?:ing)?|recipes?|breakfast|lunch|dinner|restaurants?)\b|做饭|早餐|午餐|晚餐|餐厅|美食",
    "fitness": r"\b(?:workouts?|gym|fitness|muscles?|weightlifting)\b|健身|肌肉|举重",
    "games": r"\b(?:gaming|gamers?|videogames?|video games?|esports)\b|游戏|电竞",
    "photography": r"\b(?:photos?|photography|cameras?|filming)\b|摄影|相机|拍摄",
    "sleep": r"\b(?:sleep(?:ing)?|asleep|insomnia|bedtime)\b|睡觉|睡眠|失眠",
}
OFFLINE_RULES = tuple(
    (re.compile(pattern, re.IGNORECASE), TOPICS[name])
    for name, pattern in _OFFLINE.items()
)
