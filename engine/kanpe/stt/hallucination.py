"""Drop text that speech models invent on silence or noise.

Whisper learned subtitle credits and video outros from its training data and repeats them when the
input has no speech. Lists cover zh / ja / en, the languages AirVibe targets.
"""

from __future__ import annotations

import re
import unicodedata

# Never real speech in a conversation; matched as substrings after normalisation.
_CREDITS = (
    "subtitlesbytheamaraorgcommunity",
    "closedcaptionsbyredbeemedia",  # seen in the user's own vibe recordings (silence, 2026-12-01)
    "captionsbyredbeemedia",
    "transcriptionbyesoeditor",
    "subtitlesbyesoeditor",
    "untertitelimauftragdeszdf",
    "字幕由amaraorg社区提供",
    "字幕byсоланя",
    "字幕by索兰娅",
    "请不吝点赞订阅转发打赏支持明镜与点点栏目",
    "明镜与点点栏目",
    "优优独播剧场",
    "ご視聴ありがとうございました",
    "チャンネル登録よろしくお願いします",
    "チャンネル登録お願いします",
)

# Short stock phrases: dropped only when the model itself is unsure there was speech.
_FILLERS = {
    "thankyou", "thanksforwatching", "thankyouforwatching", "bye", "you",
    "谢谢观看", "谢谢大家", "谢谢", "感谢观看", "大家好",
    "ありがとうございました", "ありがとうございます", "おやすみなさい", "はい",
}


def normalize(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    return re.sub(r"[\W_]+", "", t)


def is_hallucination(text: str, no_speech_prob: float | None = None, avg_logprob: float | None = None) -> bool:
    norm = normalize(text)
    if not norm:
        return True
    if any(c in norm for c in _CREDITS):
        return True
    unsure = (no_speech_prob or 0.0) > 0.4 or (avg_logprob is not None and avg_logprob < -1.0)
    if norm in _FILLERS and unsure:
        return True
    if (no_speech_prob or 0.0) > 0.6 and (avg_logprob is not None and avg_logprob < -1.0):
        return True
    # the same short unit repeated many times is a decoding loop, not speech
    return bool(re.fullmatch(r"(.{1,4})\1{5,}", norm))
