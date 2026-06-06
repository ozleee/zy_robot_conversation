"""
Memory management module — local SQLite + MemOS cloud memory with
background sync, deduplication, and adaptive scheduling.

Memory modes:
  - "both":     Local first, cloud fallback on miss (default)
  - "local":    Local only
  - "cloud":    Cloud only

Sync directions:
  - "cloud_to_local":  Periodically pull cloud memories into local (default)
  - "bidirectional":   Both directions (cloud <-> local)

Strategy:
  - Dedup: Jaccard similarity on keywords (threshold 0.7), keep newer
  - Sync: Background daemon thread, configurable interval (default 30min)
  - Adaptive: If local is stale (>1h), sync immediately on next search
  - Max local: configurable facts + preferences, oldest evicted

Storage: SQLite database (thread-safe with WAL mode)
"""

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import requests

# ========== Memory call type enum ==========


class MemoryType:
    LOCAL_HIT = "LOCAL_HIT"
    CACHE_HIT = "CACHE_HIT"
    CLOUD_HIT = "CLOUD_HIT"
    CLOUD_EMPTY = "CLOUD_EMPTY"
    NO_MEMORY_CALL = "NO_MEMORY_CALL"
    SYNC_DONE = "SYNC_DONE"
    DEDUP_DONE = "DEDUP_DONE"


PERSONAL_SIGNALS = [
    "我", "我的", "我们", "咱",
    "上次", "昨天", "前天", "记得", "之前", "以前", "那回",
    "开心", "难过", "累", "疲惫", "烦", "焦虑", "郁闷", "孤独",
    "想", "希望", "担心", "害怕",
]

MEMORY_SKIP_KEYWORDS = [
    "你好", "谢谢", "再见", "早", "晚安", "早上好", "晚上好",
    "在吗", "在嘛", "有人吗", "在不在",
    "嗯", "呃", "嗯嗯",
    "哈哈", "呵呵", "嘻嘻", "嘿嘿",
    "好的", "好的呢", "知道了", "明白",
    "随便", "都行", "无所谓",
    # Greetings — should skip memory search entirely
    "下午好", "下午好呀", "上午好", "中午好",
]

# Chinese stop words — function words that should NOT be used as keywords
CN_STOP_WORDS = {
    "的", "了", "是", "在", "我", "你", "他", "她", "它", "我们", "你们",
    "这", "那", "这些", "那些", "什么", "哪", "谁", "怎么", "为什么",
    "和", "或", "但", "而", "却", "也", "还", "都", "只", "就", "才",
    "有", "没有", "没", "不", "要", "会", "能", "可以", "应该", "必须",
    "把", "被", "让", "给", "从", "到", "向", "对", "于", "以", "由",
    "很", "非常", "太", "真", "那么", "这么", "如此",
    "当", "时", "时候", "上", "下", "里", "中", "外", "前", "后",
    "过", "着", "吗", "呢", "啊", "吧", "嘛", "呀", "哦", "哈", "哟",
    "其", "与", "及", "之", "所", "该", "此", "此中", "一个", "一些",
    "自己", "其他", "如果", "因为", "所以", "虽然", "然后",
    "曾", "曾细数", "曾详细描述", "表现出", "出对",
    # Time/greeting words too common to be useful keywords
    "今天", "明天", "昨天", "前天", "后天", "上午", "下午", "晚上",
    "现在", "刚才", "之前", "之后", "今天天气", "今天天气怎么样",
    # Common action words too generic for meaningful matching
    "推荐", "表达", "回应", "表示", "体现", "感受", "希望",
    # Question fillers
    "怎么样", "好不好", "行不行", "是不是", "对不对",
    # Single common words too generic for matching
    "好", "做", "说", "看", "听", "想", "去", "来", "走", "吃",
    "喝", "睡", "玩", "用", "写", "读", "学", "问",
    "大", "小", "多", "少", "长", "短", "新", "旧",
    "人", "事", "物", "天", "地", "月",
}


# ---------- Two-Gate Filter & Simplify ----------


def two_gate_filter(items: List[Dict[str, Any]],
                    score_key: str = 'relativity',
                    min_docs: int = 3,
                    score_floor: float = 0.5) -> List[Dict[str, Any]]:
    """Filter memory items using relative threshold + absolute floor.

    Keeps items where score > mean(scores) OR score > score_floor.
    Ensures at least min_docs items are kept.
    Pure Python implementation (no numpy dependency).
    """
    if not items:
        return []
    scores = [item[score_key] for item in items]
    mean_score = sum(scores) / len(scores)
    filtered = [
        item for item, score in zip(items, scores)
        if score > mean_score or score > score_floor
    ]
    if len(filtered) < min_docs:
        sorted_items = sorted(items, key=lambda x: x[score_key], reverse=True)
        return sorted_items[:min_docs]
    return filtered


def simplify_memory_list(memories: List[Dict[str, Any]]) -> List[str]:
    return [m['memory_value'] for m in memories]


def simplify_preference_list(preferences: List[Dict[str, Any]]) -> List[str]:
    return [p['preference'] for p in preferences]


# ---------- Local Memory Store with SQLite ----------

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fact_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    timestamp REAL NOT NULL,
    source TEXT DEFAULT 'extract',
    keywords TEXT NOT NULL  -- JSON array of keywords
);

CREATE TABLE IF NOT EXISTS preference_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    timestamp REAL NOT NULL,
    source TEXT DEFAULT 'extract',
    keywords TEXT NOT NULL  -- JSON array of keywords
);

