#!/usr/bin/env python3
"""
Memory Management Web Server — REST API + static file serving.

Provides:
- Memory CRUD (GET/POST/PUT/DELETE /api/memories)
- Visit tracking (auto-tracked per day)
- Statistics dashboard (memory counts, keyword frequency, focus areas)
- Manual sync trigger

Usage:
    python3 memory_server.py [--port 8080] [--storage-dir ~/.memos_local] [--user-id default]
"""

import argparse
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta
from http.server import HTTPServer, SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import requests

VIEW_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(VIEW_DIR, ".."))

from robot_llm_node.utils.memory import LocalMemoryStore, MemoryManager

# ============================================================
# Visit Tracker
# ============================================================

class VisitTracker:
    """Track daily visits and page views with thread-safe persistence."""

    def __init__(self, storage_dir: str = None):
        if storage_dir is None:
            storage_dir = os.path.abspath(os.path.join(VIEW_DIR, "..", "local_memory"))
        os.makedirs(storage_dir, exist_ok=True)
        self._path = os.path.join(storage_dir, "visit_stats.json")
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self) -> dict:
        if os.path.exists(self._path):
            try:
                with open(self._path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return {"daily_visits": {}, "total_visits": 0, "last_visit": None}

    def _save(self) -> None:
        try:
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def record_visit(self, page: str = "/") -> dict:
        today = datetime.now().strftime("%Y-%m-%d")
        now = time.time()
        with self._lock:
            if today not in self._data["daily_visits"]:
                self._data["daily_visits"][today] = {"visits": 0, "pages": {}}
            self._data["daily_visits"][today]["visits"] += 1
            self._data["daily_visits"][today]["pages"][page] = \
                self._data["daily_visits"][today]["pages"].get(page, 0) + 1
            self._data["total_visits"] += 1
            self._data["last_visit"] = now
            self._save()
            return {"date": today, "total": self._data["total_visits"]}

    def get_stats(self) -> dict:
        with self._lock:
            daily = self._data["daily_visits"]
            dates = sorted(daily.keys())
            # Last 30 days
            cutoff = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
            recent = {d: daily[d] for d in dates if d >= cutoff}
            # Compute trends
            total_recent = sum(v["visits"] for v in recent.values())
            avg_daily = round(total_recent / max(len(recent), 1), 1)
            return {
                "total_visits": self._data["total_visits"],
                "last_visit": self._data["last_visit"],
                "daily_visits": recent,
                "avg_daily_visits": avg_daily,
                "date_range": [cutoff, datetime.now().strftime("%Y-%m-%d")],
            }


# ============================================================
# Focus Analyzer
# ============================================================

class FocusAnalyzer:
    """Analyze user memories to extract focus areas and trends."""

    @staticmethod
    def extract_keywords(text: str) -> list:
        """Extract meaningful keywords using jieba segmentation."""
        import jieba
        words = list(jieba.cut(text, cut_all=False))
        en_words = re.findall(r'[a-zA-Z]{2,}', text.lower())
        punctuation = set(' \t\n\r，。！？、；：""''（）【】《》『』〈〉·…—、')
        meaningful = [w for w in words if w.strip() and not all(c in punctuation for c in w)]
        return list(set(meaningful + en_words))

    @staticmethod
    def analyze(store: LocalMemoryStore) -> dict:
        """Generate focus analysis from all local memories."""
        all_data = store.get_all_memories()
        all_texts = []
        for m in all_data.get("fact_memories", []):
            all_texts.append(("fact", m.get("text", "")))
        for m in all_data.get("preference_memories", []):
            all_texts.append(("preference", m.get("text", "")))

        if not all_texts:
            return {
                "total_memories": 0,
                "top_keywords": [],
                "focus_areas": [],
                "time_distribution": {},
                "recent_activity": [],
            }

        # Keyword frequency
        kw_freq = {}
        for _, text in all_texts:
            for kw in FocusAnalyzer.extract_keywords(text):
                kw_freq[kw] = kw_freq.get(kw, 0) + 1

        top_keywords = sorted(kw_freq.items(), key=lambda x: -x[1])[:30]

        # Group into focus areas (top keywords by context)
        focus_areas = {}
        for kw, count in top_keywords[:10]:
            # Find memories containing this keyword
            related = [t for t, text in all_texts if kw in text]
            focus_areas[kw] = {
                "frequency": count,
                "memory_count": len(related),
                "memory_types": list(set(related)),
            }

        # Time distribution (memories per month)
        time_dist = {}
        recent_activity = []
        all_data = store.get_all_memories()
        all_mems = all_data.get("fact_memories", []) + all_data.get("preference_memories", [])

        for m in all_mems:
            ts = m.get("timestamp", 0)
            if ts:
                month = datetime.fromtimestamp(ts).strftime("%Y-%m")
                time_dist[month] = time_dist.get(month, 0) + 1
                recent_activity.append({
                    "text": m.get("text", "")[:80],
                    "timestamp": ts,
                    "source": m.get("source", "extract"),
                })

        recent_activity.sort(key=lambda x: -x["timestamp"])
        recent_activity = recent_activity[:20]

        return {
            "total_memories": len(all_texts),
            "top_keywords": [{"keyword": k, "count": c} for k, c in top_keywords],
            "focus_areas": focus_areas,
            "time_distribution": time_dist,
            "recent_activity": recent_activity,
        }


# ============================================================
# Memory Server Handler
# ============================================================

class MemoryHandler(SimpleHTTPRequestHandler):
    """HTTP request handler with REST API for memory management."""

    store: LocalMemoryStore = None
    manager: MemoryManager = None
    visit_tracker: VisitTracker = None
    focus_analyzer: FocusAnalyzer = None

    def log_message(self, format, *args):
        """Suppress default logging for static files."""
        if "GET /api/" in format or "POST /api/" in format:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] {format % args}")

    def _send_json(self, data: dict, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        body = self.rfile.read(length)
        return json.loads(body.decode("utf-8"))

    # ---- CORS preflight ----

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    # ---- GET ----

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        # Auto-record visit for page loads
        if path == "/" or path == "/index.html":
            self.visit_tracker.record_visit(path)

        # API routes
        if path == "/api/stats":
            return self._handle_get_stats()
        elif path == "/api/memories":
            return self._handle_get_memories(qs)
        elif path == "/api/memories/timeline":
            return self._handle_get_timeline()
        elif path == "/api/memories/stats":
            return self._handle_get_memories_stats()
        elif path == "/api/visits":
            return self._handle_get_visits()
        elif path == "/api/focus":
            return self._handle_get_focus()
        elif path == "/api/requests":
            return self._handle_get_requests(qs)

        # Serve static files from view directory
        super().do_GET()

    # ---- POST ----

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/memories":
            return self._handle_add_memory()
        elif path == "/api/memories/batch-delete":
            return self._handle_batch_delete()
        elif path == "/api/sync":
            return self._handle_sync()
        elif path == "/api/dedup":
            return self._handle_dedup()
        elif path == "/api/visits/record":
            return self._handle_record_visit()
        elif path == "/api/requests":
            return self._handle_add_request()

        self._send_json({"error": "Not found"}, 404)

    # ---- PUT ----

    def do_PUT(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/memories/"):
            idx = path.split("/")[-1]
            return self._handle_update_memory(idx)

        self._send_json({"error": "Not found"}, 404)

    # ---- DELETE ----

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/memories/"):
            idx = path.split("/")[-1]
            return self._handle_delete_memory(idx)

        self._send_json({"error": "Not found"}, 404)

    # ---- API Handlers ----

    def _handle_get_stats(self):
        stats = self.store.get_stats()
        stats["server_time"] = datetime.now().isoformat()
        stats["storage_path"] = self.store.storage_path
        self._send_json(stats)

    def _handle_get_memories(self, qs):
        search_query = qs.get("q", [None])[0]
        mem_type = qs.get("type", [None])[0]  # fact / preference
        page = int(qs.get("page", [1])[0])
        page_size = int(qs.get("page_size", [50])[0])

        all_data = self.store.get_all_memories()
        facts = all_data.get("fact_memories", [])
        prefs = all_data.get("preference_memories", [])

        memories = []

        if search_query:
            # Search by keyword
            kw = set(LocalMemoryStore._extract_keywords(search_query))
            for i, m in enumerate(facts):
                m_kw = set(m.get("keywords", []))
                if kw & m_kw:
                    entry = {**m}
                    entry["id"] = f"fact_{m['id']}"
                    entry["type"] = "fact"
                    memories.append(entry)
            for i, m in enumerate(prefs):
                m_kw = set(m.get("keywords", []))
                if kw & m_kw:
                    entry = {**m}
                    entry["id"] = f"pref_{m['id']}"
                    entry["type"] = "preference"
                    memories.append(entry)
        else:
            # Return all
            if mem_type is None or mem_type == "fact":
                for m in facts:
                    entry = {**m}
                    entry["id"] = f"fact_{m['id']}"
                    entry["type"] = "fact"
                    memories.append(entry)
            if mem_type is None or mem_type == "preference":
                for m in prefs:
                    entry = {**m}
                    entry["id"] = f"pref_{m['id']}"
                    entry["type"] = "preference"
                    memories.append(entry)

        # Sort by timestamp descending
        memories.sort(key=lambda x: x.get("timestamp", 0), reverse=True)

        # Pagination
        total = len(memories)
        start = (page - 1) * page_size
        end = start + page_size
        paged = memories[start:end]

        self._send_json({
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size,
            "data": paged,
        })

    def _handle_add_memory(self):
        body = self._read_body()
        text = body.get("text", "").strip()
        mem_type = body.get("type", "fact")

        if not text:
            return self._send_json({"error": "记忆文本不能为空"}, 400)

        if mem_type == "fact":
            count = self.store.add_facts([text])
        else:
            count = self.store.add_preferences([text])

        if count > 0:
            self._send_json({"success": True, "added": count, "text": text}, 201)
        else:
            self._send_json({"success": False, "reason": "重复记忆或文本为空"}, 409)

    def _handle_update_memory(self, idx_str):
        body = self._read_body()
        new_text = body.get("text", "").strip()

        if not new_text:
            return self._send_json({"error": "记忆文本不能为空"}, 400)

        parts = idx_str.split("_", 1)
        if len(parts) != 2:
            return self._send_json({"error": "Invalid memory ID"}, 400)

        mem_type, idx = parts[0], int(parts[1])
        table = "fact_memories" if mem_type == "fact" else "preference_memories"

        result = self.store.update_memory(table, idx, new_text)
        if result is None:
            return self._send_json({"error": "记忆不存在"}, 404)

        self._send_json({
            "success": True,
            "old_text": result["old_text"],
            "new_text": new_text,
        })

    def _handle_delete_memory(self, idx_str):
        parts = idx_str.split("_", 1)
        if len(parts) != 2:
            return self._send_json({"error": "Invalid memory ID"}, 400)

        mem_type, idx = parts[0], int(parts[1])
        table = "fact_memories" if mem_type == "fact" else "preference_memories"

        deleted_text = self.store.delete_memory(table, idx)
        if deleted_text is None:
            return self._send_json({"error": "记忆不存在"}, 404)

        self._send_json({"success": True, "deleted": deleted_text})

    def _handle_sync(self):
        if self.manager:
            result = self.manager.sync_now()
            return self._send_json(result)
        # Fallback: pull cloud memories directly without MemoryManager
        return self._handle_direct_sync()

    def _handle_dedup(self):
        if self.manager:
            removed = self.manager.deduplicate_now()
            return self._send_json({"success": True, "removed": removed})
        removed = self.store.deduplicate()
        self._send_json({"success": True, "removed": removed})

    def _handle_direct_sync(self):
        """
        Fallback sync: pull ALL cloud memories into local store
        via MemOS /get/memory API. Used when MemoryManager is not available.
        """
        base_url = getattr(self, "memos_base_url", "")
        api_key = getattr(self, "memos_api_key", "")
        user_id = getattr(self, "memos_user_id", "default")

        if not base_url or not api_key:
            return self._send_json({
                "status": "disabled",
                "reason": "未配置 MemOS (memos_base_url / memos_api_key)"
            }, 503)

        url = f"{base_url}/get/memory"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Token {api_key}"
        }
        data = {"user_id": user_id}

        start = time.time()
        try:
            resp = requests.post(url, headers=headers, json=data, timeout=10)
            if resp.status_code != 200:
                return self._send_json({
                    "status": "error",
                    "error": f"云端拉取失败: {resp.status_code}"
                }, 502)

            facts_added, prefs_added = self.store.add_cloud_memories(resp.text)
            removed = self.store.deduplicate()
            elapsed = (time.time() - start) * 1000

            return self._send_json({
                "status": "ok",
                "elapsed_ms": round(elapsed, 1),
                "facts_added": facts_added,
                "prefs_added": prefs_added,
                "dedup_removed": removed,
            })
        except requests.Timeout:
            return self._send_json({"status": "error", "error": "云端拉取超时"}, 504)
        except Exception as e:
            return self._send_json({"status": "error", "error": str(e)}, 500)

    def _handle_get_visits(self):
        self._send_json(self.visit_tracker.get_stats())

    def _handle_get_focus(self):
        self._send_json(FocusAnalyzer.analyze(self.store))

    def _handle_record_visit(self):
        body = self._read_body()
        page = body.get("page", "/")
        result = self.visit_tracker.record_visit(page)
        self._send_json(result)

    def _handle_batch_delete(self):
        body = self._read_body()
        ids = body.get("ids", [])
        if not ids:
            return self._send_json({"error": "未提供记忆 ID 列表"}, 400)

        deleted = 0
        errors = []
        for mem_id in ids:
            parts = mem_id.split("_", 1)
            if len(parts) != 2:
                errors.append({"id": mem_id, "error": "无效 ID 格式"})
                continue
            mem_type, idx = parts[0], int(parts[1])
            table = "fact_memories" if mem_type == "fact" else "preference_memories"
            result = self.store.delete_memory(table, idx)
            if result:
                deleted += 1
            else:
                errors.append({"id": mem_id, "error": "记忆不存在"})

        self._send_json({"success": True, "deleted": deleted, "errors": errors})

    def _handle_get_timeline(self):
        """Return memories grouped by date (timeline view)."""
        all_data = self.store.get_all_memories()
        all_mems = []
        for m in all_data.get("fact_memories", []):
            all_mems.append({**m, "type": "fact"})
        for m in all_data.get("preference_memories", []):
            all_mems.append({**m, "type": "preference"})

        # Group by date
        timeline = {}
        for m in all_mems:
            ts = m.get("timestamp", 0)
            if ts:
                date_key = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
                if date_key not in timeline:
                    timeline[date_key] = {"date": date_key, "count": 0, "items": []}
                timeline[date_key]["count"] += 1
                timeline[date_key]["items"].append({
                    "id": f"{m['type'][0:4]}_{all_mems.index(m)}",
                    "type": m["type"],
                    "text": m["text"],
                    "timestamp": ts,
                    "source": m.get("source", "extract"),
                })

        # Sort by date descending
        sorted_timeline = sorted(timeline.values(), key=lambda x: x["date"], reverse=True)

        # Limit to last 30 days
        cutoff = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
        sorted_timeline = [d for d in sorted_timeline if d["date"] >= cutoff]

        self._send_json({"timeline": sorted_timeline, "total_days": len(sorted_timeline)})

    def _handle_get_memories_stats(self):
        """Return memory statistics: by type, by source, by month."""
        all_data = self.store.get_all_memories()
        facts = all_data.get("fact_memories", [])
        prefs = all_data.get("preference_memories", [])

        # By source
        by_source = {}
        by_month = {}
        for m in facts + prefs:
            src = m.get("source", "extract")
            by_source[src] = by_source.get(src, 0) + 1

            ts = m.get("timestamp", 0)
            if ts:
                month = datetime.fromtimestamp(ts).strftime("%Y-%m")
                by_month[month] = by_month.get(month, 0) + 1

        self._send_json({
            "total": len(facts) + len(prefs),
            "fact_count": len(facts),
            "preference_count": len(prefs),
            "by_source": by_source,
            "by_month": dict(sorted(by_month.items())),
        })

    def _handle_add_request(self):
        """Record a request log entry."""
        body = self._read_body()
        request_log = {
            "timestamp": time.time(),
            "type": body.get("type", "conversation"),
            "user_text": body.get("user_text", ""),
            "reply_text": body.get("reply_text", ""),
            "status": body.get("status", "success"),
            "elapsed_ms": body.get("elapsed_ms", 0),
            "memory_type": body.get("memory_type", ""),
            "emotion": body.get("emotion", ""),
        }
        # Append to request log file
        log_path = os.path.join(self.store.storage_path.replace(".db", ""), "request_log.json")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        try:
            if os.path.exists(log_path):
                with open(log_path, "r", encoding="utf-8") as f:
                    logs = json.load(f)
            else:
                logs = []
            logs.append(request_log)
            # Keep last 1000 entries
            logs = logs[-1000:]
            with open(log_path, "w", encoding="utf-8") as f:
                json.dump(logs, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
        self._send_json({"success": True})

    def _handle_get_requests(self, qs):
        """Get request log entries."""
        log_path = os.path.join(self.store.storage_path.replace(".db", ""), "request_log.json")
        if not os.path.exists(log_path):
            return self._send_json({"total": 0, "data": []})

        try:
            with open(log_path, "r", encoding="utf-8") as f:
                logs = json.load(f)
        except Exception:
            return self._send_json({"total": 0, "data": []})

        # Filter by type
        req_type = qs.get("type", [None])[0]
        if req_type:
            logs = [l for l in logs if l.get("type") == req_type]

        # Filter by status
        status = qs.get("status", [None])[0]
        if status:
            logs = [l for l in logs if l.get("status") == status]

        # Pagination
        page = int(qs.get("page", [1])[0])
        page_size = int(qs.get("page_size", [50])[0])
        total = len(logs)
        logs = logs[-page_size * page:][:page_size]
        logs.reverse()  # Most recent first

        self._send_json({
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": max(1, (total + page_size - 1) // page_size),
            "data": logs,
        })


# ============================================================
# Main
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="Memory Management Web Server")
    parser.add_argument("--port", type=int, default=8080, help="Server port (default: 8080)")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--user-id", type=str, default="default", help="User ID (default: default)")
    parser.add_argument("--storage-dir", type=str, default=None, help="Storage directory")
    parser.add_argument("--memos-base-url", type=str, default=None, help="MemOS API base URL")
    parser.add_argument("--memos-api-key", type=str, default=None, help="MemOS API key")
    args = parser.parse_args()

    # Initialize storage (default: robot_llm_node/local_memory/)
    if args.storage_dir is None:
        args.storage_dir = os.path.abspath(os.path.join(VIEW_DIR, "..", "local_memory"))

    # MemOS 配置优先级：环境变量 > CLI > llm.yaml
    memos_base_url = os.environ.get("MEMOS_BASE_URL") or args.memos_base_url or ""
    memos_api_key = os.environ.get("MEMOS_API_KEY") or args.memos_api_key or ""
    memos_user_id = os.environ.get("MEMOS_USER_ID") or args.user_id

    if not memos_base_url or not memos_api_key:
        yaml_path = os.path.join(VIEW_DIR, "..", "config", "llm.yaml")
        if os.path.exists(yaml_path):
            try:
                import yaml
                with open(yaml_path, "r", encoding="utf-8") as f:
                    config = yaml.safe_load(f)
                # YAML key is "/**" (the colon in the file is syntax, not part of key)
                params = config.get("/**", {}).get("ros__parameters", {})
                if not memos_base_url:
                    memos_base_url = params.get("memos_base_url", "")
                if not memos_api_key:
                    memos_api_key = params.get("memos_api_key", "")
                if memos_user_id == "default":
                    memos_user_id = params.get("memos_user_id", args.user_id)
            except Exception:
                pass

    store = LocalMemoryStore(user_id=memos_user_id, storage_dir=args.storage_dir)

    # 从 MemOS 云端导入到 SQLite（仅在数据库为空时执行）
    if memos_base_url and memos_api_key:
        result = store.migrate_from_cloud(memos_base_url, memos_api_key)
        if result["status"] == "ok":
            print(f"  云端导入: +{result['facts']} 事实, +{result['prefs']} 偏好")
        elif result["status"] == "skipped":
            print(f"  云端导入: 跳过 ({result.get('reason', '已有数据')})")
        else:
            print(f"  云端导入: 失败 ({result.get('reason', '未知错误')})")

    # 清理系统/角色内容（不应作为记忆存储）
    cleaned = store.clean_system_content()
    if cleaned > 0:
        print(f"  内容清理: 移除 {cleaned} 条系统/角色内容")

    # 重建关键词索引（jieba 分词替换旧 bigram）
    updated = store.regenerate_keywords()
    print(f"  关键词重建: 更新 {updated} 条记忆")

    # MemoryManager is optional (only needed for sync operations)
    manager = None

    # Setup handler
    MemoryHandler.store = store
    MemoryHandler.manager = manager
    MemoryHandler.visit_tracker = VisitTracker(storage_dir=args.storage_dir)
    MemoryHandler.focus_analyzer = FocusAnalyzer
    MemoryHandler.memos_base_url = memos_base_url
    MemoryHandler.memos_api_key = memos_api_key
    MemoryHandler.memos_user_id = memos_user_id

    # Serve static files from view directory
    os.chdir(VIEW_DIR)

    server = ThreadingHTTPServer((args.host, args.port), MemoryHandler)
    server.allow_reuse_address = True
    print(f"\n{'='*60}")
    print(f"  Memory Management Dashboard")
    print(f"{'='*60}")
    print(f"  URL:       http://{args.host}:{args.port}")
    print(f"  Storage:   {args.storage_dir}")
    print(f"  User ID:   {memos_user_id}")
    print(f"  Memories:  {store.get_stats()['total']}条")
    memos_status = "已配置" if memos_base_url and memos_api_key else "未配置 (仅本地功能)"
    print(f"  MemOS:     {memos_status}")
    print(f"{'='*60}\n")
    print("Press Ctrl+C to stop\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
        server.shutdown()


if __name__ == "__main__":
    main()
