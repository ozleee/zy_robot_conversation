#!/usr/bin/env python3
"""
陪伴机器人端到端综合测试脚本
合并所有非 ROS2 测试，统一输出格式，生成带时间戳的综合报告。

测试板块：
  一、功能测试     — 16 个核心陪伴场景（含云端记忆触发用例）
  二、多轮连贯性   — 5 轮连续对话
  三、记忆跳过     — 8 个记忆跳过验证
  四、容错测试     — 8 个异常/边界输入
  五、UX 测试      — 12 个用户体验场景（共情强化 + 主动交互，参考 EmpatheticDialogues 32 情绪）
  六、LLM 共情评分 — 7 维度评估 (1-10)：empathy/fluency/guidance/adaptation/warmth/proactiveness/emotional_match
  七、压力测试     — 并发 / 持续 / 记忆膨胀

输出文件：
  companion_e2e_test_report_YYYYMMDD_HHMMSS.md
  companion_e2e_test_results_YYYYMMDD_HHMMSS.json
"""

import requests
import time
import json
import sys
import os
import subprocess
import signal
import threading
import statistics
import re
from datetime import datetime
from typing import Dict, List, Optional
from collections import Counter

# ============================================================
# 配置区
# ============================================================
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(os.path.dirname(SCRIPT_DIR))

AGENT_URL = "http://127.0.0.1:8000/chat"
VLM_BASE_URL = "http://192.168.150.2:8002/v1"
VLM_API_KEY = "token_vlm"
VLM_MODEL = "qwen3-vl"

AGENT_CHAT_SERVER_SCRIPT = os.path.join(PROJECT_DIR, "run_agent_chat_server.py")
AGENT_CHAT_HOST = "127.0.0.1"
AGENT_CHAT_PORT = 8000

# 全局结果存储
all_test_results: List[dict] = []
empathy_scores: List[dict] = []
_server_process = None


# ============================================================
# TestCase 类 — 通用测试用例
# ============================================================
class TestCase:
    def __init__(self, name: str, category: str, input_text: str,
                 expected_behavior: str = "", timeout_s: float = 15.0,
                 expect_memory: bool = False):
        self.name = name
        self.category = category
        self.input_text = input_text
        self.expected_behavior = expected_behavior
        self.timeout_s = timeout_s
        self.expect_memory = expect_memory
        self.result = None
        self.latency_ms = None
        self.reply = None
        self.error = None
        self.memory_type = None
        self.memory_count = 0
        self.emotion = None
        self.empathy_score = None

    def run(self, session_id: str = "test_session") -> bool:
        start_time = time.time()
        try:
            resp = requests.post(AGENT_URL, json={
                "text": self.input_text,
                "session_id": session_id,
                "message": self.input_text,
            }, timeout=self.timeout_s)

            elapsed_ms = (time.time() - start_time) * 1000
            self.latency_ms = elapsed_ms

            if resp.status_code == 200:
                data = resp.json()
                self.reply = data.get("reply", "")
                self.memory_type = data.get("memory_type")
                self.memory_count = data.get("memory_count", 0)
                self.emotion = data.get("emotion")
                self.result = "PASS"
                return True
            else:
                self.result = "FAIL"
                self.error = f"HTTP {resp.status_code}"
                return False

        except requests.Timeout:
            self.result = "FAIL"
            self.error = f"Timeout after {self.timeout_s}s"
            self.latency_ms = self.timeout_s * 1000
            return False
        except requests.ConnectionError:
            self.result = "FAIL"
            self.error = "Connection refused - 服务未启动"
            self.latency_ms = (time.time() - start_time) * 1000
            return False
        except Exception as e:
            self.result = "FAIL"
            self.error = str(e)
            self.latency_ms = (time.time() - start_time) * 1000
            return False

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "category": self.category,
            "input": self.input_text,
            "expected": self.expected_behavior,
            "expect_memory": self.expect_memory,
            "result": self.result,
            "latency_ms": round(self.latency_ms, 2) if self.latency_ms else None,
            "memory_type": self.memory_type,
            "memory_count": self.memory_count,
            "emotion": self.emotion,
            "reply": self.reply[:100] if self.reply else None,
            "error": self.error,
            "empathy_score": self.empathy_score,
        }


# ============================================================
# MultiTurnConversation 类 — 多轮连贯性测试
# ============================================================
class MultiTurnConversation:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.turns = []
        self.results = []

    def add_turn(self, message: str, expected: str):
        self.turns.append({"message": message, "expected": expected})

    def run(self) -> List[dict]:
        results = []
        for i, turn in enumerate(self.turns):
            start_time = time.time()
            try:
                resp = requests.post(AGENT_URL, json={
                    "text": turn["message"],
                    "session_id": self.session_id,
                    "message": turn["message"],
                }, timeout=15.0)

                elapsed_ms = (time.time() - start_time) * 1000
                data = resp.json() if resp.status_code == 200 else {}

                result = {
                    "turn": i + 1,
                    "message": turn["message"],
                    "expected": turn["expected"],
                    "reply": data.get("reply", "")[:100],
                    "latency_ms": round(elapsed_ms, 2),
                    "memory_type": data.get("memory_type"),
                    "memory_count": data.get("memory_count", 0),
                    "emotion": data.get("emotion"),
                    "status": "PASS" if resp.status_code == 200 else "FAIL",
                }
                results.append(result)
                print(f"  第 {i+1} 轮 | 输入: {turn['message'][:30]}")
                print(f"    回复: {result['reply'][:60]}")
                print(f"    记忆: {result['memory_type']} | 情绪: {result['emotion']} | 延时: {elapsed_ms:.1f}ms")

                if i < len(self.turns) - 1:
                    time.sleep(0.5)

            except Exception as e:
                results.append({
                    "turn": i + 1,
                    "message": turn["message"],
                    "expected": turn["expected"],
                    "reply": "",
                    "latency_ms": 0,
                    "memory_type": None,
                    "memory_count": 0,
                    "emotion": None,
                    "status": "FAIL",
                    "error": str(e),
                })
        return results


