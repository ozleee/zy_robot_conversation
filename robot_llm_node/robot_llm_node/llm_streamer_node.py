# llm_streamer_node.py
# 订阅:  /asr/text   (std_msgs/String)
# 发布:  /tts/text   (std_msgs/String)
# 作用:  ASR文本 -> LLM流式回答 -> 策略切分 -> 段落文本（String）流式发布
# 运行:  source /opt/ros/<distro>/setup.bash
#       python3 llm_streamer_node.py

import re
import time
import threading
from typing import Optional, Callable, Tuple, List, Dict, Any
import json
import os
import base64
import requests
from datetime import datetime
import concurrent.futures
from urllib import request as urllib_request
from urllib import error as urllib_error


import rclpy
from rclpy.node import Node
from std_msgs.msg import String
from sensor_msgs.msg import Image
from cv_bridge import CvBridge
import cv2

# pip install openai>=1.0.0
from openai import OpenAI

# 导入utils模块（解耦后的记忆/共情管理）
from robot_conversation_common.monitor_protocol import build_monitor_event, parse_asr_payload
from robot_conversation_common.utils.emoji import emoji_to_bracket_tag
from robot_llm_node.conversation_profiles import get_conversation_profile
from robot_llm_node.utils.memory import MemoryManager, MemoryType, two_gate_filter, simplify_memory_list, simplify_preference_list
from robot_llm_node.utils.empathy import EmpathyManager
from robot_llm_node.utils.ten_turn_detection import TurnDetector, TurnDetectorConfig

# ----------------------- 可调策略参数 -----------------------
CHAR_BUDGET_DEFAULT = 1000       # 全文上限（含标点）
SEG_MIN_DEFAULT = 2           # 单段最短，避免太碎
SEG_SOFT_DEFAULT = 8           # 软阈值：逗号/分号等可提前切
SEG_MAX_DEFAULT = 25          # 单段最长，过长就强切
TIMEOUT_SOFT_DEFAULT = 0.60     # 秒；无句读时软超时触发
TIMEOUT_HARD_DEFAULT = 1.20     # 秒；硬超时触发
DROP_EMOJI_DEFAULT = True
DEFAULT = "default"


END_PUNCS = "。！？…"
MID_PUNCS = "，、；：;:—"
# 英文标点
END_PUNCS_EN = ".!?"
MID_PUNCS_EN = ",;:"

# ----------------------- 文本清洗 -----------------------
_re_emoji = re.compile(
    "["                     # 简化的 emoji 范围
    "\U0001F300-\U0001F6FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "]+", flags=re.UNICODE
)

WORD_EXTRA_CHARS = "'’-"

HEAD_TOOL_DIRECT_KEYWORDS = (
    "微笑",
    "笑一下",
    "笑一个",
    "眨眼",
    "眨眨眼",
    "张嘴",
    "生气",
    "惊讶",
    "悲伤",
    "复位",
    "回到初始值",
    "回到初始位置",
    "回归初始值",
    "恢复默认",
    "归零",
    "打开gui",
    "打开界面",
)

HEAD_TOOL_FOLLOWUP_KEYWORDS = (
    "再转一点",
    "在转一点",
    "转一点",
    "再来一点",
    "继续转",
    "再往左一点",
    "再往右一点",
)

HEAD_TOOL_TURN_REGEXES = (
    re.compile(r"(左转|右转)\s*\d+\s*度"),
    re.compile(r"(头|脖子).{0,8}(左转|右转|转一点|再转一点|再来一点)"),
)

HEAD_TOOL_NEGATIVE_HINTS = (
    "介绍",
    "解释",
    "翻译",
    "什么意思",
    "怎么说",
    "英文",
    "代码",
    "知识",
)

WEEKDAY_NAME_MAP = {
    "Monday": "星期一",
    "Tuesday": "星期二",
    "Wednesday": "星期三",
    "Thursday": "星期四",
    "Friday": "星期五",
    "Saturday": "星期六",
    "Sunday": "星期日",
}


def _is_word_char(ch: str) -> bool:
    return ch.isalnum() or ch in WORD_EXTRA_CHARS


def _build_current_time_context() -> str:
    """为主模型注入当前系统时间，帮助理解今天/明天等相对时间表达。"""
    now = datetime.now()
    now_text = now.strftime("%Y-%m-%d %H:%M:%S")
    weekday_en = now.strftime("%A")
    weekday = WEEKDAY_NAME_MAP.get(weekday_en, weekday_en)
    return (
        f"当前系统时间：{now_text}，{weekday}。"
        "请基于这个时间理解和回答与日期、时间、今天、明天相关的问题。"
    )


def looks_like_head_tool_command(text: str) -> bool:
    normalized = (text or "").strip().lower()
    if not normalized:
        return False

    if any(hint in normalized for hint in HEAD_TOOL_NEGATIVE_HINTS):
        return False

    if any(keyword in normalized for keyword in HEAD_TOOL_DIRECT_KEYWORDS):
        return True

    if any(keyword in normalized for keyword in HEAD_TOOL_FOLLOWUP_KEYWORDS):
        return True

    return any(pattern.search(normalized) for pattern in HEAD_TOOL_TURN_REGEXES)


def _is_chinese_text(s: str) -> bool:
    """
    判断文本是否主要是中文
    通过检查中文字符的比例来判断
    """
    if not s:
        return False
    
    # 统计中文字符数量（包括中文标点）
    chinese_chars = 0
    total_chars = 0
    
    for char in s:
        # 跳过空白字符
        if char.isspace():
            continue
        total_chars += 1
        # 检查是否是中文字符（包括中文标点）
        if '\u4e00' <= char <= '\u9fff' or char in "。！？，、；：":
            chinese_chars += 1
    
    # 如果没有有效字符，默认返回False
    if total_chars == 0:
        return False
    
    # 如果中文字符占比超过30%，认为是中文文本
    return chinese_chars / total_chars > 0.3

def extract_emoji(s: str) -> list:
    """提取文本中的所有表情符号"""
    return _re_emoji.findall(s)

def normalize_text(s: str, drop_emoji: bool = True) -> Tuple[str, list]:
    """
    标准化文本，返回清理后的文本和提取的表情符号列表
    :param s: 输入文本
    :param drop_emoji: 是否从文本中删除表情符号
    :return: (清理后的文本, 表情符号列表)
    """
    emojis = extract_emoji(s)
    if drop_emoji:
        s = _re_emoji.sub("", s)
    
    # 判断语言类型
    is_chinese = _is_chinese_text(s)
    
    # 如果是中文，将英文标点转中文标点；否则保留英文标点
    if is_chinese:
        s = (s.replace(",", "，").replace(";", "；").replace(":", "：")
               .replace("?", "？").replace("!", "！").replace(".", "。"))
    
    # 将多个连续空白字符压缩为单个空格，但保留开头的空格（可能是单词之间的空格）
    # 只去掉尾部的空白字符
    s = re.sub(r"\s+", " ", s).rstrip()
    return s, emojis

