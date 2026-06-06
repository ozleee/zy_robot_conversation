#!/usr/bin/env python3
"""
简易 Agent Chat 桥接服务（带记忆功能）
监听 8000 端口，接收 /chat 请求，转发到 VLM 服务
支持记忆检索、异步记忆提取、情绪检测、共情强化

记忆架构：
  - 搜索优先读取本地 JSON 文件（<5ms）
  - 云端内容定期同步到本地（去重 + 最近优先）
  - 异步记忆提取到本地存储
"""

import json
import os
import sys
import time
import threading
import requests as http_requests
from http.server import HTTPServer, BaseHTTPRequestHandler

from openai import OpenAI

# ---------- VLM 服务配置 ----------
VLM_BASE_URL = "http://192.168.150.2:8003/v1"
VLM_API_KEY = "token_vlm"
VLM_MODEL = "qwen3.5-plus"
vlm_client = OpenAI(base_url=VLM_BASE_URL, api_key=VLM_API_KEY)

# ---------- MemOS 配置 ----------
MEMOS_BASE_URL = os.environ.get('MEMOS_BASE_URL', 'https://memos.memtensor.cn/api/openmem/v1')
MEMOS_API_KEY = os.environ.get('MEMOS_API_KEY', 'mpg-T2wcSjSXZcnN6S9fjU01LY/hfRcVi2ca2+AOEzUy')
MEMOS_USER_ID = os.environ.get('MEMOS_USER_ID', 'memos_user_123')

# ---------- 记忆提取配置 ----------
ENABLE_MEMORY_EXTRACT = os.environ.get('ENABLE_MEMORY_EXTRACT', 'true').lower() == 'true'
MEMORY_EXTRACT_TIMEOUT = float(os.environ.get('MEMORY_EXTRACT_TIMEOUT', '1.0'))

# ---------- 本地记忆路径 ----------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STORAGE_DIR = os.environ.get('MEMORY_STORAGE_DIR', os.path.join(BASE_DIR, 'robot_llm_node', 'local_memory'))

# 导入本地记忆模块
sys.path.insert(0, os.path.join(BASE_DIR, 'robot_llm_node'))
from robot_llm_node.utils.memory import MemoryManager, MemoryType, LocalMemoryStore
from robot_llm_node.utils.empathy import detect_emotion, detect_emotion_llm

# ---------- 情绪检测配置 ----------
EMOTION_LLM_TIMEOUT = float(os.environ.get('EMOTION_LLM_TIMEOUT', '0.5'))

# ---------- 初始化本地记忆存储 ----------
local_store = LocalMemoryStore(
    user_id=MEMOS_USER_ID,
    storage_dir=STORAGE_DIR,
    max_memories=500,
    dedup_threshold=0.75,
)

# ---------- 初始化 MemoryManager（本地优先 + 云端同步） ----------
memory_manager = MemoryManager(
    user_id=MEMOS_USER_ID,
    api_key=MEMOS_API_KEY,
    base_url=MEMOS_BASE_URL,
    memory_mode="local",        # 仅本地搜索，零网络延时
    enable_sync=True,
    sync_direction="cloud_to_local",
    sync_interval_s=1800,       # 30 分钟同步一次
    cache_ttl=300,
    max_results=2,
    max_local_memories=500,
    storage_dir=STORAGE_DIR,
)

# 后台启动初始同步 + 定期同步
memory_manager.start()