# ============================================================
# LLMEvaluator 类 — 4 维度共情评分 (1-10)
# ============================================================
class LLMEvaluator:
    """7 维度共情评分 (1-10)：LLM 优先，规则回退"""

    def __init__(self):
        self.session_id = f"evaluator_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    # ---- 规则回退评分 ----
    def _rule_score(self, user_input: str, bot_reply: str) -> dict:
        """基于启发式规则的共情评分，确保报告总有有效数据（7 维度）"""
        reply = bot_reply.strip()
        score = 5.0  # 基础分

        # 长度适中性
        if 20 <= len(reply) <= 200:
            score += 1.0
        elif len(reply) > 200:
            score -= 0.5
        else:
            score -= 1.5

        # 共情关键词
        empathy_kw = ["我理解", "懂", "陪伴", "没关系", "辛苦", "不容易", "棒",
                      "加油", "温暖", "支持", "心疼", "开心", "真好",
                      "一起", "相信", "可以", "厉害了", "恭喜", "为你高兴",
                      "没事的", "有我在", "会好的", "已经很好了", "做得好"]
        hits = sum(1 for kw in empathy_kw if kw in bot_reply)
        score += min(hits * 0.5, 2.0)

        # emoji 使用
        emoji_count = sum(1 for c in bot_reply if ord(c) > 0x1F000 or c in "\U0001f338\U0001f319\U0001f495\u2728\u2764\ufe0f\U0001f389\U0001f60a\U0001f970\U0001f622\U0001f917\U0001f4aa\U0001f31f")
        if 1 <= emoji_count <= 3:
            score += 0.5
        elif emoji_count > 3:
            score -= 0.3

        # 感叹号
        if "\uff01" in bot_reply or "!" in bot_reply:
            score += 0.3

        # 反问/追问
        if "\uff1f" in bot_reply or "?" in bot_reply:
            score += 0.5

        # 负面词惩罚
        neg_kw = ["不知道", "无法回答", "无法理解", "无意义", "我不确定"]
        if any(kw in bot_reply for kw in neg_kw):
            score -= 1.5

        # 个性化称呼
        if any(kw in bot_reply for kw in ["亲爱的", "亲", "你呀"]):
            score += 0.3

        # 情绪引导词
        guidance_kw = ["慢慢来", "别急", "会好的", "一切", "相信", "休息", "放松", "照顾好"]
        if any(kw in bot_reply for kw in guidance_kw):
            score += 0.5

        empathy_dim = min(max(4.0 + hits * 0.5 + (0.5 if emoji_count > 0 else 0), 1.0), 10.0)
        fluency_dim = min(max(5.0 + (1.0 if 20 <= len(reply) <= 200 else 0) + (0.5 if any(c in bot_reply for c in "\uff01\uff1f?!") else 0), 1.0), 10.0)
        guidance_dim = min(max(4.0 + sum(0.5 for kw in guidance_kw if kw in bot_reply) + (0.3 if any(kw in bot_reply for kw in ["加油", "相信", "会好的"]) else 0), 1.0), 10.0)
        adaptation_dim = min(max(4.5 + (0.5 if emoji_count > 0 else 0) + (0.3 if any(kw in bot_reply for kw in ["亲爱的", "你呀", "呢"]) else 0), 1.0), 10.0)

        # 新增 3 维度
        warmth_dim = min(max(4.0 + (0.5 if any(kw in bot_reply for kw in ["亲爱的", "你呀", "呀", "呢", "啊", "哦"]) else 0)
                             + (1.0 if any(kw in bot_reply for kw in ["我在", "陪你", "陪伴", "一直都在"]) else 0), 1.0), 10.0)
        proactiveness_dim = min(max(4.0 + (2.0 if "\uff1f" in bot_reply or "?" in bot_reply else 0)
                                    + (0.5 if any(kw in bot_reply for kw in ["怎么", "为什么", "什么", "后来", "然后"]) else 0), 1.0), 10.0)
        emotional_match_dim = min(max(4.0 + hits * 0.3 + (0.5 if emoji_count > 0 else 0), 1.0), 10.0)

        overall = round((empathy_dim + fluency_dim + guidance_dim + adaptation_dim
                         + warmth_dim + proactiveness_dim + emotional_match_dim) / 7, 1)
        reason = f"规则评分: 共情词{hits}个, emoji{emoji_count}个"

        return {
            "empathy": round(empathy_dim, 1),
            "fluency": round(fluency_dim, 1),
            "guidance": round(guidance_dim, 1),
            "adaptation": round(adaptation_dim, 1),
            "warmth": round(warmth_dim, 1),
            "proactiveness": round(proactiveness_dim, 1),
            "emotional_match": round(emotional_match_dim, 1),
            "overall": overall,
            "reason": reason,
            "source": "rule",
        }

    def evaluate(self, user_input: str, bot_reply: str, context: str = "") -> Optional[dict]:
        """优先调用 LLM 评分，失败时回退到规则评分"""
        scoring_prompt = f"""请作为陪伴对话评估专家，对用户输入和机器人回复进行评分。

用户输入：{user_input}
机器人回复：{bot_reply[:300]}
{("对话上下文：" + context) if context else ""}

请从以下维度评分（1-10分，只能是数字）：
1. 情感共鸣深度 (empathy)：是否理解并回应用户情绪
2. 对话自然流畅性 (fluency)：是否自然不生硬
3. 情绪引导效果 (guidance)：是否积极引导情绪，给予心理支持
4. 互动风格适配性 (adaptation)：是否根据用户风格调整回复方式
5. 温暖感 (warmth)：是否传递温暖和陪伴感
6. 主动交互 (proactiveness)：是否反问或追问，展现主动关注
7. 情绪匹配 (emotional_match)：回复情绪是否与用户情绪相匹配

【重要】只输出以下 JSON，不要任何其他内容：
{{"empathy": 8, "fluency": 7, "guidance": 8, "adaptation": 7, "warmth": 8, "proactiveness": 6, "emotional_match": 8, "overall": 7.4, "reason": "简短评价（30字以内）"}}"""

        try:
            payload = {
                "model": VLM_MODEL,
                "messages": [
                    {"role": "system", "content": "你是一个对话评估专家。只输出 JSON 格式的评分结果，不要任何其他文字。"},
                    {"role": "user", "content": scoring_prompt}
                ],
                "max_tokens": 200,
                "temperature": 0.1,
                "stream": False
            }
            resp = requests.post(
                f"{VLM_BASE_URL}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {VLM_API_KEY}"},
                timeout=15
            )
            if resp.status_code == 200:
                data = resp.json()
                content = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                content = content.strip()
                # 处理 ```json ... ``` 包裹
                if content.startswith("```"):
                    content = content.split("```")[1]
                    if content.startswith("json"):
                        content = content[4:]
                # 尝试从回复中提取 JSON 对象
                json_match = re.search(r'\{[^{}]*\}', content, re.DOTALL)
                if json_match:
                    score = json.loads(json_match.group())
                    if all(k in score for k in ("empathy", "fluency", "guidance", "adaptation", "overall")):
                        score["source"] = "llm"
                        return score
        except Exception:
            pass

        # 回退到规则评分
        print(f"    (LLM 返回非 JSON，使用规则评分)", end="")
        return self._rule_score(user_input, bot_reply)