# ----------------------- 流式分段器 -----------------------
class StreamSegmenter:
    def __init__(
        self,
        emit_fn: Callable[[str], None],
        char_budget: int = CHAR_BUDGET_DEFAULT,
        seg_min: int = SEG_MIN_DEFAULT,
        seg_soft: int = SEG_SOFT_DEFAULT,
        seg_max: int = SEG_MAX_DEFAULT,
        timeout_soft: float = TIMEOUT_SOFT_DEFAULT,
        timeout_hard: float = TIMEOUT_HARD_DEFAULT,
        drop_emoji: bool = DROP_EMOJI_DEFAULT
    ):
        self.emit_fn = emit_fn
        self.char_budget = char_budget
        self.seg_min = seg_min
        self.seg_soft = seg_soft
        self.seg_max = seg_max
        self.timeout_soft = timeout_soft
        self.timeout_hard = timeout_hard
        self.drop_emoji = drop_emoji

        self.buf = ""
        self.sent_chars = 0
        self.last_emit_ts = time.monotonic()
        self.last_tail = ""
        self.emoji_buffer = ""  # 累积提取的emoji

    def _is_english_text(self, s: str) -> bool:
        """判断缓冲区中的文本是否主要是英文"""
        if not s:
            return False
        return not _is_chinese_text(s)

    @staticmethod
    def _find_last(s: str, charset: str) -> int:
        idxs = [s.rfind(ch) for ch in charset]
        return max(idxs) if idxs else -1

    @staticmethod
    def _find_word_boundary(s: str, max_pos: int, min_pos: int = 0) -> int:
        """
        查找单词边界（空格或标点），避免在单词中间截断
        :param s: 字符串
        :param max_pos: 最大位置（从这个位置向前查找）
        :param min_pos: 最小位置（不能小于这个位置）
        :return: 找到的单词边界位置，如果没找到则返回 max_pos
        """
        if max_pos >= len(s):
            return len(s)
        if max_pos <= min_pos:
            return max_pos
        
        boundary = max_pos
        
        # 检查 max_pos 位置是否在单词中间（是字母或数字）
        if max_pos < len(s) and _is_word_char(s[max_pos]):
            # 在单词中间，向前查找单词边界（空格或标点）
            for i in range(max_pos - 1, min_pos - 1, -1):
                if s[i].isspace():
                    boundary = i + 1  # 返回空格后的位置
                    break
                # 也检查标点符号
                if s[i] in END_PUNCS + MID_PUNCS:
                    boundary = i + 1  # 返回标点后的位置
                    break
                # 如果遇到非字母数字字符（除了连字符和撇号），也是边界
                if not _is_word_char(s[i]):
                    boundary = i + 1
                    break
            else:
                # 如果没找到边界，但找到了单词开始，返回单词开始的位置（包含整个单词）
                # 向前查找单词开始
                word_start = max_pos
                for i in range(max_pos - 1, min_pos - 1, -1):
                    if _is_word_char(s[i]):
                        word_start = i
                    else:
                        break
                # 如果单词开始位置在 min_pos 之后，返回单词开始位置
                if word_start >= min_pos:
                    boundary = word_start
                else:
                    # 否则返回 min_pos（避免截断太短）
                    boundary = min_pos
        
        # 检查边界位置的下一位是否是字符，如果是则扩展到字符位
        # 但只有当边界前面也是字符时（说明是同一个单词），才扩展
        if boundary > 0 and boundary < len(s):
            # 检查边界前面是否是字符（字母或数字，包括连字符和撇号）
            prev_is_char = _is_word_char(s[boundary - 1])
            
            if prev_is_char:
                # 跳过边界位置的空白字符
                pos = boundary
                while pos < len(s) and s[pos].isspace():
                    pos += 1
                # 如果下一位是字符（字母或数字），说明是同一个单词的延续，扩展到字符位
                if pos < len(s) and _is_word_char(s[pos]):
                    # 找到这个字符所在单词的结束位置
                    word_end = pos
                    while word_end < len(s) and _is_word_char(s[word_end]):
                        word_end += 1
                    # 如果单词结束位置不超过 max_pos，则扩展到单词结束位置
                    if word_end <= max_pos:
                        boundary = word_end
                    else:
                        # 如果单词结束位置超过 max_pos，至少扩展到字符位
                        boundary = pos
        
        return boundary


    @staticmethod
    def _split_by_end(s: str):
        parts, start = [], 0
        for i, ch in enumerate(s):
            if ch in END_PUNCS:
                # 找到下一个非空白字符的位置，将空格包含在当前片段中
                end = i + 1
                while end < len(s) and s[end].isspace():
                    end += 1
                parts.append(s[start:end])
                start = end
        if start < len(s):
            parts.append(s[start:])
        # 只过滤掉完全为空或只包含空格的片段
        return [p for p in parts if p.strip()]

    def _within_budget(self, s: str) -> str:
        remain = max(0, self.char_budget - self.sent_chars)
        if remain <= 0:
            return ""
        if len(s) <= remain:
            return s

        cand = s[:remain]
        last_end = max(cand.rfind(p) for p in END_PUNCS)
        if last_end != -1:
            return cand[:last_end+1]
        last_mid = max(cand.rfind(p) for p in MID_PUNCS)
        if last_mid != -1 and last_mid >= self.seg_min:
            return cand[:last_mid+1]
        # 硬截前，先查找单词边界，避免分割单词
        word_boundary = self._find_word_boundary(s, remain, self.seg_min)
        return s[:word_boundary]

    def _emit_emoji_only(self):
        """处理并发布仅包含emoji的内容"""
        if self.emoji_buffer:
            seg = emoji_to_bracket_tag(self.emoji_buffer)
            if seg:
                self.emit_fn(seg)
                self.sent_chars += len(seg)
                self.last_emit_ts = time.monotonic()
            self.emoji_buffer = ""

    def _emit(self, seg: str):
        # 保留文本中的空格（包括开头和中间的空格），只去掉首尾的连续空白字符
        # 但保留单词之间的单个空格
        original_seg = seg
        seg = seg.strip()  # 去掉首尾空白，保留中间空格
        
        # 如果文本为空但存在emoji，处理emoji
        if not seg:
            if self.emoji_buffer:
                self._emit_emoji_only()
            return
        
        if seg == self.last_tail:
            return
        
        # 如果有累积的emoji，将其与文本拼接，然后生成情绪标签
        if self.emoji_buffer:
            text_with_emoji = seg + self.emoji_buffer
            seg = emoji_to_bracket_tag(text_with_emoji)
            self.emoji_buffer = ""  # 清空emoji缓冲区
        
        self.emit_fn(seg)
        self.sent_chars += len(seg)
        self.last_emit_ts = time.monotonic()
        self.last_tail = seg[-6:]

    def feed(self, delta: str):
        if not delta:
            return
        delta, emojis = normalize_text(delta, self.drop_emoji)
        # 累积提取的表情符号
        if emojis:
            self.emoji_buffer += "".join(emojis)
        delta = self._within_budget(delta)
        if not delta:
            return

        self.buf += delta
        now = time.monotonic()

        # 判断文本语言
        is_english = self._is_english_text(self.buf)
        
        # 根据语言选择标点符号
        if is_english:
            end_puncs = END_PUNCS_EN
            mid_puncs = MID_PUNCS_EN
        else:
            end_puncs = END_PUNCS
            mid_puncs = MID_PUNCS

        # 1) 句末强切
        cut_idx = self._find_last(self.buf, end_puncs)
        if cut_idx != -1:
            head, tail = self.buf[:cut_idx+1], self.buf[cut_idx+1:]
            # 对于英文，直接按标点切分，不检查长度
            if is_english:
                self._emit(head.strip())
            else:
                for seg in self._split_by_end(head):
                    self._emit(seg)
            self.buf = tail
            return

        # 2) 长度与弱切
        if is_english:
            # 对于英文，优先按标点切分，忽略字符长度限制
            # 查找句中标点
            mid_idx = self._find_last(self.buf, mid_puncs)
            if mid_idx != -1:
                # 找到标点就切分，不检查最小长度
                self._emit(self.buf[:mid_idx+1].strip())
                self.buf = self.buf[mid_idx+1:]
                return
            # 如果没有标点，检查超时
            waited = now - self.last_emit_ts
            if waited >= self.timeout_hard:
                # 超时强制切分
                self._emit(self.buf.strip())
                self.buf = ""
            elif waited >= self.timeout_soft:
                # 软超时，如果有空格，在空格处切分
                last_space = self.buf.rfind(' ')
                if last_space != -1:
                    self._emit(self.buf[:last_space+1].strip())
                    self.buf = self.buf[last_space+1:]
        else:
            # 中文保持原有逻辑
            if len(self.buf) >= self.seg_max:
                mid_idx = self._find_last(self.buf[:self.seg_max], mid_puncs)
                if mid_idx != -1 and mid_idx+1 >= self.seg_min:
                    self._emit(self.buf[:mid_idx+1])
                    self.buf = self.buf[mid_idx+1:]
                else:
                    # 硬截前，先查找单词边界，避免分割单词
                    word_boundary = self._find_word_boundary(self.buf, self.seg_max, self.seg_min)
                    self._emit(self.buf[:word_boundary])
                    self.buf = self.buf[word_boundary:]
            elif len(self.buf) >= self.seg_soft:
                mid_idx = self._find_last(self.buf, mid_puncs)
                if mid_idx != -1 and mid_idx+1 >= self.seg_min:
                    self._emit(self.buf[:mid_idx+1])
                    self.buf = self.buf[mid_idx+1:]
            else:
                # 3) 超时切
                waited = now - self.last_emit_ts
                if waited >= self.timeout_hard and len(self.buf) >= self.seg_min:
                    self._emit(self.buf)
                    self.buf = ""
                elif waited >= self.timeout_soft and len(self.buf) >= self.seg_min:
                    mid_idx = self._find_last(self.buf, mid_puncs)
                    if mid_idx != -1 and mid_idx+1 >= self.seg_min:
                        self._emit(self.buf[:mid_idx+1])
                        self.buf = self.buf[mid_idx+1:]

    def flush_final(self):
        if not self.buf:
            # 如果缓冲区为空，但还有emoji，也要处理
            self._emit_emoji_only()
            return
        s = self._within_budget(self.buf)
        if not s:
            self.buf = ""
            # 如果预算已满，但还有emoji，也要处理
            self._emit_emoji_only()
            return
        
        # 判断文本语言
        is_english = self._is_english_text(s)
        
        # 根据语言选择标点符号
        if is_english:
            end_puncs = END_PUNCS_EN
            mid_puncs = MID_PUNCS_EN
        else:
            end_puncs = END_PUNCS
            mid_puncs = MID_PUNCS
        
        if is_english:
            # 对于英文，直接按标点切分，不检查最小长度
            end_idx = self._find_last(s, end_puncs)
            if end_idx != -1:
                self._emit(s[:end_idx+1].strip())
                tail = s[end_idx+1:].strip()
                if tail:
                    self._emit(tail)
            else:
                # 没有句末标点，查找句中标点
                mid_idx = self._find_last(s, mid_puncs)
                if mid_idx != -1:
                    self._emit(s[:mid_idx+1].strip())
                    tail = s[mid_idx+1:].strip()
                    if tail:
                        self._emit(tail)
                else:
                    # 没有标点，直接发布
                    if s.strip():
                        self._emit(s.strip())
        else:
            # 中文保持原有逻辑
            end_idx = self._find_last(s, end_puncs)
            if end_idx != -1 and end_idx+1 >= self.seg_min:
                self._emit(s[:end_idx+1])
                tail = s[end_idx+1:]
                if len(tail) >= self.seg_min:
                    self._emit(tail)
            else:
                mid_idx = self._find_last(s, mid_puncs)
                if mid_idx != -1 and mid_idx+1 >= self.seg_min:
                    self._emit(s[:mid_idx+1])
                    tail = s[mid_idx+1:]
                    if tail:
                        self._emit(tail)
                else:
                    self._emit(s)
        self.buf = ""
        # 最后检查是否还有剩余的emoji
        self._emit_emoji_only()