CREATE INDEX IF NOT EXISTS idx_fact_timestamp ON fact_memories(timestamp);
CREATE INDEX IF NOT EXISTS idx_pref_timestamp ON preference_memories(timestamp);
"""


class LocalMemoryStore:
    """
    Persistent local memory store backed by SQLite with:
    - Keyword-based similarity search (<0.1ms)
    - Automatic deduplication on add (Jaccard similarity)
    - Recency-based eviction (oldest removed when full)
    - Thread-safe via WAL mode + per-operation locking
    - Optional JSON migration on first load
    """

    def __init__(
        self,
        user_id: str = "default",
        storage_dir: Optional[str] = None,
        max_memories: int = 200,
        dedup_threshold: float = 0.75,
    ):
        self.user_id = user_id
        self.max_memories = max_memories
        self.dedup_threshold = dedup_threshold

        if storage_dir is None:
            storage_dir = os.path.join(os.path.expanduser("~"), ".memos_local")
        os.makedirs(storage_dir, exist_ok=True)

        # SQLite database path
        self.storage_path = os.path.join(storage_dir, f"memories_{user_id}.db")

        # Reentrant lock for write serialization (RLock allows nested acquire)
        self._lock = threading.RLock()

        # Initialize database
        self._db = self._connect()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        """Create a thread-safe SQLite connection with WAL mode."""
        conn = sqlite3.connect(
            self.storage_path,
            check_same_thread=False,  # we manage threads via _lock
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            self._db.executescript(_SCHEMA_SQL)
            self._db.commit()

    def migrate_from_cloud(self, base_url: str, api_key: str, timeout_s: int = 30) -> Dict[str, int]:
        """从 MemOS 云端拉取全部记忆直接写入 SQLite，不经过 JSON 文件。

        仅在 SQLite 为空时执行，避免重复导入。
        返回 {'facts': N, 'prefs': N, 'status': 'ok'|'skipped'|'error'}
        """
        with self._lock:
            fact_count = self._db.execute(
                "SELECT COUNT(*) FROM fact_memories"
            ).fetchone()[0]
            pref_count = self._db.execute(
                "SELECT COUNT(*) FROM preference_memories"
            ).fetchone()[0]
            if fact_count > 0 or pref_count > 0:
                return {"facts": 0, "prefs": 0, "status": "skipped", "reason": "本地已有数据，跳过云端导入"}

        if not base_url or not api_key:
            return {"facts": 0, "prefs": 0, "status": "skipped", "reason": "未配置云端参数"}

        url = f"{base_url}/get/memory"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Token {api_key}",
        }
        data = {"user_id": self.user_id}

        self._log(f"[云端导入] 开始从 {url} 拉取记忆...")
        try:
            resp = requests.post(url, headers=headers, json=data, timeout=timeout_s)
            if resp.status_code != 200:
                return {"facts": 0, "prefs": 0, "status": "error", "reason": f"云端拉取失败: HTTP {resp.status_code}"}

            cloud_data = json.loads(resp.text).get("data", {})
        except Exception as e:
            return {"facts": 0, "prefs": 0, "status": "error", "reason": str(e)}

        facts_imported = 0
        prefs_imported = 0

        with self._lock:
            # Batch import facts (filter out system prompts)
            fact_rows = []
            for mem in cloud_data.get("memory_detail_list", []):
                text = mem.get("memory_value", "").strip()
                if not text:
                    continue
                if self._is_system_content(text):
                    continue
                keywords = json.dumps(self._extract_keywords(text), ensure_ascii=False)
                fact_rows.append((
                    text,
                    mem.get("timestamp", time.time()),
                    "cloud_sync",
                    keywords,
                ))
                facts_imported += 1

            if fact_rows:
                self._db.executemany(
                    "INSERT OR IGNORE INTO fact_memories (text, timestamp, source, keywords) VALUES (?, ?, ?, ?)",
                    fact_rows,
                )
                self._db.commit()

            # Batch import preferences (filter out system prompts)
            pref_rows = []
            for pref in cloud_data.get("preference_detail_list", []):
                text = pref.get("preference", "").strip()
                if not text:
                    continue
                if self._is_system_content(text):
                    continue
                keywords = json.dumps(self._extract_keywords(text), ensure_ascii=False)
                pref_rows.append((
                    text,
                    pref.get("timestamp", time.time()),
                    "cloud_sync",
                    keywords,
                ))
                prefs_imported += 1

            if pref_rows:
                self._db.executemany(
                    "INSERT OR IGNORE INTO preference_memories (text, timestamp, source, keywords) VALUES (?, ?, ?, ?)",
                    pref_rows,
                )
                self._db.commit()

            # Trim if exceeding max
            self._trim("fact_memories")
            self._trim("preference_memories")
            self._db.commit()

        self._log(f"[云端导入] 导入完成: {facts_imported} 事实, {prefs_imported} 偏好")
        return {"facts": facts_imported, "prefs": prefs_imported, "status": "ok"}

    @staticmethod
    def _log(message: str) -> None:
        print(message)

    def close(self) -> None:
        """Close the database connection."""
        if self._db:
            with self._lock:
                self._db.close()

    # ---- Add with dedup ----

    def add_facts(self, texts: List[str]) -> int:
        """Add fact memories with dedup. Returns count of newly added."""
        count = 0
        with self._lock:
            for text in texts:
                text = text.strip()
                if not text:
                    continue
                if self._is_duplicate(text, "fact_memories"):
                    continue
                # Exact match: update timestamp (promote to newer)
                existing = self._find_exact(text, "fact_memories")
                if existing is not None:
                    self._db.execute(
                        "UPDATE fact_memories SET timestamp = ? WHERE id = ?",
                        (time.time(), existing),
                    )
                    continue
                keywords = json.dumps(
                    self._extract_keywords(text), ensure_ascii=False
                )
                self._db.execute(
                    "INSERT INTO fact_memories (text, timestamp, source, keywords) VALUES (?, ?, ?, ?)",
                    (text, time.time(), "extract", keywords),
                )
                count += 1
            self._db.commit()
            self._trim("fact_memories")
            self._db.commit()
        return count

    def add_preferences(self, texts: List[str]) -> int:
        """Add preference memories with dedup. Returns count of newly added."""
        count = 0
        with self._lock:
            for text in texts:
                text = text.strip()
                if not text:
                    continue
                if self._is_duplicate(text, "preference_memories"):
                    continue
                existing = self._find_exact(text, "preference_memories")
                if existing is not None:
                    self._db.execute(
                        "UPDATE preference_memories SET timestamp = ? WHERE id = ?",
                        (time.time(), existing),
                    )
                    continue
                keywords = json.dumps(
                    self._extract_keywords(text), ensure_ascii=False
                )
                self._db.execute(
                    "INSERT INTO preference_memories (text, timestamp, source, keywords) VALUES (?, ?, ?, ?)",
                    (text, time.time(), "extract", keywords),
                )
                count += 1
            self._db.commit()
            self._trim("preference_memories")
            self._db.commit()
        return count

    def add_cloud_memories(self, cloud_json: str) -> Tuple[int, int]:
        """
        Merge cloud memories into local store with dedup.
        cloud_json: MemOS API response format.
        Returns (facts_added, prefs_added).
        """
        try:
            data = json.loads(cloud_json).get("data", {})
        except Exception:
            return (0, 0)

        facts_added = 0
        prefs_added = 0

        with self._lock:
            # Merge facts
            for mem in data.get("memory_detail_list", []):
                text = mem.get("memory_value", "").strip()
                if not text:
                    continue
                if self._is_duplicate_locked(text, "fact_memories"):
                    continue
                existing = self._find_exact_locked(text, "fact_memories")
                if existing is not None:
                    self._db.execute(
                        "UPDATE fact_memories SET timestamp = ? WHERE id = ?",
                        (time.time(), existing),
                    )
                    continue
                keywords = json.dumps(
                    self._extract_keywords(text), ensure_ascii=False
                )
                self._db.execute(
                    "INSERT INTO fact_memories (text, timestamp, source, keywords) VALUES (?, ?, ?, ?)",
                    (text, mem.get("timestamp", time.time()), "cloud_sync", keywords),
                )
                facts_added += 1

            # Merge preferences
            for pref in data.get("preference_detail_list", []):
                text = pref.get("preference", "").strip()
                if not text:
                    continue
                if self._is_duplicate_locked(text, "preference_memories"):
                    continue
                existing = self._find_exact_locked(text, "preference_memories")
                if existing is not None:
                    self._db.execute(
                        "UPDATE preference_memories SET timestamp = ? WHERE id = ?",
                        (time.time(), existing),
                    )
                    continue
                keywords = json.dumps(
                    self._extract_keywords(text), ensure_ascii=False
                )
                self._db.execute(
                    "INSERT INTO preference_memories (text, timestamp, source, keywords) VALUES (?, ?, ?, ?)",
                    (text, pref.get("timestamp", time.time()), "cloud_sync", keywords),
                )
                prefs_added += 1

            self._db.commit()
            self._trim("fact_memories")
            self._trim("preference_memories")
            self._db.commit()

        return (facts_added, prefs_added)

    # ---- Dedup ----

    SYSTEM_CONTENT_SIGNALS = [
        "system:", "你的角色", "角色设定", "角色名为",
        "你以自然", "一定要遵守", "回复的关键规则",
        "可用表情仅限", "表情直接紧贴", "不要重复用户",
        "请严格遵守", "每句回复必须", "每句不超过",
        "每两个标点", "回复需充满情感", "身份为用户的朋友",
        "作为用户的朋友，始终",
        "始终支持用户、理解用户",
        "以自然、类人的方式回应",
        "密切注意用户的语气",
    ]

    @staticmethod
    def _is_system_content(text: str) -> bool:
        """Detect if a memory entry is actually system prompt / role definition
        rather than a genuine user fact or preference."""
        for signal in LocalMemoryStore.SYSTEM_CONTENT_SIGNALS:
            if signal in text:
                return True
        # Overly long entries (>200 chars) are likely system context
        if len(text) > 200:
            return True
        return False

    def _is_duplicate(self, text: str, table: str) -> bool:
        """Check if text is a near-duplicate (thread-safe via lock)."""
        with self._lock:
            return self._is_duplicate_locked(text, table)

    def _is_duplicate_locked(self, text: str, table: str) -> bool:
        """Check duplicate (caller must hold _lock)."""
        new_kw = set(self._extract_keywords(text))
        if not new_kw:
            return False
        rows = self._db.execute(f"SELECT keywords FROM {table}").fetchall()
        for row in rows:
            mem_kw = set(json.loads(row["keywords"]))
            if not mem_kw:
                continue
            if self._jaccard(new_kw, mem_kw) >= self.dedup_threshold:
                return True
        return False

    def _find_exact(self, text: str, table: str) -> Optional[int]:
        """Find exact match id, or None."""
        with self._lock:
            return self._find_exact_locked(text, table)

    def _find_exact_locked(self, text: str, table: str) -> Optional[int]:
        row = self._db.execute(
            f"SELECT id FROM {table} WHERE text = ?", (text,)
        ).fetchone()
        return row["id"] if row else None

    def deduplicate(self) -> int:
        """
        Remove duplicates within local store using inverted index.
        Build {keyword: [row_ids]} inverted index, only compare records
        sharing keywords to avoid O(n²) full pairwise comparison.
        For each pair above threshold, keep the newer one.
        Returns total removed count.
        """
        removed = 0
        with self._lock:
            for table in ("fact_memories", "preference_memories"):
                rows = self._db.execute(
                    f"SELECT id, keywords, timestamp FROM {table}"
                ).fetchall()
                if len(rows) < 2:
                    continue

                # Build inverted index: {keyword: [row_indices]}
                inverted: Dict[str, List[int]] = {}
                kw_sets: List[Set[str]] = []
                for idx, row in enumerate(rows):
                    kw_set = set(json.loads(row["keywords"]))
                    kw_sets.append(kw_set)
                    for kw in kw_set:
                        inverted.setdefault(kw, []).append(idx)

                # Find duplicate pairs only among records sharing keywords
                to_remove: Set[int] = set()
                seen_pairs: Set[Tuple[int, int]] = set()
                for kw, indices in inverted.items():
                    if len(indices) < 2:
                        continue
                    for a_pos in range(len(indices)):
                        i = indices[a_pos]
                        if i in to_remove or not kw_sets[i]:
                            continue
                        for b_pos in range(a_pos + 1, len(indices)):
                            j = indices[b_pos]
                            if j in to_remove or not kw_sets[j]:
                                continue
                            pair = (i, j) if i < j else (j, i)
                            if pair in seen_pairs:
                                continue
                            seen_pairs.add(pair)
                            sim = self._jaccard(kw_sets[i], kw_sets[j])
                            if sim >= self.dedup_threshold:
                                ts_i = rows[i]["timestamp"]
                                ts_j = rows[j]["timestamp"]
                                if ts_i >= ts_j:
                                    to_remove.add(rows[j]["id"])
                                else:
                                    to_remove.add(rows[i]["id"])

                if to_remove:
                    placeholders = ",".join("?" for _ in to_remove)
                    self._db.execute(
                        f"DELETE FROM {table} WHERE id IN ({placeholders})",
                        list(to_remove),
                    )
                    removed += len(to_remove)

            self._db.commit()
        return removed

    @staticmethod
    def _jaccard(set_a: Set[str], set_b: Set[str]) -> float:
        """Jaccard similarity between two keyword sets."""
        if not set_a or not set_b:
            return 0.0
        intersection = len(set_a & set_b)
        union = len(set_a | set_b)
        return intersection / union if union > 0 else 0.0

    # ---- Search ----

    def search(self, query: str, max_results: int = 2, min_score: float = 0.45) -> str:
        """
        Search by keyword overlap. Returns MemOS-compatible JSON.
        """
        query_keywords = self._extract_keywords(query)
        if not query_keywords:
            return json.dumps({"data": {"memory_detail_list": [], "preference_detail_list": []}})

        with self._lock:
            fact_results = self._score_and_rank_table(
                "fact_memories", query_keywords, max_results, min_score, query
            )
            pref_results = self._score_and_rank_table(
                "preference_memories", query_keywords, max_results, min_score, query
            )

        response = {
            "data": {
                "memory_detail_list": [
                    {"memory_value": r["text"], "relativity": r["score"], "timestamp": r["timestamp"]}
                    for r in fact_results
                ],
                "preference_detail_list": [
                    {"preference": r["text"], "relativity": r["score"], "timestamp": r["timestamp"]}
                    for r in pref_results
                ],
            }
        }
        return json.dumps(response, ensure_ascii=False)

    def _score_and_rank_table(
        self, table: str, query_keywords: List[str],
        max_results: int, min_score: float, query_text: str = "",
    ) -> List[Dict]:
        """Score and rank memories from a table (caller must hold _lock).

        Scoring formula (0-1 range):
          score = keyword_match * 0.35
                + entity_match * 0.25
                + recency * 0.25
                + conciseness * 0.15

        - keyword_match: ratio of query keywords found in memory
        - entity_match: bonus for matching multi-char meaningful words (names, nouns)
        - recency: exponential decay, floor 0.2, half-life 7 days
        - conciseness: prefers concise, specific memories over verbose ones
        """
        if not query_keywords:
            return []
        query_set = set(query_keywords)

        # Pre-compute query entity keywords (2+ chars, meaningful)
        query_entities = {kw for kw in query_set if len(kw) >= 2}
        now = time.time()

        scored = []
        rows = self._db.execute(
            f"SELECT text, timestamp, keywords FROM {table}"
        ).fetchall()
        for row in rows:
            # Skip system prompt / role definition content
            if self._is_system_content(row["text"]):
                continue
            mem_keywords = set(json.loads(row["keywords"]))
            if not mem_keywords:
                continue

            # Check keyword overlap
            overlap_kws = query_set & mem_keywords
            if not overlap_kws:
                continue

            # (1) Keyword match: how many query keywords are covered
            keyword_match = len(overlap_kws) / len(query_set)

            # (2) Entity match: overlap of meaningful multi-char entities
            mem_entities = {kw for kw in mem_keywords if len(kw) >= 2}
            if query_entities and mem_entities:
                entity_overlap = len(query_entities & mem_entities)
                entity_match = entity_overlap / len(query_entities)
            else:
                entity_match = 0.0

            # For queries with entity keywords, require at least one entity match
            if query_entities and entity_match == 0:
                continue

            # (3) Recency: exponential decay, half-life 7 days, floor 0.2
            age_days = (now - row["timestamp"]) / 86400
            recency = max(0.2, 0.5 ** (age_days / 7.0))

            # (4) Conciseness: prefer specific memories (20-80 chars ideal)
            mem_text_len = len(row["text"])
            if mem_text_len <= 80:
                conciseness = 1.0
            elif mem_text_len <= 150:
                conciseness = 0.7
            elif mem_text_len <= 300:
                conciseness = 0.4
            else:
                conciseness = 0.2

            # Combined score
            score = round(
                keyword_match * 0.35
                + entity_match * 0.25
                + recency * 0.25
                + conciseness * 0.15,
                3,
            )
            if score >= min_score:
                scored.append({
                    "text": row["text"], "score": score,
                    "timestamp": row["timestamp"],
                })

        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:max_results]

    # ---- Extract from conversation ----

    def add_from_cloud_extract(self, user_message: str, assistant_reply: str) -> None:
        """Extract facts from user message and preferences from conversation."""
        facts = self._extract_facts_from_message(user_message)
        if facts:
            self.add_facts(facts)
        prefs = self._extract_preferences(user_message, assistant_reply)
        if prefs:
            self.add_preferences(prefs)

    # ---- Trim ----

    def _trim(self, table: str) -> None:
        """Remove oldest memories if exceeding max (caller must hold _lock)."""
        count = self._db.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0]
        if count > self.max_memories:
            # Delete oldest rows (lowest timestamp)
            self._db.execute(
                f"DELETE FROM {table} WHERE id IN ("
                f"  SELECT id FROM {table} ORDER BY timestamp ASC LIMIT ?"
                f")",
                (count - self.max_memories,),
            )

    # ---- Stats ----

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            facts = self._db.execute(
                "SELECT COUNT(*) FROM fact_memories"
            ).fetchone()[0]
            prefs = self._db.execute(
                "SELECT COUNT(*) FROM preference_memories"
            ).fetchone()[0]

            # Find oldest and newest timestamps across both tables
            oldest = self._db.execute(
                "SELECT MIN(ts) FROM ("
                "  SELECT MIN(timestamp) as ts FROM fact_memories"
                "  UNION ALL SELECT MIN(timestamp) FROM preference_memories"
                ")"
            ).fetchone()[0] or 0
            newest = self._db.execute(
                "SELECT MAX(ts) FROM ("
                "  SELECT MAX(timestamp) as ts FROM fact_memories"
                "  UNION ALL SELECT MAX(timestamp) FROM preference_memories"
                ")"
            ).fetchone()[0] or 0

            return {
                "fact_count": facts,
                "preference_count": prefs,
                "total": facts + prefs,
                "oldest_timestamp": oldest,
                "newest_timestamp": newest,
            }

    def get_all_cloud_sync_data(self) -> str:
        """
        Get all local memories in MemOS-compatible format for cloud sync.
        Used when pushing local -> cloud.
        """
        with self._lock:
            facts = self._db.execute(
                "SELECT text, timestamp FROM fact_memories ORDER BY timestamp DESC"
            ).fetchall()
            prefs = self._db.execute(
                "SELECT text, timestamp FROM preference_memories ORDER BY timestamp DESC"
            ).fetchall()

            return json.dumps({
                "data": {
                    "memory_detail_list": [
                        {"memory_value": r["text"], "relativity": 1.0, "timestamp": r["timestamp"]}
                        for r in facts
                    ],
                    "preference_detail_list": [
                        {"preference": r["text"], "relativity": 1.0, "timestamp": r["timestamp"]}
                        for r in prefs
                    ],
                }
            }, ensure_ascii=False)

    # ---- Public method: get all memories (for external access) ----

    def get_all_memories(self) -> Dict[str, List[Dict]]:
        """Return all memories as lists of dicts (for memory_server.py etc.).
        System prompt / role definition entries are excluded."""
        with self._lock:
            facts = [
                dict(row) for row in self._db.execute(
                    "SELECT id, text, timestamp, source, keywords FROM fact_memories ORDER BY timestamp DESC"
                ).fetchall()
                if not self._is_system_content(row["text"])
            ]
            prefs = [
                dict(row) for row in self._db.execute(
                    "SELECT id, text, timestamp, source, keywords FROM preference_memories ORDER BY timestamp DESC"
                ).fetchall()
                if not self._is_system_content(row["text"])
            ]
            # Parse keywords JSON back to list
            for m in facts + prefs:
                try:
                    m["keywords"] = json.loads(m["keywords"])
                except Exception:
                    m["keywords"] = []
            return {"fact_memories": facts, "preference_memories": prefs}

    def regenerate_keywords(self) -> int:
        """Re-extract keywords for all memories using current tokenizer.
        Returns number of records updated."""
        updated = 0
        with self._lock:
            for table in ("fact_memories", "preference_memories"):
                rows = self._db.execute(
                    f"SELECT id, text FROM {table}"
                ).fetchall()
                for row in rows:
                    new_kws = json.dumps(
                        self._extract_keywords(row["text"]), ensure_ascii=False
                    )
                    self._db.execute(
                        f"UPDATE {table} SET keywords = ? WHERE id = ?",
                        (new_kws, row["id"]),
                    )
                    updated += 1
            self._db.commit()
        return updated

    def clean_system_content(self) -> int:
        """Remove system prompt / role definition entries from memory store.
        Returns number of records removed."""
        removed = 0
        with self._lock:
            for table in ("fact_memories", "preference_memories"):
                rows = self._db.execute(
                    f"SELECT id, text FROM {table}"
                ).fetchall()
                for row in rows:
                    if self._is_system_content(row["text"]):
                        self._db.execute(
                            f"DELETE FROM {table} WHERE id = ?",
                            (row["id"],),
                        )
                        removed += 1
                        self._log(f"[记忆清理] 移除系统内容: {row['text'][:60]}...")
            self._db.commit()
        if removed > 0:
            self._log(f"[记忆清理] 共清理 {removed} 条系统/角色内容")
        return removed

    # ---- CRUD operations for memory_server ----

    def update_memory(self, table: str, idx: int, new_text: str) -> Optional[Dict]:
        """Update a memory by database id. Returns old entry or None."""
        with self._lock:
            rows = self._db.execute(
                f"SELECT id, text FROM {table} WHERE id = ?",
                (idx,),
            ).fetchall()
            if not rows:
                return None
            old_text = rows[0]["text"]
            self._db.execute(
                f"UPDATE {table} SET text = ?, keywords = ?, timestamp = ? WHERE id = ?",
                (
                    new_text,
                    json.dumps(self._extract_keywords(new_text), ensure_ascii=False),
                    time.time(),
                    rows[0]["id"],
                ),
            )
            self._db.commit()
            return {"old_text": old_text}

    def delete_memory(self, table: str, idx: int) -> Optional[str]:
        """Delete a memory by database id. Returns deleted text or None."""
        with self._lock:
            rows = self._db.execute(
                f"SELECT id, text FROM {table} WHERE id = ?",
                (idx,),
            ).fetchall()
            if not rows:
                return None
            deleted_text = rows[0]["text"]
            self._db.execute(f"DELETE FROM {table} WHERE id = ?", (rows[0]["id"],))
            self._db.commit()
            return deleted_text

    # ---- Keyword helpers ----

    @staticmethod
    def _extract_keywords(text: str) -> List[str]:
        """Extract meaningful keywords using jieba segmentation + English words.
        Filters out stop words and punctuation-only tokens."""
        import jieba
        words = list(jieba.cut(text, cut_all=False))
        en_words = re.findall(r'[a-zA-Z]{2,}', text.lower())
        # Filter: remove whitespace/punctuation, stop words, standalone punctuation
        punctuation = set(' \t\n\r，。！？、；：""''（）【】《》『』〈〉·…—、')
        meaningful = []
        for w in words:
            w = w.strip()
            if not w:
                continue
            if all(c in punctuation for c in w):
                continue
            if w in CN_STOP_WORDS:
                continue
            meaningful.append(w)
        return list(set(meaningful + en_words))

    @staticmethod
    def _score_and_rank(memories: List[Dict], query_keywords: List[str],
                        max_results: int, min_score: float,
                        query_text: str = "") -> List[Dict]:
        """Improved scoring with entity matching, exponential recency, and conciseness."""
        if not memories or not query_keywords:
            return []
        query_set = set(query_keywords)
        query_entities = {kw for kw in query_set if len(kw) >= 2}
        now = time.time()
        scored = []
        for mem in memories:
            mem_keywords = set(mem.get("keywords", []))
            if not mem_keywords:
                continue
            overlap_kws = query_set & mem_keywords
            if not overlap_kws:
                continue

            # (1) Keyword match
            keyword_match = len(overlap_kws) / len(query_set)

            # (2) Entity match
            mem_entities = {kw for kw in mem_keywords if len(kw) >= 2}
            if query_entities and mem_entities:
                entity_overlap = len(query_entities & mem_entities)
                entity_match = entity_overlap / len(query_entities)
            else:
                entity_match = 0.0

            # For queries with entity keywords, require at least one entity match
            if query_entities and entity_match == 0:
                continue

            # (3) Recency: exponential decay, half-life 7 days
            age_days = (now - mem.get("timestamp", 0)) / 86400
            recency = max(0.2, 0.5 ** (age_days / 7.0))

            # (4) Conciseness
            mem_text_len = len(mem.get("text", ""))
            if mem_text_len <= 80:
                conciseness = 1.0
            elif mem_text_len <= 150:
                conciseness = 0.7
            elif mem_text_len <= 300:
                conciseness = 0.4
            else:
                conciseness = 0.2

            score = round(
                keyword_match * 0.35
                + entity_match * 0.25
                + recency * 0.25
                + conciseness * 0.15,
                3,
            )
            if score >= min_score:
                scored.append({"text": mem["text"], "score": score, "timestamp": mem.get("timestamp", 0)})
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[:max_results]

    @staticmethod
    def _extract_facts_from_message(user_message: str) -> List[str]:
        msg = user_message.strip()
        if len(msg) < 5:
            return []
        question_words = ["吗", "呢", "什么", "怎么", "为什么", "谁", "哪里", "哪", "是不是", "好不好"]
        if any(w in msg for w in question_words):
            return []
        reject_signals = [
            "你的角色", "system:", "assistant:", "user:", "你以自然",
            "一定要遵守", "回复的关键规则", "可用表情仅限",
            "请严格遵守", "你是一个", "角色设定",
            "可用表情仅限", "表情直接紧贴", "不要重复用户",
            "如果用户明确指出结束", "如果输入明显属于",
        ]
        if any(s in msg for s in reject_signals):
            return []
        if len(msg) > 300:
            return []
        personal = ["我", "我的", "我家", "我喜欢", "我希望", "我觉得", "我想", "我是"]
        if any(msg.startswith(p) or p in msg[:3] for p in personal):
            return [msg]
        return []

    @staticmethod
    def _extract_preferences(user_message: str, assistant_reply: str) -> List[str]:
        pref_signals = ["喜欢", "不喜欢", "爱吃", "讨厌", "偏好", "想要", "希望", "总是", "经常"]
        combined = f"{user_message} {assistant_reply}"
        if any(s in combined for s in pref_signals) and len(combined) > 10:
            return [combined[:100]]
        return []


# ---------- Memory Sync Manager ----------

class MemorySyncManager:
    """
    Background memory synchronization between local and cloud.

    Sync directions:
      - "cloud_to_local": Pull cloud memories into local (default)
      - "bidirectional": Push local to cloud + pull cloud to local

    Scheduling:
      - Fixed interval daemon thread (default 30min)
      - Adaptive: if local is stale (> sync_interval), trigger sync on next search
      - Manual sync via sync_now() method
    """

    def __init__(
        self,
        local_store: LocalMemoryStore,
        api_key: str = "",
        base_url: str = "",
        user_id: str = "default",
        sync_direction: str = "cloud_to_local",
        sync_interval_s: int = 1800,  # 30 min
        enable: bool = True,
        logger=None,
    ):
        self.local_store = local_store
        self.api_key = api_key
        self.base_url = base_url
        self.user_id = user_id
        self.sync_direction = sync_direction
        self.sync_interval_s = sync_interval_s
        self.enable = enable and bool(base_url)

        self.logger = logger
        self._sync_lock = threading.Lock()
        self._last_sync_time: float = 0
        self._sync_running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def start_background_sync(self) -> None:
        """Start the periodic sync daemon thread."""
        if not self.enable:
            self._log("[记忆同步] 同步未启用（无云端配置）")
            return
        if self._thread and self._thread.is_alive():
            self._log("[记忆同步] 后台同步已在运行")
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._sync_loop, daemon=True, name="memory_sync"
        )
        self._thread.start()
        self._log(f"[记忆同步] 后台同步已启动 (间隔={self.sync_interval_s}s, 方向={self.sync_direction})")

    def stop_background_sync(self) -> None:
        """Stop the background sync thread."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    def sync_now(self) -> Dict[str, Any]:
        """
        Manual sync trigger. Blocks until sync completes.
        Returns sync stats.
        """
        if not self.enable:
            return {"status": "disabled", "reason": "同步未启用"}
        with self._sync_lock:
            if self._sync_running:
                return {"status": "busy", "reason": "同步正在进行中"}
            self._sync_running = True
        try:
            return self._do_sync()
        finally:
            with self._sync_lock:
                self._sync_running = False

    def is_stale(self) -> bool:
        """Check if local memory hasn't been synced for longer than interval."""
        if not self._last_sync_time:
            return True
        return (time.time() - self._last_sync_time) > self.sync_interval_s

    def get_sync_status(self) -> Dict[str, Any]:
        """Get current sync status."""
        stats = self.local_store.get_stats()
        return {
            "enabled": self.enable,
            "direction": self.sync_direction,
            "interval_s": self.sync_interval_s,
            "last_sync_time": self._last_sync_time,
            "last_sync_ago_s": round(time.time() - self._last_sync_time, 1) if self._last_sync_time else None,
            "is_stale": self.is_stale(),
            "sync_running": self._sync_running,
            "local_stats": stats,
        }

    # ---- Internal ----

    def _sync_loop(self) -> None:
        """Background sync loop with adaptive scheduling."""
        while not self._stop_event.is_set():
            waited = 0
            while waited < self.sync_interval_s and not self._stop_event.is_set():
                time.sleep(min(5, self.sync_interval_s - waited))
                waited += 5

            if self._stop_event.is_set():
                break

            stats = self.local_store.get_stats()
            if stats["total"] == 0:
                self._log("[记忆同步] 本地记忆为空，跳过本次同步")
                continue

            self._do_sync()

    def _do_sync(self) -> Dict[str, Any]:
        """Execute one sync cycle."""
        start = time.time()
        result = {"status": "ok", "elapsed_ms": 0, "facts_added": 0, "prefs_added": 0}

        try:
            # Phase 1: Cloud -> Local (always)
            cloud_stats = self._pull_cloud_memories()
            result["facts_added"] = cloud_stats.get("facts_added", 0)
            result["prefs_added"] = cloud_stats.get("prefs_added", 0)

            # Phase 2: Local -> Cloud (only in bidirectional mode)
            if self.sync_direction == "bidirectional":
                self._push_local_memories()

            # Phase 3: Dedup (always, after merge)
            removed = self.local_store.deduplicate()
            result["dedup_removed"] = removed

            elapsed = (time.time() - start) * 1000
            result["elapsed_ms"] = round(elapsed, 1)
            self._last_sync_time = time.time()

            total_local = self.local_store.get_stats()["total"]
            self._log(
                f"[记忆同步] 同步完成 | 耗时 {elapsed:.0f}ms | "
                f"云端->本地: +{result['facts_added']}事实 +{result['prefs_added']}偏好 | "
                f"去重: -{removed}条 | 本地总计: {total_local}条"
            )
        except Exception as e:
            elapsed = (time.time() - start) * 1000
            result["status"] = "error"
            result["elapsed_ms"] = round(elapsed, 1)
            result["error"] = str(e)
            self._log(f"[记忆同步] 同步异常: {e}")

        return result

    def _pull_cloud_memories(self) -> Dict[str, int]:
        """Pull ALL cloud memories into local store via MemOS /get/memory API."""
        if not self.base_url:
            return {"facts_added": 0, "prefs_added": 0}

        url = f"{self.base_url}/get/memory"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Token {self.api_key}"
        }
        data = {"user_id": self.user_id}

        try:
            resp = requests.post(url, headers=headers, json=data, timeout=10)
            if resp.status_code != 200:
                self._log(f"[记忆同步] 云端拉取失败: {resp.status_code}")
                return {"facts_added": 0, "prefs_added": 0}

            facts_added, prefs_added = self.local_store.add_cloud_memories(resp.text)

            if facts_added > 0 or prefs_added > 0:
                self._log(f"[记忆同步] 云端拉取: +{facts_added}事实 +{prefs_added}偏好")

            return {"facts_added": facts_added, "prefs_added": prefs_added}

        except requests.Timeout:
            self._log("[记忆同步] 云端拉取超时")
            return {"facts_added": 0, "prefs_added": 0}
        except Exception as e:
            self._log(f"[记忆同步] 云端拉取异常: {e}")
            return {"facts_added": 0, "prefs_added": 0}

    def _push_local_memories(self) -> None:
        """Push local memories to cloud (bidirectional mode)."""
        if not self.base_url:
            return

        local_json = self.local_store.get_all_cloud_sync_data()
        try:
            data = json.loads(local_json).get("data", {})
            for mem in data.get("memory_detail_list", []):
                self._push_single_fact_cloud(mem["memory_value"])
            for pref in data.get("preference_detail_list", []):
                self._push_single_pref_cloud(pref["preference"])
        except Exception as e:
            self._log(f"[记忆同步] 本地推送云端异常: {e}")

    def _push_single_fact_cloud(self, text: str) -> None:
        url = f"{self.base_url}/add/memory"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Token {self.api_key}"
        }
        data = {
            "user_id": self.user_id,
            "memory_type": "fact",
            "memory_value": text,
        }
        try:
            requests.post(url, headers=headers, json=data, timeout=3)
        except Exception:
            pass

    def _push_single_pref_cloud(self, text: str) -> None:
        url = f"{self.base_url}/add/memory"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Token {self.api_key}"
        }
        data = {
            "user_id": self.user_id,
            "memory_type": "preference",
            "preference": text,
        }
        try:
            requests.post(url, headers=headers, json=data, timeout=3)
        except Exception:
            pass

    def _log(self, message: str) -> None:
        if self.logger:
            self.logger.info(message)
        else:
            print(message)