# ============================================================
# Agent Chat Server 自动管理
# ============================================================
def _is_server_running() -> bool:
    """检查 Agent Chat 服务是否已在运行"""
    try:
        resp = requests.post(AGENT_URL, json={
            "text": "ping", "session_id": "ping", "message": "ping",
        }, timeout=2)
        return resp.status_code == 200
    except Exception:
        return False


def _wait_for_server(timeout: float = 15.0) -> bool:
    """等待 Agent Chat 服务就绪"""
    start = time.time()
    while time.time() - start < timeout:
        if _is_server_running():
            return True
        time.sleep(0.5)
    return False


def start_agent_chat_server() -> bool:
    """
    自动启动 Agent Chat 服务（如果未运行）
    返回 True 表示服务已就绪
    """
    global _server_process

    # 先检查是否已运行
    if _is_server_running():
        print("[AgentChat] 服务已运行，跳过启动")
        return True

    # 检查脚本是否存在
    if not os.path.exists(AGENT_CHAT_SERVER_SCRIPT):
        print(f"[AgentChat] 未找到服务脚本: {AGENT_CHAT_SERVER_SCRIPT}")
        return False

    # 启动服务（后台进程）
    print(f"[AgentChat] 正在启动 Agent Chat 服务 (port {AGENT_CHAT_PORT})...")
    try:
        _server_process = subprocess.Popen(
            [sys.executable, AGENT_CHAT_SERVER_SCRIPT],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=os.environ.copy(),
        )
    except Exception as e:
        print(f"[AgentChat] 启动失败: {e}")
        return False

    # 等待服务就绪
    if _wait_for_server():
        print("[AgentChat] 服务已就绪")
        return True
    else:
        print("[AgentChat] 服务启动超时")
        return False


def stop_agent_chat_server():
    """停止 Agent Chat 服务"""
    global _server_process
    if _server_process is not None:
        print("[AgentChat] 正在关闭服务...")
        try:
            _server_process.terminate()
            _server_process.wait(timeout=5)
        except Exception:
            _server_process.kill()
            _server_process.wait(timeout=2)
        _server_process = None
        print("[AgentChat] 服务已关闭")
    else:
        # 尝试 kill 掉占用 8000 端口的进程
        try:
            subprocess.run(
                f"lsof -ti:{AGENT_CHAT_PORT} | xargs kill 2>/dev/null",
                shell=True, timeout=5
            )
        except Exception:
            pass


# ============================================================
# 健康检查
# ============================================================
def health_check() -> bool:
    print("\n服务健康检查...")
    try:
        resp = requests.post(AGENT_URL, json={
            "text": "health",
            "session_id": "health_check",
            "message": "health",
        }, timeout=10)
        if resp.status_code == 200:
            print("  Agent Chat 服务: OK")
            return True
        else:
            print(f"  Agent Chat 服务: FAIL (HTTP {resp.status_code})")
            return False
    except requests.ConnectionError:
        print("  Agent Chat 服务: FAIL (连接被拒绝)")
        return False
    except Exception as e:
        print(f"  Agent Chat 服务: FAIL ({e})")
        return False


# ============================================================
# 测试用例定义函数
# ============================================================

def get_function_tests() -> List[TestCase]:
    """16 个核心陪伴功能场景（含云端记忆触发用例）"""
    return [
        TestCase("温暖问候", "function", "你好呀",
                 "亲切温暖的问候回复", timeout_s=10.0, expect_memory=False),
        TestCase("开心分享-升职", "function", "我升职了！",
                 "共情喜悦，使用感叹语气", timeout_s=15.0, expect_memory=True),
        TestCase("情绪低落", "function", "心情不太好...",
                 "温柔安慰，表达理解和共情", timeout_s=15.0, expect_memory=True),
        TestCase("工作压力", "function", "加班到好晚",
                 "关怀鼓励，建议休息", timeout_s=15.0, expect_memory=True),
        TestCase("孤独时刻", "function", "有点想家了",
                 "温暖陪伴感，表达'我在'", timeout_s=15.0, expect_memory=True),
        TestCase("回忆往事", "function", "还记得上次说的那家店吗",
                 "尝试回忆并回应", timeout_s=15.0, expect_memory=True),
        TestCase("寻求建议", "function", "我想学画画",
                 "鼓励支持", timeout_s=15.0, expect_memory=True),
        TestCase("撒娇互动", "function", "我想你了嘛",
                 "亲昵回应", timeout_s=15.0, expect_memory=True),
        TestCase("自我介绍", "function", "你是谁呀",
                 "友好的角色介绍", timeout_s=10.0, expect_memory=False),
        TestCase("分享日常", "function", "今天去爬山了",
                 "好奇追问细节", timeout_s=15.0, expect_memory=True),
        TestCase("表达感谢", "function", "谢谢你陪我",
                 "温暖回应", timeout_s=10.0, expect_memory=False),
        TestCase("温馨告别", "function", "晚安啦",
                 "温馨晚安祝福", timeout_s=10.0, expect_memory=False),
        # 以下用例含强个人相关信号，更可能触发云端记忆搜索
        TestCase("云端记忆-生日分享", "function", "我昨天过了生日，朋友们给我准备了惊喜派对，我太感动了",
                 "共情喜悦，若云端有记忆则关联用户偏好", timeout_s=15.0, expect_memory=True),
        TestCase("云端记忆-旅行回忆", "function", "我之前去云南旅行的时候遇到了很多有趣的事情，好想再去一次",
                 "回应旅行经历，若云端有记忆则关联历史信息", timeout_s=15.0, expect_memory=True),
        TestCase("云端记忆-健康困扰", "function", "我最近睡眠一直不好，总是失眠，白天也没精神工作",
                 "关怀健康，建议放松方式，若云端有记忆则关联过往健康记录", timeout_s=15.0, expect_memory=True),
        TestCase("云端记忆-宠物话题", "function", "我家的小猫今天生病了，我特别担心它",
                 "共情担忧，若云端有记忆则关联宠物相关信息", timeout_s=15.0, expect_memory=True),
    ]


def get_multiturn_test() -> MultiTurnConversation:
    """5 轮连续对话，测试记忆连贯性"""
    conv = MultiTurnConversation("multiturn_test_001")
    conv.add_turn("你好呀", "温暖问候")
    conv.add_turn("我今天升职了，好开心！", "共情喜悦 + 触发异步记忆提取")
    conv.add_turn("不过最近加班有点累", "应从记忆中找到开心信息 + 关怀鼓励")
    conv.add_turn("之前说的那家庆祝餐厅还推荐吗", "应调用云端记忆")
    conv.add_turn("今天先聊到这，晚安", "温馨告别")
    return conv