# ----------------------- ROS2 节点 -----------------------
class LLMStreamerNode(Node):
    """
    /asr/text(String) -> [LLM 流式生成 + 分段策略] -> /tts/text(String)
    """
    def __init__(self):
        super().__init__('llm_streamer_node')

        # ----- 参数（可通过 ros2 param set 配置）-----
        self.declare_parameter('base_url', 'http://192.168.150.2:8002/v1')
        self.declare_parameter('api_key', 'token_vlm')
        self.declare_parameter('model', 'Qwen3.5-9B')
        self.declare_parameter('char_budget', CHAR_BUDGET_DEFAULT)
        self.declare_parameter('seg_min', SEG_MIN_DEFAULT)
        self.declare_parameter('seg_soft', SEG_SOFT_DEFAULT)
        self.declare_parameter('seg_max', SEG_MAX_DEFAULT)
        self.declare_parameter('timeout_soft', TIMEOUT_SOFT_DEFAULT)
        self.declare_parameter('timeout_hard', TIMEOUT_HARD_DEFAULT)
        self.declare_parameter('drop_emoji', DROP_EMOJI_DEFAULT)
        self.declare_parameter('max_tokens', 80)  # 兜底；token≠字数
        self.declare_parameter('conversation_profile', 'zh')
        self.declare_parameter('reject_prompt', '')
        self.declare_parameter('intent_prompt', '')
        self.declare_parameter('self_introduction', '')
        self.declare_parameter('system_prompt', '')
        self.declare_parameter('first_greeting_prompt', '')
        self.declare_parameter('in_topic', '/asr/text')
        self.declare_parameter('out_topic', '/tts/text')
        self.declare_parameter('history', [])
        self.declare_parameter('image_topic', '/camera/image')
        self.declare_parameter('image_save_dir', 'captured_images')
        self.declare_parameter('agent_chat_url', 'http://127.0.0.1:8000/chat')
        self.declare_parameter('agent_timeout_s', 30.0)
        self.declare_parameter('agent_session_id', DEFAULT)
        self.declare_parameter('enable_tool_mode', False)
        self.declare_parameter('enable_memory', True)
        self.declare_parameter('memory_skip_first_turn', True)
        self.declare_parameter('memory_mode', 'local')
        self.declare_parameter('enable_memory_sync', True)
        self.declare_parameter('memory_sync_direction', 'cloud_to_local')
        self.declare_parameter('memory_sync_interval_s', 1800)
        self.declare_parameter('memory_dedup_threshold', 0.75)
        self.declare_parameter('memory_max_local', 500)
        self.declare_parameter('memory_storage_dir', 'local_memory')
        self.declare_parameter('memory_min_score', 0.5)
        self.declare_parameter('memory_score_floor', 0.55)
        self.declare_parameter('memory_min_docs', 2)
        self.declare_parameter('memos_base_url', 'https://memos.memtensor.cn/api/openmem/v1')
        self.declare_parameter('memos_api_key', '')
        self.declare_parameter('memos_user_id', 'memos_user_123')
        # 拒识模型配置（空字符串表示复用主模型配置）
        self.declare_parameter('reject_base_url', '')
        self.declare_parameter('reject_api_key', '')
        self.declare_parameter('reject_model', '')
        # 意图模型配置（空字符串表示复用主模型配置）
        self.declare_parameter('intent_base_url', '')
        self.declare_parameter('intent_api_key', '')
        self.declare_parameter('intent_model', '')
        # 轮次检测与拼接相关参数
        self.declare_parameter('turn_timeout_ms', 2000)
        self.declare_parameter('turn_detection_base_url', 'http://192.168.150.2:8009/v1')
        self.declare_parameter('turn_detection_api_key', 'test')
        self.declare_parameter('turn_detection_model', 'turn-detection')
        # 系统行为配置（硬编码参数化）
        self.declare_parameter('vlm_request_timeout_s', 10.0)
        self.declare_parameter('history_max_turns', 10)
        self.declare_parameter('history_max_context', 3)
        self.declare_parameter('max_saved_images', 5)
        self.declare_parameter('emotion_tags', ['[laugh]', '[angry]', '[sad]', '[crying]', '[fear]', '[surprise]'])
        self.declare_parameter('reject_fixed_reply', '抱歉，我暂时不方便聊这个，换个话题吧')
        self.declare_parameter('reject_max_tokens', 20)
        self.declare_parameter('intent_max_tokens', 20)
        self.declare_parameter('thread_pool_workers', 3)
        self.declare_parameter('memory_cache_ttl', 300)

        # ----- 读取参数 -----
        base_url = self.get_parameter('base_url').get_parameter_value().string_value
        api_key = self.get_parameter('api_key').get_parameter_value().string_value
        self.model = self.get_parameter('model').get_parameter_value().string_value
        self.max_tokens = self.get_parameter('max_tokens').get_parameter_value().integer_value
        self.reject_max_tokens = self.get_parameter('reject_max_tokens').get_parameter_value().integer_value
        self.intent_max_tokens = self.get_parameter('intent_max_tokens').get_parameter_value().integer_value
        self.conversation_profile = self.get_parameter('conversation_profile').get_parameter_value().string_value
        profile_config = get_conversation_profile(self.conversation_profile)
        configured_system_prompt = self.get_parameter('system_prompt').get_parameter_value().string_value
        configured_reject_prompt = self.get_parameter('reject_prompt').get_parameter_value().string_value
        configured_intent_prompt = self.get_parameter('intent_prompt').get_parameter_value().string_value
        configured_self_introduction = self.get_parameter('self_introduction').get_parameter_value().string_value
        configured_first_greeting = self.get_parameter('first_greeting_prompt').get_parameter_value().string_value
        self.system_prompt = configured_system_prompt or profile_config["system_prompt"]
        self.reject_prompt = configured_reject_prompt or profile_config["reject_prompt"]
        self.intent_prompt = configured_intent_prompt or profile_config["intent_prompt"]
        self.self_introduction = configured_self_introduction or profile_config["self_introduction"]
        self.first_greeting_query = configured_first_greeting or profile_config["first_greeting_prompt"]
        self.in_topic = self.get_parameter('in_topic').get_parameter_value().string_value
        self.out_topic = self.get_parameter('out_topic').get_parameter_value().string_value
        self.image_topic = self.get_parameter('image_topic').get_parameter_value().string_value
        self.agent_chat_url = self.get_parameter('agent_chat_url').get_parameter_value().string_value
        self.agent_timeout_s = float(self.get_parameter('agent_timeout_s').value)
        self.agent_session_id = self.get_parameter('agent_session_id').get_parameter_value().string_value or DEFAULT
        self.enable_tool_mode = bool(self.get_parameter('enable_tool_mode').value)
        self.enable_memory = bool(self.get_parameter('enable_memory').value)
        self.memory_skip_first_turn = bool(self.get_parameter('memory_skip_first_turn').value)

        # MemOS 配置：优先环境变量，其次 llm.yaml 参数
        self.memos_base_url = os.environ.get("MEMOS_BASE_URL") or \
            self.get_parameter('memos_base_url').get_parameter_value().string_value
        self.memos_api_key = os.environ.get("MEMOS_API_KEY") or \
            self.get_parameter('memos_api_key').get_parameter_value().string_value
        self.memos_user_id = os.environ.get("MEMOS_USER_ID") or \
            self.get_parameter('memos_user_id').get_parameter_value().string_value
        self.memory_mode = self.get_parameter('memory_mode').get_parameter_value().string_value
        self.enable_memory_sync = bool(self.get_parameter('enable_memory_sync').value)
        self.memory_sync_direction = self.get_parameter('memory_sync_direction').get_parameter_value().string_value
        self.memory_sync_interval_s = int(self.get_parameter('memory_sync_interval_s').value)
        self.memory_dedup_threshold = float(self.get_parameter('memory_dedup_threshold').value)
        self.memory_max_local = int(self.get_parameter('memory_max_local').value)
        self.memory_min_score = float(self.get_parameter('memory_min_score').value)
        self.memory_score_floor = float(self.get_parameter('memory_score_floor').value)
        self.memory_min_docs = int(self.get_parameter('memory_min_docs').value)
        # 本地记忆存储路径（相对路径相对于 robot_llm_node 包目录）
        storage_dir_param = self.get_parameter('memory_storage_dir').get_parameter_value().string_value
        if os.path.isabs(storage_dir_param):
            self.memory_storage_dir = storage_dir_param
        else:
            # __file__ 在 robot_llm_node/robot_llm_node/ 下，需要上退一层到 robot_llm_node/
            pkg_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            self.memory_storage_dir = os.path.join(pkg_dir, storage_dir_param)
        os.makedirs(self.memory_storage_dir, exist_ok=True)

        image_dir_param = self.get_parameter('image_save_dir').get_parameter_value().string_value
        if os.path.isabs(image_dir_param):
            self.image_save_dir = image_dir_param
        else:
            self.image_save_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), image_dir_param)
        os.makedirs(self.image_save_dir, exist_ok=True)

        self.char_budget = int(self.get_parameter('char_budget').value)
        self.seg_min = int(self.get_parameter('seg_min').value)
        self.seg_soft = int(self.get_parameter('seg_soft').value)
        self.seg_max = int(self.get_parameter('seg_max').value)
        self.timeout_soft = float(self.get_parameter('timeout_soft').value)
        self.timeout_hard = float(self.get_parameter('timeout_hard').value)
        self.drop_emoji = bool(self.get_parameter('drop_emoji').value)
        self.turn_timeout_ms = int(self.get_parameter('turn_timeout_ms').value)
        self.turn_detection_base_url = self.get_parameter('turn_detection_base_url').get_parameter_value().string_value
        self.turn_detection_api_key = self.get_parameter('turn_detection_api_key').get_parameter_value().string_value
        self.turn_detection_model = self.get_parameter('turn_detection_model').get_parameter_value().string_value

        # 系统行为配置（从 yaml 读取）
        self.vlm_request_timeout_s = float(self.get_parameter('vlm_request_timeout_s').value)
        self.history_max_turns = int(self.get_parameter('history_max_turns').value)
        self.history_max_context = int(self.get_parameter('history_max_context').value)
        self.max_saved_images = int(self.get_parameter('max_saved_images').value)
        self.emotion_tags = list(self.get_parameter('emotion_tags').value)
        self.reject_fixed_reply = self.get_parameter('reject_fixed_reply').get_parameter_value().string_value
        self.thread_pool_workers = int(self.get_parameter('thread_pool_workers').value)
        self.memory_cache_ttl = int(self.get_parameter('memory_cache_ttl').value)

        self.get_logger().info(
            f"[Config] conversation_profile={self.conversation_profile}, "
            f"enable_tool_mode={self.enable_tool_mode}, agent_chat_url={self.agent_chat_url}"
        )

        # ----- OpenAI 客户端 -----
        self.client = OpenAI(base_url=base_url, api_key=api_key)
        self.client_lock = threading.Lock()


        # ----- 拒识/意图模型独立配置 -----
        reject_base_url = self.get_parameter('reject_base_url').get_parameter_value().string_value
        reject_api_key = self.get_parameter('reject_api_key').get_parameter_value().string_value
        self.reject_model = self.get_parameter('reject_model').get_parameter_value().string_value
        self.reject_client = OpenAI(
            base_url=reject_base_url or base_url,
            api_key=reject_api_key or api_key
        )
        self.get_logger().info(
            f"[Config] reject: url={reject_base_url or base_url}, model={self.reject_model or self.model}"
        )

        intent_base_url = self.get_parameter('intent_base_url').get_parameter_value().string_value
        intent_api_key = self.get_parameter('intent_api_key').get_parameter_value().string_value
        self.intent_model = self.get_parameter('intent_model').get_parameter_value().string_value
        self.intent_client = OpenAI(
            base_url=intent_base_url or base_url,
            api_key=intent_api_key or api_key
        )
        self.get_logger().info(
            f"[Config] intent: url={intent_base_url or base_url}, model={self.intent_model or self.model}"
        )

        # ----- TEN 轮次检测客户端 -----
        # 使用独立的客户端连接到轮次检测服务
        turn_detector_config = TurnDetectorConfig(
            model_name=self.turn_detection_model,
            base_url=self.turn_detection_base_url,
            api_key=self.turn_detection_api_key,
        )
        self.turn_detector = TurnDetector(turn_detector_config)
        self.get_logger().info(
            f"[Config] turn_detection: url={self.turn_detection_base_url}, model={self.turn_detection_model}"
        )

        # ----- 轮次检测拼接状态 -----
        self.pending_text: str = ""
        self.pending_request_id: Optional[str] = None
        self.turn_timer = None

        # ----- 记忆类型追踪（线程安全） -----
        self.current_memory_type: Optional[str] = None
        self._memory_type_lock = threading.Lock()

        # ----- ROS 通信 -----
        self.publisher = self.create_publisher(String, self.out_topic, 10)
        self.pub_partial = self.create_publisher(String, '/vlm/interrupt', 10)
        self.monitor_pub = self.create_publisher(String, '/monitor/events', 50)
        self.subscription = self.create_subscription(String, self.in_topic, self.on_asr_text, 10)
        self.image_subscription = self.create_subscription(Image, self.image_topic, self.on_image, 10)

        # ----- ROS 通信 -----
        self.job_lock = threading.Lock()
        self.job_thread: Optional[threading.Thread] = None
        self.stop_event = threading.Event()

        # 图像缓存
        self.cv_bridge = CvBridge()
        self.image_lock = threading.Lock()
        self.latest_image_b64: Optional[str] = None
        self.latest_image_path: Optional[str] = None
        self.latest_image_timestamp: Optional[float] = None

        # 初始化history
        self.history = [{"role": "system", "content": self.system_prompt}]

        # 初始化user_id
        self.user_id = DEFAULT
        if self.enable_memory:
            self.user_id = self.memos_user_id

        # 初始化记忆管理器（解耦）
        self.memory_manager = MemoryManager(
            user_id=self.user_id,
            api_key=self.memos_api_key,
            base_url=self.memos_base_url,
            memory_mode=self.memory_mode,
            sync_direction=self.memory_sync_direction,
            sync_interval_s=self.memory_sync_interval_s,
            enable_sync=self.enable_memory_sync,
            cache_ttl=self.memory_cache_ttl,
            enable=self.enable_memory,
            max_local_memories=self.memory_max_local,
            dedup_threshold=self.memory_dedup_threshold,
            min_score=self.memory_min_score,
            storage_dir=self.memory_storage_dir,
            skip_first_turn=self.memory_skip_first_turn,
            logger=self.get_logger(),
        )
        # 启动后台记忆同步
        self.memory_manager.start()

        # 初始化共情管理器（解耦）
        self.empathy_manager = EmpathyManager(
            base_system_prompt=self.system_prompt,
        )

        # 存储requestid到speaker_id的映射
        self.requestid_to_speaker = {}  # {requestid: (speaker_id, confidence)}
        self.current_speaker_id = None
        self.current_speaker_confidence = 0.0

        self.get_logger().info(f"LLMStreamerNode ready. Sub: {self.in_topic}, Pub: {self.out_topic}, Model: {self.model}")

    def _get_agent_session_id(self) -> str:
        """预留给后续多人/声纹会话映射，当前固定默认 session。"""
        return self.agent_session_id or DEFAULT

    def _append_history_message(self, role: str, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        self.history.append({"role": role, "content": [{"type": "text", "text": text}]})

    def _publish_monitor_event(self, event_type: str, requestid: Optional[str], **payload) -> None:
        if not requestid:
            return
        self.monitor_pub.publish(
            String(
                data=json.dumps(
                    build_monitor_event(event_type, str(requestid), **payload),
                    ensure_ascii=False,
                )
            )
        )

    def _publish_tts_immediately(self, text: str, requestid: Optional[str] = None):
        """真正往 /tts/text 发消息，不做任何前缀/缓冲逻辑。"""
        msg = String()
        if requestid:
            data = {
                "text": text,
                "requestid": requestid
            }
            msg.data = json.dumps(data, ensure_ascii=False)
        else:
            msg.data = text
        self.publisher.publish(msg)

    def _publish_interrupt(self, requestid: Optional[str] = None) -> None:
        msg = String()
        msg.data = json.dumps(
            {
                "status": "interrupt",
                "requestid": requestid or self.current_request_id,
            },
            ensure_ascii=False,
            indent=2,
        )
        self.pub_partial.publish(msg)

    # ---------- 轮次检测与拼接相关辅助方法 ----------
    def _cancel_turn_timer(self) -> None:
        """取消当前轮次检测定时器（如果存在）。"""
        if self.turn_timer is not None:
            try:
                self.turn_timer.cancel()
            except Exception:
                # 某些 rclpy 版本 Timer 可能不支持 cancel，这里防御性忽略
                pass
            self.turn_timer = None

    def _schedule_turn_timeout(self) -> None:
        """创建/重置 轮次检测超时定时器。"""
        self._cancel_turn_timer()
        timeout_sec = max(self.turn_timeout_ms, 0) / 1000.0
        if timeout_sec <= 0:
            return
        self.turn_timer = self.create_timer(timeout_sec, self._on_turn_timeout)

    def _on_turn_timeout(self) -> None:
        """500ms 内没有新的 ASR 文本到达时触发，将累计文本送入后续流程。"""
        # 单次触发即可，立刻取消定时器
        self._cancel_turn_timer()
        if not self.pending_text:
            return

        text = self.pending_text
        requestid = self.pending_request_id

        # 清理缓存
        self.pending_text = ""
        self.pending_request_id = None

        # 启动 LLM 任务
        self._start_llm_job(text, requestid)

    # ---------- LLM 任务启动公共方法 ----------
    def _start_llm_job(self, user_text: str, requestid: Optional[str]) -> None:
        """封装启动 LLM 任务的逻辑，供 ASR 回调和定时器复用。"""
        if not user_text:
            return

        with self.job_lock:
            # 停掉旧任务
            if self.job_thread and self.job_thread.is_alive():
                self._publish_interrupt(self.current_request_id)
                self.stop_event.set()
                self.job_thread.join(timeout=0.5)

            self.stop_event = threading.Event()
            self.job_thread = threading.Thread(
                target=self._run_llm_job,
                args=(user_text, self.stop_event, requestid),
                daemon=True,
            )
            self.job_thread.start()


    def on_speaker_id(self, msg):
        """接收声纹识别结果"""
        self.current_speaker_id = msg.id
        self.current_speaker_confidence = msg.confidence
        self.get_logger().info(f"Received speaker ID: {msg.id}, confidence: {msg.confidence}")
        
        # 更新user_id用于记忆管理
        if msg.id and msg.id != "unknown":
            self.user_id = msg.id
    
    # 发布一个字符串段
    def publish_segment(self, text: str, requestid: str = None):
        # 检查是否包含情绪标签
        emotion_tags = self.emotion_tags
        has_emotion_tag = any(tag in text for tag in emotion_tags)
        
        if has_emotion_tag:
            self.get_logger().info(f"[TTS] Publishing text with emotion tags (raw): {text}")
        else:
            self.get_logger().debug(f"[TTS] Publishing text (raw, no emotion tags): {text[:50]}...")
        self._publish_tts_immediately(text, requestid)


    def on_image(self, msg: Image):
        """接收来自摄像头的话题，保存图像并转换为模型可用格式"""
        try:
            cv_image = self.cv_bridge.imgmsg_to_cv2(msg, desired_encoding='bgr8')
        except Exception as e:
            self.get_logger().error(f"[VLM] Failed to convert image message: {e}")
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"vlm_{timestamp}.jpg"
        save_path = os.path.join(self.image_save_dir, filename)

        try:
            if not cv2.imwrite(save_path, cv_image):
                self.get_logger().error(f"[VLM] Failed to save image to {save_path}")
                return

            # 仅保留最近保存的图片
            try:
                image_files = [
                    f for f in os.listdir(self.image_save_dir)
                    if f.lower().endswith((".jpg", ".jpeg", ".png"))
                ]
                if len(image_files) > self.max_saved_images:
                    # 按修改时间从新到旧排序
                    image_files.sort(
                        key=lambda f: os.path.getmtime(os.path.join(self.image_save_dir, f)),
                        reverse=True,
                    )
                    # 删除多余的旧图片
                    for old_file in image_files[self.max_saved_images:]:
                        old_path = os.path.join(self.image_save_dir, old_file)
                        try:
                            os.remove(old_path)
                            self.get_logger().debug(f"[VLM] Removed old image: {old_path}")
                        except Exception as e_rm:
                            self.get_logger().warn(f"[VLM] Failed to remove old image {old_path}: {e_rm}")
            except Exception as e_clean:
                self.get_logger().warn(f"[VLM] Failed to clean old images: {e_clean}")

            success, buffer = cv2.imencode('.jpg', cv_image)
            if not success:
                self.get_logger().error("[VLM] Failed to encode image to JPEG")
                return
            image_b64 = base64.b64encode(buffer.tobytes()).decode('utf-8')
        except Exception as e:
            self.get_logger().error(f"[VLM] Error while saving/encoding image: {e}")
            return

        with self.image_lock:
            self.latest_image_b64 = image_b64
            self.latest_image_path = save_path
            self.latest_image_timestamp = time.time()

        self.get_logger().info(f"[VLM] Captured image saved to {save_path}")

    def _build_image_content(self):
        """构造多模态模型需要的图像内容结构"""
        with self.image_lock:
            if not self.latest_image_b64:
                return None, None
            image_b64 = self.latest_image_b64
            image_path = self.latest_image_path
        image_payload = {
            "type": "image_url",
            "image_url": {
                "url": f"data:image/jpeg;base64,{image_b64}",
                "detail": "high"
            }
        }
        return image_payload, image_path

    # 订阅回调：收到ASR文本就启动一次生成任务
    def on_asr_text(self, msg: String):
        user_text = ''
        requestid = ''
        source = 'voice'
        asr_elapsed_ms = None
        # self.get_logger().info(msg.data)
        try:
            data = parse_asr_payload(msg.data)
            user_text = data.get("text", "")
            requestid = data.get("requestid", "")
            source = data.get("source", "voice")
            asr_elapsed_ms = data.get("asr_elapsed_ms")
        except Exception as e:
            self.get_logger().error(f"asr text data解析错误")
        if not user_text:
            return
        self._publish_monitor_event(
            'conversation_input',
            requestid,
            text=user_text,
            source=source,
            asr_elapsed_ms=asr_elapsed_ms,
        )
        # 将当前 ASR 文本与之前未完成的文本拼接后做轮次检测
        # 如果上一次是 unfinished，则 candidate_text = pending + 当前文本
        candidate_text = (self.pending_text or "") + user_text
        self._publish_monitor_event(
            "turn_check",
            requestid,
            input_text=candidate_text,
        )

        turn_state = ""
        try:
            t0 = time.monotonic()
            turn_state = (self.turn_detector.detect(candidate_text) or "").lower()
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            self.get_logger().info(f"[TurnDetector] state: {turn_state}, text: {candidate_text}, cost: {elapsed_ms:.1f}ms")
        except Exception as e:
            self.get_logger().error(f"[TurnDetector] detect error: {e}")
            turn_state = ""

        # unfinished：保留本次输入，继续收音，并设置 500ms 超时
        if "unfinished" in turn_state:
            self._publish_monitor_event(
                "turn_check",
                requestid,
                input_text=candidate_text,
                result="unfinished",
                raw_result=turn_state,
            )
            self.pending_text = candidate_text
            self.pending_request_id = requestid
            self._schedule_turn_timeout()
            return

        # 否则认为当前轮次已完成，清理 pending，并立即进入后续流程
        self._publish_monitor_event(
            "turn_check",
            requestid,
            input_text=candidate_text,
            result="finished",
            raw_result=turn_state,
        )
        self._cancel_turn_timer()
        self.pending_text = ""
        self.pending_request_id = None

        self._start_llm_job(candidate_text, requestid)

    def _extract_text_only_history(self, history):
        """
        从history中提取纯文本内容，过滤掉图片等非文本内容
        用于reject判断，避免图片base64编码导致token超限
        返回格式化的文本字符串
        """
        history_lines = []
        for msg in history:
            role = msg.get("role")
            content = msg.get("content")
            
            # 跳过system消息，只保留user和assistant的对话
            if role == "system":
                continue
            
            text_content = ""
            if isinstance(content, list):
                # 对于列表类型的content，只提取文本部分
                text_items = [
                    item for item in content
                    if item.get("type") == "text"
                ]
                if text_items:
                    # 只保留第一个文本项的内容（通常只有一个文本项）
                    text_content = text_items[0].get("text", "")
            elif isinstance(content, str):
                # 如果content是字符串，直接使用
                text_content = content
            
            if text_content:
                # 格式化：user: xxx 或 assistant: xxx
                history_lines.append(f"{role}: {text_content}")
        
        # 返回格式化的文本，每行一个对话
        return "\n".join(history_lines) if history_lines else ""

    def _build_classifier_input(self, user_text: str) -> str:
        """构造拒识/意图分类器监控输入。"""
        history_text = ""
        if len(self.history) > 1:
            history_text = self._extract_text_only_history(self.history[1:])
        return f"历史:\n{history_text or '(空)'}\n\n当前输入:\n{user_text}"

    def _judge_reject(self, user_text: str) -> str:
        """拒识判断"""
        reject_start_time = time.time()
        reject_category = "recept"
        if len(self.history) > 1:
            text_only_history = self._extract_text_only_history(self.history[1:])
            reject_messages = [{"role": "system", "content": [{"type": "text", "text": self.reject_prompt.format(history=text_only_history)}]}] \
             + [{"role": "user", "content": [{"type": "text", "text": user_text}]}]
        else: 
            # 首轮,没有历史数据
            reject_messages = [{"role": "system", "content": [{"type": "text", "text": self.reject_prompt.format(history="")}]}] \
             + [{"role": "user", "content": [{"type": "text", "text": user_text}]}]
        try:
            reject_response = self.reject_client.chat.completions.create(
                model=self.reject_model,
                messages=reject_messages,
                max_tokens=self.reject_max_tokens,
                temperature=0,
                top_p=1,
                extra_body={
                    "enable_thinking": False,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
            reject_res = json.loads(reject_response.choices[0].message.content)
            reject_category = reject_res.get("category", "")
            reject_time = time.time() - reject_start_time
            self.get_logger().info(f"[LLM] reject response: {reject_res}, cost time: {reject_time:.3f}s")
            # self.get_logger().info(f"[LLM] reject input: {reject_messages}")
        except Exception as e:
            reject_time = time.time() - reject_start_time
            self.get_logger().error(f"[LLM] judge reject error: {e}, cost time: {reject_time:.3f}s")
        return reject_category

    def _judge_intent(self, user_text: str) -> str:
        """意图判断"""
        intent_start_time = time.time()
        intent_category = "other"
        if len(self.history) > 1:
            text_only_history = self._extract_text_only_history(self.history[1:])
            intent_messages = [{"role": "system", "content": [{"type": "text", "text": self.intent_prompt.format(history=text_only_history)}]}] \
             + [{"role": "user", "content": [{"type": "text", "text": user_text}]}]
        else:
            if re.search(self.first_greeting_query, user_text.lower()):
                intent_category = "self_intro_request"
                self.get_logger().info(f"[first round] intent response: {intent_category}")
                return intent_category
            intent_messages = [{"role": "system", "content": [{"type": "text", "text": self.intent_prompt.format(history="")}]}] \
             + [{"role": "user", "content": [{"type": "text", "text": user_text}]}]

        try:
            intent_response = self.intent_client.chat.completions.create(
                model=self.intent_model,
                messages=intent_messages,
                max_tokens=self.intent_max_tokens,
                temperature=0,
                top_p=1,
                extra_body={
                    "enable_thinking": False,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
            intent_res = json.loads(intent_response.choices[0].message.content)
            intent_category = intent_res.get("category", "")
            intent_time = time.time() - intent_start_time
            self.get_logger().info(f"[LLM] intent response: {intent_res}, cost time: {intent_time:.3f}s")
            # self.get_logger().info(f"[LLM] intent input: {intent_messages}")
        except Exception as e:
            intent_time = time.time() - intent_start_time
            self.get_logger().error(f"[LLM] judge intent error: {e}, cost time: {intent_time:.3f}s")
        return intent_category

    def _build_vlm_messages(self, user_text: str, emotion: str = "calm") -> list:
        """构造发送给主模型的完整 messages。"""
        # 构建系统 prompt（带情绪共情增强 + 当前时间注入）
        base_prompt = self.system_prompt + "\n\n" + _build_current_time_context()
        system_prompt = self.empathy_manager.build_prompt(emotion, base_prompt)

        # 构建用户消息
        user_message = [{"type": "text", "text": user_text}]

        # 构建完整的消息历史（带上系统 prompt）
        messages = [{"role": "system", "content": system_prompt}]
        # 添加历史对话（最近 history_max_context 轮，跳过 history[0] 的旧 system prompt）
        for msg in self.history[1:][-self.history_max_context:]:
            messages.append(msg)
        # 避免重复添加用户请求
        messages.pop()
        # 添加当前请求
        messages.append({"role": "user", "content": user_message})
        return messages

    def _run_llm_response(self, user_text: str, stop_event: threading.Event, emotion: str = "calm") -> dict:
        """直接调用 VLM 服务，绕过 Agent Chat 桥接（优化延时 + 共情强化）"""
        session_id = self._get_agent_session_id()
        messages = self._build_vlm_messages(user_text, emotion)

        try:
            with self.client_lock:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    max_tokens=self.max_tokens,
                    temperature= 0.8,
                    top_p=0.9,
                    extra_body={
                        "enable_thinking": False,
                        "chat_template_kwargs": {"enable_thinking": False},
                        "top_k": 20
                    },
                    timeout=self.vlm_request_timeout_s
                )

            if stop_event.is_set():
                self.get_logger().info("[VLM] cancelled before response handling.")
                return {"mode": "chat", "reply": ""}

            reply = response.choices[0].message.content or ""
            if len(reply) > self.char_budget:
                reply = reply[:self.char_budget]

            self.get_logger().info(
                f"[VLM] session_id={session_id}, reply_len={len(reply)}"
            )
            # self.get_logger().info(
            #     f"[VLM] vlm_moudle_input:{messages}"
            # )
            return {"mode": "chat", "reply": reply, "memory_type": self.current_memory_type}
        except Exception as e:
            self.get_logger().error(f"[VLM] request error: {e}")
            # Fallback: 尝试使用 Agent Chat 桥接服务
            try:
                payload = {"message": user_text, "session_id": session_id}
                req = urllib_request.Request(
                    self.agent_chat_url,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib_request.urlopen(req, timeout=self.agent_timeout_s) as response:
                    body = response.read().decode("utf-8")
                data = json.loads(body)
                reply = str(data.get("reply", "") or "")
                if len(reply) > self.char_budget:
                    reply = reply[:self.char_budget]
                return {"mode": "chat", "reply": reply, "memory_type": self.current_memory_type}
            except Exception:
                return {"mode": "chat", "reply": "", "memory_type": self.current_memory_type}

    # 核心流程：流式调用 + 每个requestid一次性发布完整文本
    def _run_llm_job(self, user_text: str, stop_event: threading.Event, requestid: str = None):
        self.get_logger().info(f"[LLM] start for: {user_text[:60]}")
        llm_started_at = time.time()

        # 限制多轮的轮数
        if len(self.history) > self.history_max_turns:
            self.history = [self.history[0]] + self.history[-(self.history_max_turns - 1):]

        # 保存当前requestid用于传递给TTS
        self.current_request_id = requestid

        # 情绪检测（提前执行，用于后续 prompt 增强）
        emotion = self.empathy_manager.detect(user_text)
        # 使用线程池并行执行拒识判断、意图判断和记忆检索（优化延时）
        gate_started_at = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.thread_pool_workers) as executor:
            if looks_like_head_tool_command(user_text):
                reject_category = "recept"
                intent_category = "other"
                memory_str = ""
                reject_intent_elapsed = 0
                reject_input = user_text
                intent_input = user_text
                self.get_logger().info("[Gate] head tool command detected, bypass reject/intent/memory")
            else:
                # 记录各任务启动时间
                reject_start = time.time()
                reject_input = self._build_classifier_input(user_text)
                intent_input = reject_input

                # 精准触发：使用 MemoryManager 的 should_search 判断
                should_search_memory = self.memory_manager.should_search(
                    user_text, len(self.history), "recept", "other"
                )

                # 提交三个并行任务：拒识判断、意图判断、记忆检索（可选）
                reject_future = executor.submit(self._judge_reject, user_text)
                intent_future = executor.submit(self._judge_intent, user_text)
                if should_search_memory:
                    memory_future = executor.submit(self.memory_manager.search, user_text)
                else:
                    memory_future = None

                # 等待拒识和意图判断完成
                reject_category = reject_future.result()
                intent_category = intent_future.result()
                reject_intent_elapsed = (time.time() - reject_start) * 1000

                # 重新判断是否应搜索记忆（基于实际的 reject/intent 结果）
                should_search_memory = self.memory_manager.should_search(
                    user_text, len(self.history), reject_category, intent_category
                )

                # 如果需要通过记忆增强，等待记忆检索完成
                # 优化：记忆检索与拒识/意图判断并行执行，减少总延时
                if should_search_memory:
                    memory_result = memory_future.result()
                    memory_str = memory_result[0] if isinstance(memory_result, tuple) else memory_result
                    # 记忆检索已完成，具体类型在 memory_manager.search 中输出
                else:
                    memory_str = ""
                    # 细化记忆调用类型
                    with self._memory_type_lock:
                        self.current_memory_type = MemoryType.NO_MEMORY_CALL
                    reason = self.memory_manager.skip_reason(
                        len(self.history), user_text, reject_category, intent_category
                    )
                    self.get_logger().info(f"[记忆调用] NO_MEMORY_CALL | 原因={reason}")

        gate_elapsed_ms = (time.time() - gate_started_at) * 1000.0
        self.get_logger().info(
            f"[Gate 延时分解] 总耗时:{gate_elapsed_ms:.1f}ms | "
            f"拒识 + 意图:{reject_intent_elapsed:.1f}ms | "
            f"Gate 瓶颈:{'记忆检索' if gate_elapsed_ms > reject_intent_elapsed + 100 else '拒识/意图'}"
        )
        with self._memory_type_lock:
            mem_type_snapshot = self.current_memory_type
        self._publish_monitor_event(
            "llm_gate_result",
            requestid,
            turn="finished",
            status=reject_category,
            intent=intent_category,
            elapsed_ms=gate_elapsed_ms,
            memory_type=mem_type_snapshot,
            emotion=emotion,
            reject_input=reject_input,
            intent_input=intent_input,
        )
        # 优化：记忆检索已在并行阶段完成，memory_str 已包含检索结果

        tts_text = ""
        agent_mode = "chat"
        should_save_history_to_memory = False
        # 检查拒识结果
        if reject_category != "recept":
            if reject_category == "reject":
                tts_text = self.reject_fixed_reply
                self.get_logger().info("[LLM] Intent detected as reject, using fixed response")
            else:
                self.get_logger().info(f"[LLM] Intent detected as {reject_category}, skip response")
                self._publish_monitor_event(
                    "llm_response",
                    requestid,
                    elapsed_ms=(time.time() - llm_started_at) * 1000.0,
                    text="",
                    skipped=True,
                    status=reject_category,
                    mode=agent_mode,
                )
                return
        elif intent_category == "self_intro_request":
            self.get_logger().info(
                f"[LLM] Intent detected as self_intro_request, full response length={len(self.self_introduction)}"
            )
            tts_text = self.self_introduction
        else:
            self._append_history_message("user", user_text)
            should_save_history_to_memory = True
            if self.enable_memory and memory_str:
                # 优化：记忆检索已在并行阶段完成，直接处理检索结果
                memory_process_start = time.time()

                # 使用 MemoryManager 处理检索结果
                user_prompt, memory_count = self.memory_manager.process_retrieved(
                    memory_str, user_text, min_docs=self.memory_min_docs, score_floor=self.memory_score_floor
                )
                memory_process_elapsed_ms = (time.time() - memory_process_start) * 1000
                self.get_logger().info(
                    f"[延时分析] 记忆处理耗时：{memory_process_elapsed_ms:.1f}ms "
                    f"(解析 + 过滤 + 提取，共{memory_count}条记忆)"
                )
                self.get_logger().info(f"[记忆注入] VLM prompt: {user_prompt[:300]}")
                vlm_messages = self._build_vlm_messages(user_prompt, emotion)
                self._publish_monitor_event(
                    "llm_request_input",
                    requestid,
                    input_text=json.dumps(vlm_messages, ensure_ascii=False, indent=2),
                )

                # VLM 调用开始
                vlm_start = time.time()
                agent_response = self._run_llm_response(user_prompt, stop_event, emotion)
                vlm_elapsed_ms = (time.time() - vlm_start) * 1000
                self.get_logger().info(f"[延时分析] VLM 调用耗时：{vlm_elapsed_ms:.1f}ms")
            else:
                # 无记忆模式
                vlm_messages = self._build_vlm_messages(user_text, emotion)
                self._publish_monitor_event(
                    "llm_request_input",
                    requestid,
                    input_text=json.dumps(vlm_messages, ensure_ascii=False, indent=2),
                )
                vlm_start = time.time()
                agent_response = self._run_llm_response(user_text, stop_event, emotion)
                vlm_elapsed_ms = (time.time() - vlm_start) * 1000
                self.get_logger().info(f"[延时分析] VLM 调用耗时 (无记忆):{vlm_elapsed_ms:.1f}ms")

            agent_mode = str(agent_response.get("mode", "chat") or "chat").strip().lower()
            if agent_mode == "tool" and not self.enable_tool_mode:
                self.get_logger().info(
                    "[Agent] tool mode returned but enable_tool_mode=false, fallback to chat publish"
                )
                agent_mode = "chat"
            tts_text = str(agent_response.get("reply", "") or "")

        if stop_event.is_set():
            self.get_logger().info("[LLM] stopped before publish, skip /tts/text")
            self._publish_monitor_event(
                "llm_response",
                requestid,
                elapsed_ms=(time.time() - llm_started_at) * 1000.0,
                text="",
                skipped=True,
                status="stopped",
                mode=agent_mode,
            )
            return

        tts_text = (tts_text or "").replace("\r\n", " ").replace("\n", " ").strip()
        tts_text = re.sub(r"\s+", " ", tts_text).strip()
        if not tts_text:
            self.get_logger().info("[LLM] empty response, skip /tts/text publish")
            self._publish_monitor_event(
                "llm_response",
                requestid,
                elapsed_ms=(time.time() - llm_started_at) * 1000.0,
                text="",
                skipped=True,
                status="empty",
                mode=agent_mode,
            )
            return

        self._append_history_message("assistant", tts_text)
        if should_save_history_to_memory:
            conv_id = str(int(time.time()))
            self.memory_manager.save_async(conv_id, self.history[:])
        total_elapsed_ms = (time.time() - llm_started_at) * 1000.0
        self.get_logger().info(f"[延时分析] 总耗时：{total_elapsed_ms:.1f}ms")
        with self._memory_type_lock:
            mem_type_snapshot = self.current_memory_type
        self.get_logger().info(f"[记忆类型] {mem_type_snapshot or '未追踪'}")
        self._publish_monitor_event(
            "llm_response",
            requestid,
            elapsed_ms=total_elapsed_ms,
            text=tts_text,
            skipped=False,
            status=reject_category,
            mode=agent_mode,
            memory_type=mem_type_snapshot,
        )

        if reject_category == "recept" and intent_category != "self_intro_request" and agent_mode == "tool":
            self._publish_interrupt(self.current_request_id)
            self.get_logger().info("[Agent] tool mode response recorded in local history, skip /tts/text publish")
            self._publish_monitor_event(
                "tts_publish",
                requestid,
                published=False,
                reason="tool_mode_interrupt",
                text=tts_text,
            )
            return

        # 每个 requestid 只发布一次完整文本
        self.publish_segment(tts_text, self.current_request_id)
        self._publish_monitor_event(
            "tts_publish",
            requestid,
            published=True,
            text=tts_text,
        )
        self.get_logger().info(f"[LLM] publish full text len={len(tts_text)}")
        self.get_logger().info(f"[LLM] complete response: {tts_text}")
        self.get_logger().info(f"[情绪] {emotion}")

        # 异步记忆提取（不阻塞回复）
        if self.enable_memory and tts_text.strip() and user_text.strip():
            print(f"[记忆提取] EXTRACT_ASYNC | 开始从对话中提取新记忆")
            self.memory_manager.extract_async(user_text, tts_text)

        self.get_logger().info("[LLM] done.")



def main():
    rclpy.init()
    node = LLMStreamerNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        # 清理记忆同步线程
        if hasattr(node, 'memory_manager'):
            node.memory_manager.stop()
        # 清理线程
        with node.job_lock:
            if node.job_thread and node.job_thread.is_alive():
                node.stop_event.set()
                node.job_thread.join(timeout=1.0)
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()