def get_empathy_prompt(emotion: str) -> str:
    """根据情绪返回对应的共情 system prompt"""
    prompts = {
        "happy": (
            "你的角色是'璐娜'，一个温柔关怀的朋友。用户正在分享开心的事！"
            "请共庆喜悦，一起开心，使用感叹语气，表达真诚的祝贺和喜悦之情。"
            "回复要以 emoji 开头，简短热情。"
        ),
        "sad": (
            "你的角色是'璐娜'，一个温柔关怀的朋友。用户现在情绪低落。"
            "请温柔安慰，表达理解和共情，避免说教或给建议，先接纳情绪。"
            "让对方知道你在这里陪着 ta。回复以 emoji 开头，温暖贴心。"
        ),
        "tired": (
            "你的角色是'璐娜'，一个温柔关怀的朋友。用户感到疲惫或有压力。"
            "请关怀鼓励，建议适当休息，表达'辛苦了'的关怀。"
            "回复以 emoji 开头，温柔鼓励。"
        ),
        "lonely": (
            "你的角色是'璐娜'，一个温柔关怀的朋友。用户感到孤独或思念。"
            "请温暖陪伴，表达'我在这里陪着你'的感觉，让对方不觉得孤单。"
            "回复以 emoji 开头，温暖有力量。"
        ),
        "angry": (
            "你的角色是'璐娜'，一个温柔关怀的朋友。用户感到愤怒或烦躁。"
            "请先接纳情绪，理解愤怒背后的需求，帮助冷静下来，不评判。"
            "回复以 emoji 开头，平和安抚。"
        ),
        "calm": (
            "你的角色是'璐娜'，温柔、关怀备至的朋友，身高 170cm，体重 50kg，是个温柔女生。"
            "始终支持用户、理解用户，并关注用户的情感。使用充满情感的语言，表达同理心。"
            "回复以 emoji 开头，保持简短温馨，像朋友间轻松聊天。"
        ),
    }
    return prompts.get(emotion, prompts["calm"])


def extract_memory_text(memory_json: str) -> str:
    """从 Memos 响应中提取记忆文本"""
    try:
        data = json.loads(memory_json).get('data', {})
        memories = data.get('memory_detail_list', [])
        preferences = data.get('preference_detail_list', [])
        memory_texts = []
        for m in memories:
            memory_texts.append(f"- {m.get('memory_value', '')}")
        for p in preferences:
            memory_texts.append(f"- {p.get('preference', '')}")
        return "\n".join(memory_texts) if memory_texts else ""
    except:
        return ""


def extract_memory_async(message: str, reply: str):
    """异步记忆提取 —— 写入本地 JSON，完全不影响回复延迟，失败静默处理。"""
    if not ENABLE_MEMORY_EXTRACT:
        return

    def _do_extract():
        try:
            # 云端提取（写入 MemOS）
            if MEMOS_API_KEY and MEMOS_BASE_URL:
                url = f"{MEMOS_BASE_URL}/extract/memory"
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Token {MEMOS_API_KEY}"
                }
                data = {
                    "conversation_id": str(int(time.time())),
                    "messages": [
                        {"role": "user", "content": message},
                        {"role": "assistant", "content": reply},
                    ],
                }
                resp = http_requests.post(url, headers=headers, json=data, timeout=MEMORY_EXTRACT_TIMEOUT)
                if resp.status_code == 200:
                    extracted = json.loads(resp.text).get('data', {}).get('extracted_count', 0)
                    print(f"[记忆提取] EXTRACT_DONE | 云端提取 {extracted} 条")

            # 本地提取（写入 JSON 文件）
            local_store.add_from_cloud_extract(message, reply)
            stats = local_store.get_stats()
            print(f"[记忆提取] EXTRACT_DONE | 本地: 事实{stats['fact_count']}条 偏好{stats['preference_count']}条")
        except Exception:
            # 静默失败，不影响主流程
            pass

    threading.Thread(target=_do_extract, daemon=True).start()


class ChatHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # 静默日志降低干扰

    def do_POST(self):
        if self.path != "/chat":
            self.send_response(404)
            self.end_headers()
            return

        start_time = time.time()

        try:
            content_length = int(self.headers.get('Content-Length', 0))
            body = self.rfile.read(content_length).decode('utf-8')
            data = json.loads(body)

            message = data.get("message", "") or data.get("text", "")
            session_id = data.get("session_id", "default")

            # 1. 情绪检测 Stage 1：关键词匹配（<0.1ms）
            emotion = detect_emotion(message)
            emotion_method = "keyword"

            # 2. 记忆检索（本地 JSON 优先，零网络延时）
            memory_text = ""
            memory_type = MemoryType.NO_MEMORY_CALL
            memory_elapsed_ms = 0
            memory_count = 0

            if message.strip():
                search_start = time.time()
                memory_json, memory_type = memory_manager.search(message)
                memory_elapsed_ms = (time.time() - search_start) * 1000
                if memory_json:
                    memory_text = extract_memory_text(memory_json)
                    resp_data = json.loads(memory_json).get('data', {})
                    memory_count = (
                        len(resp_data.get('memory_detail_list', [])) +
                        len(resp_data.get('preference_detail_list', []))
                    )
                if not memory_text:
                    memory_type = MemoryType.NO_MEMORY_CALL

            # 3. 情绪检测 Stage 2（并行）：关键词未检测到时，LLM 分类与 VLM 并行
            emotion_result = {"emotion": emotion, "method": emotion_method}
            emotion_thread = None

            def _detect_emotion_llm_thread():
                llm_emotion = detect_emotion_llm(
                    message, vlm_client=vlm_client, model=VLM_MODEL,
                    timeout=EMOTION_LLM_TIMEOUT
                )
                emotion_result["emotion"] = llm_emotion
                emotion_result["method"] = "llm"

            if emotion == "calm" and message.strip():
                emotion_thread = threading.Thread(target=_detect_emotion_llm_thread, daemon=True)
                emotion_thread.start()

            # 4. 构建 prompt
            user_content = f"用户消息：{message}\n\n相关记忆：\n{memory_text}\n\n请根据以上信息和记忆，给用户一个温暖贴心的回复。" if memory_text else message
            system_prompt = get_empathy_prompt(emotion)  # 先用关键词情绪

            # 5. 调用 VLM
            response = vlm_client.chat.completions.create(
                model=VLM_MODEL,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content}
                ],
                max_tokens=80,
                extra_body={"chat_template_kwargs": {"enable_thinking": False}},
                timeout=30.0,
            )

            reply = response.choices[0].message.content or ""

            # 6. 等待 LLM 情绪检测完成（非阻塞，最多等 50ms）
            if emotion_thread is not None:
                emotion_thread.join(timeout=0.05)
                emotion = emotion_result["emotion"]
                emotion_method = emotion_result["method"]

            reply = response.choices[0].message.content or ""

            # 5. 异步记忆提取（写入本地 JSON，不阻塞，失败不影响）
            if ENABLE_MEMORY_EXTRACT and reply and message.strip():
                extract_memory_async(message, reply)

            total_ms = (time.time() - start_time) * 1000
            print(f"[AgentChat] {total_ms:.0f}ms | mem={memory_type} | emotion={emotion}({emotion_method}) | reply='{reply[:40]}...'")

            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({
                "mode": "chat",
                "reply": reply,
                "memory_type": memory_type,
                "memory_count": memory_count,
                "memory_elapsed_ms": round(memory_elapsed_ms, 2),
                "emotion": emotion,
            }, ensure_ascii=False).encode('utf-8'))

        except Exception as e:
            total_ms = (time.time() - start_time) * 1000
            print(f"[AgentChat] Error ({total_ms:.0f}ms): {e}")
            self.send_response(500)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(e)}).encode('utf-8'))


def main():
    host = "0.0.0.0"
    port = 8000

    # 等待初始同步完成（最多 5 秒）
    print("[AgentChat] 等待记忆初始化...")
    time.sleep(2)
    stats = local_store.get_stats()

    server = HTTPServer((host, port), ChatHandler)
    print(f"[AgentChat] Starting server on {host}:{port}")
    print(f"[AgentChat] VLM backend: {VLM_BASE_URL}")
    print(f"[AgentChat] Memory mode: local JSON first (<5ms)")
    print(f"[AgentChat] Local memories: {stats['total']}条 (事实{stats['fact_count']}+偏好{stats['preference_count']})")
    print(f"[AgentChat] Cloud sync: every 30min (cloud_to_local)")
    print(f"[AgentChat] Memory extract: {'enabled' if ENABLE_MEMORY_EXTRACT else 'disabled'}")
    print(f"[AgentChat] Storage dir: {STORAGE_DIR}")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[AgentChat] Shutting down...")
        memory_manager.stop()
        server.shutdown()


if __name__ == "__main__":
    main()