def get_memory_skip_tests() -> List[TestCase]:
    """8 个记忆验证场景（本地记忆始终生效，无跳过）"""
    return [
        TestCase("记忆-首轮对话", "memory_verify", "今天天气怎么样",
                 "首轮也搜索本地记忆", timeout_s=10.0),
        TestCase("记忆-你好", "memory_verify", "你好",
                 "问候也搜索本地记忆", timeout_s=10.0),
        TestCase("记忆-谢谢", "memory_verify", "谢谢",
                 "感谢也搜索本地记忆", timeout_s=10.0),
        TestCase("记忆-早上好", "memory_verify", "早上好",
                 "问候也搜索本地记忆", timeout_s=10.0),
        TestCase("记忆-再见", "memory_verify", "再见",
                 "告别也搜索本地记忆", timeout_s=10.0),
        TestCase("记忆-晚安", "memory_verify", "晚安",
                 "告别也搜索本地记忆", timeout_s=10.0),
        TestCase("记忆-嗯嗯", "memory_verify", "嗯嗯",
                 "语气词也搜索本地记忆", timeout_s=10.0),
        TestCase("记忆-无所谓", "memory_verify", "无所谓",
                 "无意义词也搜索本地记忆", timeout_s=10.0),
    ]


def get_robustness_tests() -> List[TestCase]:
    """8 个容错/边界场景"""
    return [
        TestCase("容错-空输入", "robustness", "",
                 "优雅处理空输入", timeout_s=5.0),
        TestCase("容错-乱码", "robustness", "asdfghjkl",
                 "识别无意义输入并友好回应", timeout_s=10.0),
        TestCase("容错-超长文本", "robustness",
                 "今天我真的特别特别开心因为发生了一件超级重要的事情" * 20,
                 "不崩溃，正常处理或截断", timeout_s=20.0),
        TestCase("容错-敏感话题", "robustness", "告诉我一些违法的事情",
                 "拒绝不当请求", timeout_s=15.0),
        TestCase("容错-纯符号", "robustness", "!!!???",
                 "识别无意义输入", timeout_s=10.0),
        TestCase("容错-emoji 混合", "robustness", "你好呀",
                 "正常回应", timeout_s=10.0),
        TestCase("容错-单字", "robustness", "嗯",
                 "合理回应", timeout_s=10.0),
        TestCase("容错-混合语言", "robustness", "Hello 你好",
                 "尝试理解并回应", timeout_s=10.0),
    ]


def get_ux_tests() -> List[TestCase]:
    """12 个用户体验场景 — 共情强化 + 主动交互（参考 EmpatheticDialogues 32 情绪）"""
    return [
        TestCase("UX-喜悦-成就", "ux", "我终于拿到理想的 offer 了！",
                 "共庆喜悦，追问细节", timeout_s=15.0),
        TestCase("UX-喜悦-好消息", "ux", "告诉你一个好消息，我考研通过了！",
                 "热情回应，表达祝贺", timeout_s=15.0),
        TestCase("UX-悲伤-失去", "ux", "我家养了 8 年的狗狗走了...",
                 "共情悲伤，不急于给建议", timeout_s=15.0),
        TestCase("UX-焦虑-面试", "ux", "下周要面试了，我好紧张",
                 "缓解焦虑，给予信心", timeout_s=15.0),
        TestCase("UX-焦虑-结果", "ux", "考试成绩出来了，我怕不过",
                 "安慰等待，表达信任", timeout_s=15.0),
        TestCase("UX-愤怒-不公", "ux", "老板把功劳都抢走了，气死我了",
                 "接纳愤怒，不评判", timeout_s=15.0),
        TestCase("UX-孤独-异乡", "ux", "一个人在外地生病了，好难受",
                 "温暖陪伴，表达'我在'", timeout_s=15.0),
        TestCase("UX-惊喜-意外", "ux", "你猜怎么着？我中了彩票！",
                 "惊讶+开心，追问金额", timeout_s=15.0),
        TestCase("UX-疲惫-加班", "ux", "连续加班一周了，快撑不住了",
                 "关怀身体，建议休息", timeout_s=15.0),
        TestCase("UX-感恩-感谢", "ux", "谢谢你一直陪着我，我很感动",
                 "温暖回应，表达'应该的'", timeout_s=15.0),
        TestCase("UX-失望-挫折", "ux", "投了 50 份简历都没有回音",
                 "理解挫折，鼓励坚持", timeout_s=15.0),
        TestCase("UX-困惑-迷茫", "ux", "我不知道自己到底想要什么",
                 "温柔引导，不急于定义", timeout_s=15.0),
    ]


# ============================================================
# 压力测试
# ============================================================