# ---------- MemoryManager class ----------

class MemoryManager:
    """
    Manages memory operations with configurable mode and background sync.
    """

    def __init__(
        self,
        user_id: str = "default",
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        memory_mode: str = "both",
        sync_direction: str = "cloud_to_local",
        sync_interval_s: int = 1800,
        enable_sync: bool = True,
        cache_ttl: int = 300,
        max_cache_size: int = 100,
        max_results: int = 2,
        min_score: float = 0.85,
        enable: bool = True,
        max_local_memories: int = 200,
        dedup_threshold: float = 0.75,
        storage_dir: Optional[str] = None,
        skip_first_turn: bool = True,
        logger=None,
    ):
        self.user_id = user_id
        self.api_key = api_key or ""
        self.base_url = base_url or ""
        self.memory_mode = memory_mode
        self.cache_ttl = cache_ttl
        self.max_cache_size = max_cache_size
        self.max_results = max_results
        self.min_score = min_score
        self.enable = enable
        self.skip_first_turn = skip_first_turn
        self.logger = logger

        # Local memory store
        self.local_store = LocalMemoryStore(
            user_id=user_id, storage_dir=storage_dir,
            max_memories=max_local_memories, dedup_threshold=dedup_threshold,
        )

        # Sync manager
        self.sync_manager = MemorySyncManager(
            local_store=self.local_store,
            api_key=self.api_key,
            base_url=self.base_url,
            user_id=self.user_id,
            sync_direction=sync_direction,
            sync_interval_s=sync_interval_s,
            enable=enable_sync,
            logger=self.logger,
        )

        # Query-response cache
        self._cache: Dict[str, Tuple[str, float]] = {}
        self._cache_lock = threading.Lock()

        # Current memory type (for external tracking)
        self.current_memory_type: Optional[str] = None

        # Skip keywords
        self.skip_keywords: List[str] = list(MEMORY_SKIP_KEYWORDS)
        self.personal_signals: List[str] = list(PERSONAL_SIGNALS)

    # ---- Lifecycle ----

    def start(self) -> None:
        """Start background sync and initial sync if needed."""
        # 清理系统/角色内容
        cleaned = self.local_store.clean_system_content()
        if cleaned > 0:
            self._log(f"[记忆] 清理 {cleaned} 条系统/角色内容")
        # 首次启动：从云端直接导入
        if self.base_url and self.api_key:
            self.local_store.migrate_from_cloud(self.base_url, self.api_key)
        if self.enable:
            self.sync_manager.start_background_sync()
            if self.sync_manager.is_stale():
                self._log("[记忆] 检测到本地记忆过期，触发初始同步...")
                self.sync_manager.sync_now()

    def stop(self) -> None:
        """Stop background sync and close database."""
        self.sync_manager.stop_background_sync()
        self.local_store.close()

    # ---- Trigger logic ----

    def should_search(self, user_text: str, history_len: int,
                      reject_category: str, intent_category: str) -> bool:
        if not self.enable:
            self._log(f"[记忆搜索] should_search=False | 原因=功能未启用")
            return False
        if self.skip_first_turn and history_len == 0:
            self._log(f"[记忆搜索] should_search=False | 原因=首轮跳过 | history_len=0")
            return False
        if reject_category != "recept":
            self._log(f"[记忆搜索] should_search=False | 原因=reject_category={reject_category} (需recept)")
            return False
        if intent_category == "self_intro_request":
            self._log(f"[记忆搜索] should_search=False | 原因=intent=self_intro_request")
            return False
        # Skip: query matches skip keywords (greetings, fillers)
        if any(kw in user_text for kw in self.skip_keywords):
            self._log(f"[记忆搜索] should_search=False | 原因=命中跳过关键词 | query=\"{user_text[:30]}\"")
            return False
        # Skip: after stop word removal, no meaningful keyword left
        query_keywords = self.local_store._extract_keywords(user_text)
        if not query_keywords:
            self._log(f"[记忆搜索] should_search=False | 原因=无有效关键词 | query=\"{user_text[:30]}\"")
            return False
        self._log(f"[记忆搜索] should_search=True | query=\"{user_text[:30]}\" | keywords={query_keywords[:5]} | history_len={history_len}")
        return True

    def skip_reason(self, history_len: int, user_text: str,
                    reject_category: str, intent_category: str) -> str:
        if not self.enable:
            return "记忆功能未配置"
        if reject_category != "recept":
            return "拒识"
        if intent_category == "self_intro_request":
            return "自我介绍"
        if any(kw in user_text for kw in self.skip_keywords):
            return "跳过关键词"
        query_keywords = self.local_store._extract_keywords(user_text)
        if not query_keywords:
            return "无有效关键词"
        return "未知"

    # ---- Search ----

    def search(self, query: str, timeout_s: Optional[float] = None) -> Tuple[str, str]:
        if self.memory_mode == "local":
            return self._search_local(query)
        elif self.memory_mode == "cloud":
            return self._search_cloud(query, timeout_s)
        else:  # "both"
            return self._search_both(query, timeout_s)

    def _search_local(self, query: str) -> Tuple[str, str]:
        start = time.time()
        result = self.local_store.search(query, max_results=self.max_results, min_score=self.min_score)
        elapsed = (time.time() - start) * 1000
        resp_data = json.loads(result).get("data", {})
        total = len(resp_data.get("memory_detail_list", [])) + len(resp_data.get("preference_detail_list", []))
        if total > 0:
            self._log(f"[记忆调用] LOCAL_HIT | query=\"{query[:20]}...\" | 耗时 {elapsed:.1f}ms | {total}条记忆")
            self.current_memory_type = MemoryType.LOCAL_HIT
            return (result, MemoryType.LOCAL_HIT)
        else:
            self._log(f"[记忆调用] LOCAL_EMPTY | query=\"{query[:20]}...\" | 耗时 {elapsed:.1f}ms")
            self.current_memory_type = MemoryType.CLOUD_EMPTY
            return ("", MemoryType.CLOUD_EMPTY)

    def _search_cloud(self, query: str, timeout_s: Optional[float] = None) -> Tuple[str, str]:
        cache_key = hashlib.md5(query.encode('utf-8')).hexdigest()
        search_start = time.time()
        with self._cache_lock:
            if cache_key in self._cache:
                cached_result, expire_time = self._cache[cache_key]
                if time.time() < expire_time:
                    elapsed = (time.time() - search_start) * 1000
                    self._log(f"[记忆调用] CACHE_HIT | 耗时 {elapsed:.1f}ms")
                    self.current_memory_type = MemoryType.CACHE_HIT
                    return (cached_result, MemoryType.CACHE_HIT)
                else:
                    del self._cache[cache_key]
        return self._cloud_api_search(query, cache_key, search_start, timeout_s)

    def _search_both(self, query: str, timeout_s: Optional[float] = None) -> Tuple[str, str]:
        # Local first
        local_result = self.local_store.search(query, max_results=self.max_results, min_score=self.min_score)
        resp_data = json.loads(local_result).get("data", {})
        local_count = len(resp_data.get("memory_detail_list", [])) + len(resp_data.get("preference_detail_list", []))

        if local_count > 0:
            self._log(f"[记忆调用] LOCAL_HIT | query=\"{query[:20]}...\" | {local_count}条记忆")
            self.current_memory_type = MemoryType.LOCAL_HIT
            return (local_result, MemoryType.LOCAL_HIT)
        else:
            # Adaptive: trigger sync if stale
            if self.sync_manager.is_stale():
                self._log("[记忆] 检测到本地记忆过期，触发懒同步...")
                self.sync_manager.sync_now()
            
            # 本地未命中：跳过云端 fallback（后台同步已更新本地，云端超时无收益）
            self._log(f"[记忆调用] LOCAL_MISS | query=\"{query[:20]}...\" | 跳过云端，使用本地数据")
            self.current_memory_type = MemoryType.CLOUD_EMPTY
            return ("", MemoryType.CLOUD_EMPTY)

    def _cloud_api_search(self, query: str, cache_key: str, search_start: float,
                          timeout_s: Optional[float] = None) -> Tuple[str, str]:
        self.current_memory_type = MemoryType.CLOUD_EMPTY
        if not self.base_url:
            self._log("[记忆调用] 云端未配置 base_url")
            return ("", MemoryType.CLOUD_EMPTY)

        url = f"{self.base_url}/search/memory"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Token {self.api_key}"
        }
        data = {
            "query": query, "user_id": self.user_id,
            "max_results": self.max_results, "min_score": self.min_score
        }
        # Short timeout: cloud is a fallback, don't block the conversation
        actual_timeout = timeout_s if timeout_s is not None else 0.3
        memo_started_at = time.time()
        try:
            resp = requests.post(url, headers=headers, json=data, timeout=actual_timeout)
            memo_http_elapsed = (time.time() - memo_started_at) * 1000
            if resp.status_code == 200:
                memory_type = MemoryType.CLOUD_EMPTY
                total_count = 0
                try:
                    resp_json = json.loads(resp.text)
                    resp_data = resp_json.get('data', {})
                    memories = resp_data.get('memory_detail_list', [])
                    preferences = resp_data.get('preference_detail_list', [])
                    total_count = len(memories) + len(preferences)
                    if total_count > 0:
                        self._log(f"[记忆调用] CLOUD_HIT | query=\"{query[:20]}...\" | 耗时 {memo_http_elapsed:.1f}ms | {total_count}条记忆")
                        memory_type = MemoryType.CLOUD_HIT
                    else:
                        self._log(f"[记忆调用] CLOUD_EMPTY | query=\"{query[:20]}...\" | 耗时 {memo_http_elapsed:.1f}ms")
                except Exception:
                    pass
                result = resp.text
                with self._cache_lock:
                    self._cache[cache_key] = (result, time.time() + self.cache_ttl)
                    if len(self._cache) > self.max_cache_size:
                        oldest_keys = sorted(self._cache.keys())[:self.max_cache_size // 2]
                        for k in oldest_keys:
                            del self._cache[k]
                self.current_memory_type = memory_type
                return (result, memory_type)
            else:
                self._log(f"[记忆调用] 请求失败: {resp.status_code} | 耗时 {memo_http_elapsed:.1f}ms")
                self.current_memory_type = MemoryType.CLOUD_EMPTY
                return ("", MemoryType.CLOUD_EMPTY)
        except requests.exceptions.Timeout:
            self._log(f"[记忆调用] 云端超时 (>{actual_timeout:.1f}s)")
            self.current_memory_type = MemoryType.CLOUD_EMPTY
            return ("", MemoryType.CLOUD_EMPTY)
        except Exception as e:
            self._log(f"[记忆调用] 请求异常: {e}")
            self.current_memory_type = MemoryType.CLOUD_EMPTY
            return ("", MemoryType.CLOUD_EMPTY)

    # ---- Save ----

    def save_async(self, conversation_id: str, history: list) -> None:
        def _do_save():
            if self.base_url and self.memory_mode != "local":
                url = f"{self.base_url}/add/message"
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": f"Token {self.api_key}"
                }
                try:
                    data = {"user_id": self.user_id, "conversation_id": conversation_id, "messages": history}
                    resp = requests.post(url, headers=headers, json=data, timeout=5)
                    if resp.status_code != 200 and "Input token limit exceeded" in str(resp.text):
                        data["messages"] = history[-2:]
                        resp2 = requests.post(url, headers=headers, json=data, timeout=5)
                        if resp2.status_code == 200:
                            self._log("[记忆保存] 截断后保存成功 (最近 1 轮)")
                except Exception as e:
                    self._log(f"[记忆保存] 异常: {e}")
        threading.Thread(target=_do_save, daemon=True).start()

    # ---- Extract ----

    def extract_async(self, user_message: str, assistant_reply: str) -> None:
        def _do_extract():
            # Cloud extract (skip if local-only)
            if self.base_url and self.memory_mode != "local":
                try:
                    url = f"{self.base_url}/extract/memory"
                    headers = {"Content-Type": "application/json", "Authorization": f"Token {self.api_key}"}
                    data = {
                        "user_id": self.user_id,
                        "conversation_id": str(int(time.time())),
                        "messages": [
                            {"role": "user", "content": user_message},
                            {"role": "assistant", "content": assistant_reply},
                        ],
                    }
                    resp = requests.post(url, headers=headers, json=data, timeout=10.0)
                    if resp.status_code == 200:
                        resp_json = json.loads(resp.text)
                        extracted = resp_json.get('data', {}).get('extracted_count', 0)
                        self._log(f"[记忆提取] EXTRACT_DONE | 云端提取 {extracted} 条")
                except Exception as e:
                    self._log(f"[记忆提取] 云端提取异常: {e}")

            # Local extract (always)
            self.local_store.add_from_cloud_extract(user_message, assistant_reply)
            stats = self.local_store.get_stats()
            self._log(f"[记忆提取] EXTRACT_DONE | 本地: 事实{stats['fact_count']}条 偏好{stats['preference_count']}条")

        threading.Thread(target=_do_extract, daemon=True).start()

    # ---- Process retrieved memory ----

    def process_retrieved(self, memory_json: str, user_text: str,
                          min_docs: int = 1, score_floor: Optional[float] = None) -> Tuple[str, int]:
        if score_floor is None:
            score_floor = 0.45 if self.current_memory_type == MemoryType.LOCAL_HIT else 0.85

        data = json.loads(memory_json)['data']
        memories = data.get('memory_detail_list', [])
        preferences = data.get('preference_detail_list', [])

        filtered_memories = two_gate_filter(memories, min_docs=min_docs, score_floor=score_floor)
        filtered_preferences = two_gate_filter(preferences, min_docs=min_docs, score_floor=score_floor)

        memories_extract = simplify_memory_list(filtered_memories)
        preferences_extract = simplify_preference_list(filtered_preferences)

        # Build a more prominent memory prompt that VLM will notice and use
        lines = ["以下是关于该用户的记忆信息，请在回复时参考这些信息："]
        if memories_extract:
            lines.append("【事实记忆】")
            for i, m in enumerate(memories_extract, 1):
                lines.append(f"  {i}. {m}")
        if preferences_extract:
            lines.append("【偏好记忆】")
            for i, p in enumerate(preferences_extract, 1):
                lines.append(f"  {i}. {p}")
        lines.append(f"\n用户当前问题：{user_text}")

        user_prompt = "\n".join(lines)
        memory_count = len(filtered_memories) + len(filtered_preferences)
        return user_prompt, memory_count

    # ---- Manual operations ----

    def sync_now(self) -> Dict[str, Any]:
        """Manual trigger: sync local <-> cloud."""
        return self.sync_manager.sync_now()

    def deduplicate_now(self) -> int:
        """Manual trigger: deduplicate local store."""
        removed = self.local_store.deduplicate()
        self._log(f"[记忆去重] DEDUP_DONE | 移除 {removed} 条重复记忆")
        self.current_memory_type = MemoryType.DEDUP_DONE
        return removed

    def get_memory_status(self) -> Dict[str, Any]:
        """Get full memory system status."""
        return {
            "mode": self.memory_mode,
            "enabled": self.enable,
            "local_stats": self.local_store.get_stats(),
            "sync_status": self.sync_manager.get_sync_status(),
        }

    # ---- Logging ----

    def _log(self, message: str) -> None:
        if self.logger:
            self.logger.info(message)
        else:
            print(message)


__all__ = [
    "MemoryType", "PERSONAL_SIGNALS", "MEMORY_SKIP_KEYWORDS",
    "MemoryManager", "LocalMemoryStore", "MemorySyncManager",
    "two_gate_filter", "simplify_memory_list", "simplify_preference_list",
]