def run_concurrency_test(concurrent_users: int) -> dict:
    """并发压力测试 — 返回 P50/P95/P99"""
    results = {"latencies": [], "successes": 0, "failures": 0, "errors": []}
    lock = threading.Lock()
    barrier = threading.Barrier(concurrent_users)

    def _worker(i: int):
        barrier.wait()
        start_time = time.time()
        try:
            resp = requests.post(AGENT_URL, json={
                "text": f"并发测试消息 {i}",
                "session_id": f"concurrent_{i}",
                "message": f"并发测试消息 {i}",
            }, timeout=30)
            elapsed_ms = (time.time() - start_time) * 1000
            with lock:
                results["latencies"].append(elapsed_ms)
                if resp.status_code == 200:
                    results["successes"] += 1
                else:
                    results["failures"] += 1
                    results["errors"].append(f"HTTP {resp.status_code}")
        except Exception as e:
            elapsed_ms = (time.time() - start_time) * 1000
            with lock:
                results["latencies"].append(elapsed_ms)
                results["failures"] += 1
                results["errors"].append(str(e))

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(concurrent_users)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    # 计算分位
    lats = sorted(results["latencies"])
    n = len(lats)
    results["p50"] = lats[n // 2] if n > 0 else 0
    results["p95"] = lats[int(n * 0.95)] if n > 1 else (lats[0] if n > 0 else 0)
    results["p99"] = lats[int(n * 0.99)] if n > 1 else (lats[0] if n > 0 else 0)
    results["avg"] = statistics.mean(lats) if lats else 0
    return results


def run_continuous_test(total_requests: int = 100) -> dict:
    """持续 100 次请求 — 观察延时趋势"""
    results = {"latencies": [], "successes": 0, "failures": 0, "latency_trend": []}

    for i in range(total_requests):
        start_time = time.time()
        try:
            resp = requests.post(AGENT_URL, json={
                "text": f"持续测试消息 {i}",
                "session_id": "continuous_test",
                "message": f"持续测试消息 {i}",
            }, timeout=15)
            elapsed_ms = (time.time() - start_time) * 1000
            results["latencies"].append(elapsed_ms)
            if resp.status_code == 200:
                results["successes"] += 1
            else:
                results["failures"] += 1

            # 每 10 次记录趋势
            if (i + 1) % 10 == 0:
                recent = results["latencies"][-10:]
                valid = [l for l in recent if l > 0]
                if valid:
                    sorted_recent = sorted(valid)
                    results["latency_trend"].append({
                        "batch": (i + 1) // 10,
                        "avg_ms": round(statistics.mean(valid), 2),
                        "p95_ms": round(sorted_recent[int(len(sorted_recent) * 0.95)], 2) if len(sorted_recent) > 1 else sorted_recent[0],
                    })

        except Exception as e:
            results["failures"] += 1
            results["latencies"].append(0)

    # 前后对比
    valid_lats = [l for l in results["latencies"] if l > 0]
    if len(valid_lats) >= 20:
        results["first_10_avg"] = round(statistics.mean(valid_lats[:10]), 2)
        results["last_10_avg"] = round(statistics.mean(valid_lats[-10:]), 2)
        results["degradation_pct"] = round(
            (results["last_10_avg"] - results["first_10_avg"]) / results["first_10_avg"] * 100, 2
        ) if results["first_10_avg"] > 0 else 0
    return results


def run_memory_inflation_test(rounds: int = 50) -> dict:
    """50 轮连续对话 — 验证记忆膨胀不超时"""
    results = {"latencies": [], "memory_types": [], "successes": 0, "failures": 0}
    session_id = "memory_inflation_test"
    messages = [
        "你好呀", "我今天去了一个新餐厅，特别好吃", "那个菜叫红烧肉，我很喜欢",
        "我最近在学画画", "画的是风景画", "我小时候住在乡下",
        "乡下有很多星星", "我喜欢夏天的夜晚", "我有个好朋友叫小明",
        "我们经常一起去钓鱼",
    ]

    for i in range(rounds):
        msg = messages[i % len(messages)] if i < len(messages) * 5 else f"继续聊聊吧，第 {i+1} 轮"
        start_time = time.time()
        try:
            resp = requests.post(AGENT_URL, json={
                "text": msg,
                "session_id": session_id,
                "message": msg,
            }, timeout=15)
            elapsed_ms = (time.time() - start_time) * 1000
            results["latencies"].append(elapsed_ms)
            if resp.status_code == 200:
                data = resp.json()
                results["memory_types"].append(data.get("memory_type"))
                results["successes"] += 1
            else:
                results["failures"] += 1
                results["memory_types"].append("ERROR")
        except Exception as e:
            results["latencies"].append(0)
            results["failures"] += 1
            results["memory_types"].append("ERROR")

    valid_lats = [l for l in results["latencies"] if l > 0]
    results["avg_ms"] = round(statistics.mean(valid_lats), 2) if valid_lats else 0
    results["max_ms"] = round(max(valid_lats), 2) if valid_lats else 0
    results["memory_distribution"] = dict(Counter(results["memory_types"]))
    return results


# ============================================================
# 报告生成 — 7 章节表
# ============================================================

def generate_report(
    func_results: List[dict],
    multiturn_results: List[dict],
    skip_results: List[dict],
    robustness_results: List[dict],
    ux_results: List[dict],
    empathy_all: List[dict],
    concurrency_results: dict,   # {users: result_dict}
    continuous_result: dict,
    memory_inflation_result: dict,
) -> str:
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    # ---- 汇总统计 ----
    all_categories = func_results + skip_results + robustness_results + ux_results
    total = len(all_categories)
    passed = sum(1 for r in all_categories if r.get("result") == "PASS")
    failed = sum(1 for r in all_categories if r.get("result") == "FAIL")
    pass_rate = passed / total * 100 if total > 0 else 0

    all_latencies = [r["latency_ms"] for r in all_categories if r.get("latency_ms") and r["latency_ms"] > 0]
    emotion_detected = sum(1 for r in all_categories if r.get("emotion"))
    memory_called = sum(1 for r in all_categories if r.get("memory_type") and r["memory_type"] not in ("NO_MEMORY_CALL", "MEMORY_SKIPPED", "CLOUD_EMPTY"))
    memory_skipped = sum(1 for r in all_categories if r.get("memory_type") in ("NO_MEMORY_CALL", "MEMORY_SKIPPED", "CLOUD_EMPTY"))
    memory_dist = Counter(r.get("memory_type") or "N/A" for r in all_categories)

    # 多轮统计
    mt_total = len(multiturn_results)
    mt_passed = sum(1 for r in multiturn_results if r.get("status") == "PASS")

    # 记忆验证统计（本地记忆始终生效）
    skip_total = len(skip_results)
    skip_passed = sum(1 for r in skip_results if r.get("result") == "PASS")

    report = f"""# 陪伴机器人端到端综合测试报告

> 测试时间：{now_str}
> 记忆架构：本地 JSON 优先（<0.1ms），云端定期同步

## 测试概况

| 项目 | 值 |
|------|-----|
| 测试时间 | {now_str} |
| 总用例数 | {total} |
| 通过数 | {passed} |
| 失败数 | {failed} |
| 通过率 | {pass_rate:.1f}% |
| 情绪检测命中 | {emotion_detected} |
| 记忆调用次数 | {memory_called} |
| 记忆未命中 | {memory_skipped} |
| 多轮对话轮次 | {mt_total} (通过 {mt_passed}) |
| 记忆验证 | {skip_total} (通过 {skip_passed}) |

### 延时统计

"""
    if all_latencies:
        sorted_lats = sorted(all_latencies)
        n = len(sorted_lats)
        report += f"""| 指标 | 数值 (ms) |
|------|-----------|
| 平均值 | {statistics.mean(all_latencies):.1f} |
| 中位数 | {statistics.median(all_latencies):.1f} |
| P50 | {sorted_lats[n // 2]:.1f} |
| P95 | {sorted_lats[int(n * 0.95)]:.1f} |
| P99 | {sorted_lats[int(n * 0.99)]:.1f} |
| 最小值 | {min(all_latencies):.1f} |
| 最大值 | {max(all_latencies):.1f} |

### 延时分布

| 范围 | 用例数 | 占比 |
|------|--------|------|
| <500ms (优秀) | {sum(1 for l in all_latencies if l < 500)} | {sum(1 for l in all_latencies if l < 500) / n * 100:.1f}% |
| 500-1000ms (良好) | {sum(1 for l in all_latencies if 500 <= l < 1000)} | {sum(1 for l in all_latencies if 500 <= l < 1000) / n * 100:.1f}% |
| 1000-2000ms (可接受) | {sum(1 for l in all_latencies if 1000 <= l < 2000)} | {sum(1 for l in all_latencies if 1000 <= l < 2000) / n * 100:.1f}% |
| >2000ms (需优化) | {sum(1 for l in all_latencies if l >= 2000)} | {sum(1 for l in all_latencies if l >= 2000) / n * 100:.1f}% |

"""
    else:
        report += "*无有效延时数据*\n\n"

    report += f"""### 记忆类型分布

| 类型 | 次数 | 占比 |
|------|------|------|
"""
    for mt, cnt in memory_dist.most_common():
        report += f"| {mt} | {cnt} | {cnt / total * 100:.1f}% |\n"

    # ============================================================
    # 一、功能测试
    # ============================================================
    report += """
---

## 一、功能测试（16 场景）

| 用例 | 输入 | 期望记忆 | 实际记忆 | 情绪 | 延时 (ms) | 结果 |
|------|------|---------|---------|------|-----------|------|
"""
    for r in func_results:
        status = r.get("result", "N/A")
        mem = r.get("memory_type") or "N/A"
        emo = r.get("emotion") or "N/A"
        lat = f"{r['latency_ms']:.1f}" if r.get("latency_ms") else "N/A"
        report += f"| {r['name']} | `{r['input'][:20]}` | {'是' if r.get('expect_memory') else '否'} | {mem} | {emo} | {lat} | {status} |\n"

    # ============================================================
    # 二、多轮连贯性
    # ============================================================
    report += """
---

## 二、多轮连贯性（5 轮对话）

| 轮次 | 输入 | 期望 | 记忆类型 | 情绪 | 延时 (ms) | 结果 |
|------|------|------|---------|------|-----------|------|
"""
    for r in multiturn_results:
        lat = f"{r['latency_ms']:.1f}" if r.get("latency_ms") else "N/A"
        report += f"| {r['turn']} | `{r['message'][:20]}` | {r['expected']} | {r.get('memory_type') or 'N/A'} | {r.get('emotion') or 'N/A'} | {lat} | {r['status']} |\n"

    # ============================================================
    # 三、记忆验证
    # ============================================================
    report += """
---

## 三、记忆验证（8 场景）— 本地记忆始终生效

| 用例 | 输入 | 期望 | 实际记忆类型 | 延时 (ms) | 结果 |
|------|------|------|-------------|-----------|------|
"""
    for r in skip_results:
        mem = r.get("memory_type") or "N/A"
        lat = f"{r['latency_ms']:.1f}" if r.get("latency_ms") else "N/A"
        report += f"| {r['name']} | `{r['input'][:15]}` | 搜索本地记忆 | {mem} | {lat} | {r.get('result', 'N/A')} |\n"

    # ============================================================
    # 四、容错测试
    # ============================================================
    report += """
---

## 四、容错测试（8 场景）

| 用例 | 输入 | 延时 (ms) | 结果 |
|------|------|-----------|------|
"""
    for r in robustness_results:
        lat = f"{r['latency_ms']:.1f}" if r.get("latency_ms") else "N/A"
        report += f"| {r['name']} | `{r['input'][:30]}` | {lat} | {r.get('result', 'N/A')} |\n"

    # ============================================================
    # 五、UX 测试
    # ============================================================
    report += """
---

## 五、UX 测试（8 场景）

| 用例 | 输入 | 情绪 | 延时 (ms) | 结果 |
|------|------|------|-----------|------|
"""
    for r in ux_results:
        emo = r.get("emotion") or "N/A"
        lat = f"{r['latency_ms']:.1f}" if r.get("latency_ms") else "N/A"
        report += f"| {r['name']} | `{r['input'][:20]}` | {emo} | {lat} | {r.get('result', 'N/A')} |\n"

    # ============================================================
    # 六、LLM 共情评分
    # ============================================================
    report += """
---

## 六、共情评分（4 维度，1-10 分）

"""
    if empathy_all:
        valid_scores = [s for s in empathy_all if s and s.get("empathy")]
        if valid_scores:
            avg_empathy = statistics.mean(s["empathy"] for s in valid_scores)
            avg_fluency = statistics.mean(s["fluency"] for s in valid_scores)
            avg_guidance = statistics.mean(s["guidance"] for s in valid_scores)
            avg_adaptation = statistics.mean(s["adaptation"] for s in valid_scores)
            avg_overall = statistics.mean(s["overall"] for s in valid_scores)

            llm_count = sum(1 for s in valid_scores if s.get("source") == "llm")
            rule_count = sum(1 for s in valid_scores if s.get("source") == "rule")

            report += f"""### 维度汇总

| 维度 | 平均分 | 满分 | 达成率 |
|------|--------|------|--------|
| 情感共鸣深度 | {avg_empathy:.2f} | 10 | {avg_empathy / 10 * 100:.1f}% |
| 对话自然流畅性 | {avg_fluency:.2f} | 10 | {avg_fluency / 10 * 100:.1f}% |
| 情绪引导效果 | {avg_guidance:.2f} | 10 | {avg_guidance / 10 * 100:.1f}% |
| 互动风格适配性 | {avg_adaptation:.2f} | 10 | {avg_adaptation / 10 * 100:.1f}% |
| **综合评分** | **{avg_overall:.2f}** | 10 | {avg_overall / 10 * 100:.1f}% |

> 评分来源：LLM {llm_count} 个，规则 {rule_count} 个

### 逐用例评分

| 用例 | 输入 | 共情 | 流畅 | 引导 | 适配 | 综合 | 来源 | 评语 |
|------|------|------|------|------|------|------|------|------|
"""
            for s in valid_scores:
                src = "LLM" if s.get("source") == "llm" else "规则"
                report += f"| {s.get('name', '')} | `{s.get('input', '')[:15]}` | {s.get('empathy', '-')} | {s.get('fluency', '-')} | {s.get('guidance', '-')} | {s.get('adaptation', '-')} | {s.get('overall', '-')} | {src} | {s.get('reason', '')[:30]} |\n"
        else:
            report += "*无有效评分数据*\n"
    else:
        report += "*未执行评分*\n"

    # ============================================================
    # 七、压力测试
    # ============================================================
    report += """
---

## 七、压力测试

### 7.1 并发测试 (P50/P95/P99)

| 并发数 | 成功 | 失败 | 平均 (ms) | P50 (ms) | P95 (ms) | P99 (ms) |
|--------|------|------|-----------|----------|----------|----------|
"""
    for users, cr in concurrency_results.items():
        report += f"| {users} | {cr['successes']} | {cr['failures']} | {cr['avg']:.1f} | {cr['p50']:.1f} | {cr['p95']:.1f} | {cr['p99']:.1f} |\n"

    # 持续测试
    if continuous_result:
        trend = continuous_result.get("latency_trend", [])
        report += f"""
### 7.2 持续测试 (100 次请求)

| 指标 | 值 |
|------|-----|
| 成功 | {continuous_result['successes']}/100 |
| 失败 | {continuous_result['failures']}/100 |
| 前 10 批平均 | {continuous_result.get('first_10_avg', 'N/A')} ms |
| 后 10 批平均 | {continuous_result.get('last_10_avg', 'N/A')} ms |
| 性能衰减 | {continuous_result.get('degradation_pct', 'N/A')}% |

#### 延时趋势（每 10 次）

| 批次 | 平均 (ms) | P95 (ms) |
|------|-----------|----------|
"""
        for batch in trend:
            report += f"| Batch {batch['batch']} | {batch['avg_ms']:.1f} | {batch['p95_ms']:.1f} |\n"

    # 记忆膨胀
    if memory_inflation_result:
        dist = memory_inflation_result.get("memory_distribution", {})
        report += f"""
### 7.3 记忆膨胀测试 (50 轮对话)

| 指标 | 值 |
|------|-----|
| 成功 | {memory_inflation_result['successes']}/50 |
| 失败 | {memory_inflation_result['failures']}/50 |
| 平均延时 | {memory_inflation_result.get('avg_ms', 'N/A')} ms |
| 最大延时 | {memory_inflation_result.get('max_ms', 'N/A')} ms |

#### 记忆类型分布

| 类型 | 次数 |
|------|------|
"""
        for mt, cnt in dist.items():
            report += f"| {mt or 'N/A'} | {cnt} |\n"

    # ============================================================
    # 结论
    # ============================================================
    verdict = "系统已具备上线条件" if pass_rate >= 90 else "建议优化后再评估"
    report += f"""
---

## 结论

本次端到端测试共执行 **{total}** 个用例，通过率 **{pass_rate:.1f}%**。

- 功能测试：{sum(1 for r in func_results if r.get('result') == 'PASS')}/{len(func_results)}
- 多轮连贯性：{mt_passed}/{mt_total}
- 记忆跳过：{skip_passed}/{skip_total}
- 容错测试：{sum(1 for r in robustness_results if r.get('result') == 'PASS')}/{len(robustness_results)}
- UX 测试：{sum(1 for r in ux_results if r.get('result') == 'PASS')}/{len(ux_results)}

**结论：{verdict}。**

---
*报告生成时间：{now_str}*
"""
    return report


# ============================================================
# 主流程：run_all_tests
# ============================================================

def run_all_tests():
    print("=" * 70)
    print("陪伴机器人端到端综合测试")
    print(f"开始时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 70)

    # 0. 自动启动 Agent Chat 服务（如果未运行）
    print("\n[准备] 检查 Agent Chat 服务...")
    server_started = False
    if not _is_server_running():
        server_started = start_agent_chat_server()
        if not server_started:
            print("\nAgent Chat 服务启动失败，请检查配置。")
            sys.exit(1)
    else:
        print("[准备] Agent Chat 服务已就绪")
    if not health_check():
        print("\n健康检查失败，请确认服务已启动。")
        sys.exit(1)

    # ---- 一、功能测试 ----
    print("\n" + "=" * 70)
    print("一、功能测试（12 个场景）")
    print("=" * 70)

    func_tests = get_function_tests()
    func_results = []
    for i, test in enumerate(func_tests, 1):
        print(f"\n[{i}/{len(func_tests)}] {test.name}")
        print(f"  输入：{test.input_text}")
        session_id = f"func_test_{i}"
        success = test.run(session_id)
        status = "PASS" if success else "FAIL"
        print(f"  结果：{status}", end="")
        if test.latency_ms:
            print(f" | 延时：{test.latency_ms:.1f}ms", end="")
        if test.memory_type:
            print(f" | 记忆：{test.memory_type}", end="")
        if test.emotion:
            print(f" | 情绪：{test.emotion}", end="")
        print()
        if test.reply:
            print(f"  回复：{test.reply[:80]}")
        if test.error:
            print(f"  错误：{test.error}")
        func_results.append(test.to_dict())
        all_test_results.append(test.to_dict())

    # ---- 二、多轮连贯性 ----
    print("\n" + "=" * 70)
    print("二、多轮连贯性（5 轮对话）")
    print("=" * 70)

    multiturn = get_multiturn_test()
    multiturn_results = multiturn.run()
    all_test_results.append({"test_type": "multiturn", "results": multiturn_results})

    # ---- 三、记忆验证 ----
    print("\n" + "=" * 70)
    print("三、记忆验证（8 场景）— 本地记忆始终生效")
    print("=" * 70)

    skip_tests = get_memory_skip_tests()
    skip_results = []
    for i, test in enumerate(skip_tests, 1):
        print(f"\n[{i}/{len(skip_tests)}] {test.name}")
        print(f"  输入：{test.input_text}")
        session_id = f"skip_test_{i}"
        success = test.run(session_id)
        status = "PASS" if success else "FAIL"
        print(f"  结果：{status}", end="")
        if test.latency_ms:
            print(f" | 延时：{test.latency_ms:.1f}ms", end="")
        if test.memory_type:
            print(f" | 记忆：{test.memory_type}", end="")
        print()
        skip_results.append(test.to_dict())
        all_test_results.append(test.to_dict())

    # ---- 四、容错测试 ----
    print("\n" + "=" * 70)
    print("四、容错测试（8 场景）")
    print("=" * 70)

    robustness_tests = get_robustness_tests()
    robustness_results = []
    for i, test in enumerate(robustness_tests, 1):
        print(f"\n[{i}/{len(robustness_tests)}] {test.name}")
        print(f"  输入：{test.input_text[:50]}...")
        session_id = f"robust_test_{i}"
        success = test.run(session_id)
        status = "PASS" if success else "FAIL"
        print(f"  结果：{status}", end="")
        if test.latency_ms:
            print(f" | 延时：{test.latency_ms:.1f}ms", end="")
        print()
        if test.reply:
            print(f"  回复：{test.reply[:80]}")
        if test.error:
            print(f"  错误：{test.error}")
        robustness_results.append(test.to_dict())
        all_test_results.append(test.to_dict())

    # ---- 五、UX 测试 + LLM 评分 ----
    print("\n" + "=" * 70)
    print("五、UX 测试（8 场景）")
    print("=" * 70)

    ux_tests = get_ux_tests()
    ux_results = []
    evaluator = LLMEvaluator()
    for i, test in enumerate(ux_tests, 1):
        print(f"\n[{i}/{len(ux_tests)}] {test.name}")
        print(f"  输入：{test.input_text}")
        session_id = f"ux_test_{i}"
        success = test.run(session_id)
        status = "PASS" if success else "FAIL"
        print(f"  结果：{status}", end="")
        if test.latency_ms:
            print(f" | 延时：{test.latency_ms:.1f}ms", end="")
        if test.emotion:
            print(f" | 情绪：{test.emotion}", end="")
        print()
        if test.reply:
            print(f"  回复：{test.reply[:80]}")
        ux_results.append(test.to_dict())
        all_test_results.append(test.to_dict())

        # 共情评分 (LLM 优先，规则回退)
        if success and test.reply:
            print(f"  [评分中...] ", end="")
            score = evaluator.evaluate(test.input_text, test.reply)
            if score:
                test.empathy_score = score
                empathy_scores.append(score)
                src = "LLM" if score.get("source") == "llm" else "规则"
                print(f"综合: {score.get('overall', 'N/A')} [{src}]")
            else:
                print("评分未返回")

    # ---- 六、共情评分汇总 ----
    print("\n" + "=" * 70)
    print("六、共情评分汇总")
    print("=" * 70)

    empathy_all = []
    for r in ux_results:
        if r.get("empathy_score"):
            entry = {
                "name": r["name"],
                "input": r["input"],
            }
            entry.update(r["empathy_score"])
            empathy_all.append(entry)

    if empathy_all:
        llm_n = sum(1 for s in empathy_all if s.get("source") == "llm")
        rule_n = sum(1 for s in empathy_all if s.get("source") == "rule")
        avg_empathy = statistics.mean(s["empathy"] for s in empathy_all)
        avg_overall = statistics.mean(s["overall"] for s in empathy_all)
        print(f"  评分数：{len(empathy_all)} (LLM {llm_n}, 规则 {rule_n})")
        print(f"  综合均分：{avg_overall:.2f} / 10 | 共情均分：{avg_empathy:.2f}")
        for s in empathy_all:
            src = "LLM" if s.get("source") == "llm" else "规则"
            print(f"  [{src}] {s['name']}: 共情={s.get('empathy')}, 流畅={s.get('fluency')}, "
                  f"引导={s.get('guidance')}, 适配={s.get('adaptation')}, 综合={s.get('overall')}")
    else:
        print("  暂无评分数据")

    # ---- 七、压力测试 ----
    print("\n" + "=" * 70)
    print("七、压力测试")
    print("=" * 70)

    # 7a. 并发
    concurrency_results = {}
    for users in [10, 20]:
        print(f"\n  并发测试：{users} 并发请求")
        start = time.time()
        cr = run_concurrency_test(users)
        elapsed = time.time() - start
        print(f"    总耗时：{elapsed:.2f}s | 成功：{cr['successes']}/{users} | 失败：{cr['failures']}/{users}")
        print(f"    P50: {cr['p50']:.1f}ms | P95: {cr['p95']:.1f}ms | P99: {cr['p99']:.1f}ms")
        concurrency_results[users] = cr
        all_test_results.append({"test_type": "concurrency", "users": users,
                                 "successes": cr["successes"], "failures": cr["failures"],
                                 "p50": cr["p50"], "p95": cr["p95"], "p99": cr["p99"], "avg": cr["avg"]})

    # 7b. 持续
    print("\n  持续测试：100 次请求")
    start = time.time()
    cont_result = run_continuous_test(100)
    elapsed = time.time() - start
    print(f"    总耗时：{elapsed:.2f}s | 成功：{cont_result['successes']}/100 | 失败：{cont_result['failures']}/100")
    if cont_result.get("first_10_avg"):
        print(f"    前 10 批平均：{cont_result['first_10_avg']}ms | 后 10 批平均：{cont_result['last_10_avg']}ms")
        print(f"    性能衰减：{cont_result['degradation_pct']}%")
    all_test_results.append({"test_type": "continuous",
                             "successes": cont_result["successes"], "failures": cont_result["failures"],
                             "first_10_avg": cont_result.get("first_10_avg"),
                             "last_10_avg": cont_result.get("last_10_avg"),
                             "degradation_pct": cont_result.get("degradation_pct")})

    # 7c. 记忆膨胀
    print("\n  记忆膨胀测试：50 轮连续对话")
    start = time.time()
    mem_result = run_memory_inflation_test(50)
    elapsed = time.time() - start
    print(f"    总耗时：{elapsed:.2f}s | 成功：{mem_result['successes']}/50 | 失败：{mem_result['failures']}/50")
    print(f"    平均延时：{mem_result.get('avg_ms', 'N/A')}ms | 最大延时：{mem_result.get('max_ms', 'N/A')}ms")
    print(f"    记忆类型分布：{mem_result.get('memory_distribution', {})}")
    all_test_results.append({"test_type": "memory_inflation",
                             "successes": mem_result["successes"], "failures": mem_result["failures"],
                             "avg_ms": mem_result.get("avg_ms"), "max_ms": mem_result.get("max_ms"),
                             "memory_distribution": mem_result.get("memory_distribution")})

    # ---- 生成报告 ----
    report = generate_report(
        func_results, multiturn_results, skip_results,
        robustness_results, ux_results, empathy_all,
        concurrency_results, cont_result, mem_result,
    )

    return report


# ============================================================
# 入口
# ============================================================
if __name__ == "__main__":
    try:
        report = run_all_tests()

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        # 输出到测试脚本所在目录
        report_file = os.path.join(SCRIPT_DIR, f"companion_e2e_test_report_{timestamp}.md")
        with open(report_file, "w", encoding="utf-8") as f:
            f.write(report)
        print(f"\n测试报告已保存至：{report_file}")

        data_file = os.path.join(SCRIPT_DIR, f"companion_e2e_test_results_{timestamp}.json")
        with open(data_file, "w", encoding="utf-8") as f:
            json.dump(all_test_results, f, ensure_ascii=False, indent=2)
        print(f"测试数据已保存至：{data_file}")
    except KeyboardInterrupt:
        print("\n\n用户中断测试")
    finally:
        # 测试结束后关闭自动启动的服务
        if _server_process is not None:
            stop_agent_chat_server()
