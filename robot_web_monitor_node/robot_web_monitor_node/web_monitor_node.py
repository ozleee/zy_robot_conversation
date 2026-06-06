import json
import threading

import rclpy
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from std_msgs.msg import String

from robot_conversation_common.monitor_protocol import build_asr_payload, build_monitor_event
from robot_web_monitor_node.web_monitor_state import MonitorStateStore


HTML_PAGE = """<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>Robot Conversation Monitor</title>
    <style>
      :root {
        --bg: #f4efe6;
        --panel: rgba(255, 252, 246, 0.92);
        --line: #d9cbb6;
        --text: #2d241a;
        --muted: #6a5a48;
        --accent: #b6512d;
        --accent-strong: #7f3014;
        --user: #f1d7be;
        --assistant: #e7efe2;
        --shadow: 0 18px 48px rgba(63, 39, 16, 0.12);
        font-family: "Noto Sans SC", "PingFang SC", sans-serif;
      }
      * { box-sizing: border-box; }
      body {
        margin: 0;
        background:
          radial-gradient(circle at top left, rgba(223, 146, 98, 0.25), transparent 30%),
          linear-gradient(180deg, #f7f1e8 0%, #efe5d6 100%);
        color: var(--text);
        overflow: hidden;
      }
      .shell {
        height: 100vh;
        padding: 20px;
        display: grid;
        grid-template-rows: auto 1fr;
      }
      .topbar {
        display: flex;
        justify-content: space-between;
        gap: 16px;
        align-items: end;
        margin-bottom: 20px;
      }
      .topbar h1 { margin: 0; font-size: 32px; letter-spacing: -0.02em; }
      .topbar p { margin: 8px 0 0; color: var(--muted); }
      .controls { display: flex; gap: 12px; align-items: end; flex-wrap: wrap; }
      .status {
        padding: 10px 14px;
        border-radius: 999px;
        background: rgba(255,255,255,0.76);
        border: 1px solid var(--line);
        color: var(--muted);
        font-size: 14px;
      }
      .layout {
        display: grid;
        grid-template-columns: 1.25fr 0.95fr;
        gap: 20px;
        min-height: 0;
      }
      .panel {
        background: var(--panel);
        border: 1px solid rgba(217, 203, 182, 0.9);
        border-radius: 24px;
        box-shadow: var(--shadow);
        backdrop-filter: blur(10px);
      }
      .panel-header { padding: 18px 20px 0; }
      .panel-header h2, .monitor-block h3 { margin: 0; }
      .chat-panel {
        display: grid;
        grid-template-rows: auto 1fr auto;
        min-height: 0;
        height: 100%;
      }
      .chat-messages {
        padding: 20px;
        display: flex;
        flex-direction: column;
        gap: 14px;
        overflow-y: auto;
      }
      .turn-card {
        display: grid;
        gap: 10px;
        border: 1px solid rgba(217, 203, 182, 0.7);
        border-radius: 18px;
        padding: 14px;
        background: rgba(255, 255, 255, 0.5);
      }
      .turn-head {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 12px;
        color: var(--muted);
        font-size: 13px;
      }
      .bubble {
        max-width: 78%;
        padding: 14px 16px;
        border-radius: 18px;
        line-height: 1.55;
        white-space: pre-wrap;
      }
      .bubble.user { align-self: flex-end; background: var(--user); }
      .bubble.assistant { align-self: flex-start; background: var(--assistant); }
      .composer {
        padding: 16px 20px 20px;
        border-top: 1px solid rgba(217, 203, 182, 0.7);
      }
      textarea, button {
        font: inherit;
      }
      textarea {
        width: 100%;
        border: 1px solid var(--line);
        border-radius: 14px;
        padding: 12px 14px;
        background: rgba(255, 255, 255, 0.86);
        color: var(--text);
        min-height: 108px;
        resize: vertical;
      }
      .composer-actions {
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-top: 12px;
      }
      .composer-hint { font-size: 13px; color: var(--muted); }
      button {
        border: none;
        border-radius: 14px;
        background: linear-gradient(135deg, var(--accent) 0%, var(--accent-strong) 100%);
        color: white;
        padding: 12px 16px;
        cursor: pointer;
        box-shadow: var(--shadow);
      }
      .monitor-panel {
        padding: 18px 20px 20px;
        display: grid;
        grid-template-rows: auto 1fr;
        min-height: 0;
      }
      .monitor-sections {
        display: grid;
        gap: 16px;
        margin-top: 12px;
        overflow-y: auto;
        min-height: 0;
        padding-right: 4px;
      }
      .monitor-block {
        border: 1px solid rgba(217, 203, 182, 0.8);
        border-radius: 18px;
        padding: 16px;
        background: rgba(255, 255, 255, 0.66);
      }
      .metrics-grid {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 10px;
      }
      .metric {
        padding: 10px 12px;
        border-radius: 12px;
        background: rgba(244, 239, 230, 0.9);
      }
      .metric.highlight {
        background: linear-gradient(135deg, rgba(182, 81, 45, 0.15), rgba(127, 48, 20, 0.2));
        border: 1px solid rgba(182, 81, 45, 0.25);
      }
      .metric-label {
        display: block;
        font-size: 12px;
        color: var(--muted);
      }
      .metric-value {
        display: block;
        font-size: 18px;
        font-weight: 700;
        margin-top: 4px;
      }
      .metric.highlight .metric-value { font-size: 24px; color: var(--accent-strong); }
      .log-list {
        display: grid;
        gap: 10px;
        max-height: 280px;
        overflow: auto;
      }
      .input-list {
        display: grid;
        gap: 10px;
      }
      .input-item {
        padding: 12px;
        border-radius: 12px;
        background: rgba(244, 239, 230, 0.9);
      }
      .input-title {
        display: block;
        margin-bottom: 8px;
        font-size: 12px;
        font-weight: 700;
        color: var(--muted);
        letter-spacing: 0.02em;
      }
      .input-text {
        margin: 0;
        font-size: 13px;
        line-height: 1.5;
        white-space: pre-wrap;
        word-break: break-word;
      }
      .device-grid {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: 10px;
      }
      .log-item {
        padding: 10px 12px;
        border-radius: 12px;
        background: rgba(244, 239, 230, 0.9);
        font-size: 13px;
        line-height: 1.45;
        white-space: pre-wrap;
        word-break: break-word;
      }
      .device-item {
        padding: 6px 8px;
        line-height: 0.95;
      }
      .device-item div {
        margin: 0;
      }
      .device-name {
        display: block;
        margin: 2px 0 3px;
        font-size: 22px;
        font-weight: 800;
        color: var(--accent-strong);
        line-height: 0.95;
      }
      .device-title {
        display: block;
        margin-bottom: 2px;
        font-size: 22px;
        font-weight: 800;
        color: var(--accent-strong);
        line-height: 0.95;
      }
      .rid {
        color: var(--muted);
        font-size: 12px;
        word-break: break-all;
      }
      .empty {
        color: var(--muted);
        font-size: 14px;
      }
      .badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 8px 18px;
        border-radius: 999px;
        background: #f5e3d9;
        color: #8c4c2d;
        font-size: 20px;
        font-weight: 800;
        letter-spacing: 0.02em;
        line-height: 1;
      }
      .ok { background: rgba(47,125,87,0.12); color: #2f7d57; }
      .bad { background: rgba(184,67,67,0.12); color: #b84343; }
      .warn { background: rgba(183,121,31,0.12); color: #b7791f; }
      .turn-item {
        padding: 8px 10px;
        line-height: 1.2;
      }
      .turn-item div {
        margin: 1px 0;
      }
      @media (max-width: 960px) {
        body { overflow: auto; }
        .shell { height: auto; min-height: 100vh; }
        .layout { grid-template-columns: 1fr; }
        .device-grid { grid-template-columns: 1fr; }
      }
    </style>
  </head>
  <body>
    <div class="shell">
      <header class="topbar">
        <div>
          <h1>Robot Conversation</h1>
          <p>左侧展示每轮输入输出并支持窗口输入，右侧监控状态耗时，底部保留最近日志。</p>
        </div>
        <div class="controls">
          <div id="status" class="status">连接中</div>
        </div>
      </header>

      <main class="layout">
        <section class="panel chat-panel">
          <div class="panel-header">
            <h2>Conversation</h2>
          </div>
          <div id="chat-messages" class="chat-messages"></div>
          <form id="chat-form" class="composer">
            <textarea id="message-input" placeholder="输入消息，直接按 /asr/text 走后续链路..." rows="4"></textarea>
            <div class="composer-actions">
              <div id="send-result" class="composer-hint">语音输入和页面输入都会显示在左侧。</div>
              <button id="send-button" type="submit">发送</button>
            </div>
          </form>
        </section>

        <aside class="panel monitor-panel">
          <div class="panel-header">
            <h2>Monitor</h2>
          </div>
          <div class="monitor-sections">
            <section class="monitor-block">
              <h3>本轮结果</h3>
              <div id="response-metrics" class="empty">暂无请求</div>
            </section>
            <section class="monitor-block">
              <h3>阶段输入</h3>
              <div id="stage-inputs" class="empty">暂无请求</div>
            </section>
            <section class="monitor-block">
              <h3>音频设备</h3>
              <div id="device-info" class="log-list"></div>
            </section>
            <section class="monitor-block">
              <h3>每轮状态</h3>
              <div id="turn-summary" class="log-list"></div>
            </section>
            <section class="monitor-block">
              <h3>最近日志</h3>
              <div id="response-log" class="log-list"></div>
            </section>
          </div>
        </aside>
      </main>
    </div>

    <script>
      const chatMessages = document.getElementById("chat-messages");
      const chatForm = document.getElementById("chat-form");
      const messageInput = document.getElementById("message-input");
      const sendResult = document.getElementById("send-result");
      const responseMetrics = document.getElementById("response-metrics");
      const stageInputs = document.getElementById("stage-inputs");
      const deviceInfo = document.getElementById("device-info");
      const responseLog = document.getElementById("response-log");
      const turnSummary = document.getElementById("turn-summary");
      const statusEl = document.getElementById("status");
      let lastSnapshotJson = "";
      let latestTurn = null;

      function escapeHtml(value) {
        return String(value || "")
          .replaceAll("&", "&amp;")
          .replaceAll("<", "&lt;")
          .replaceAll(">", "&gt;");
      }

      function fmtMs(value) {
        if (value === null || value === undefined || Number.isNaN(Number(value))) return "-";
        return `${Number(value).toFixed(1)} ms`;
      }

      function fmtDisplayTime(tsMs) {
        if (tsMs === null || tsMs === undefined || Number.isNaN(Number(tsMs))) return "-";
        const date = new Date(Number(tsMs));
        const pad = (value, width = 2) => String(value).padStart(width, "0");
        const tenth = Math.floor(date.getMilliseconds() / 100);
        return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} `
          + `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}.${tenth}`;
      }

      function gateClass(status) {
        const normalized = String(status || "").toLowerCase();
        if (normalized === "recept") return ["接受", "ok"];
        if (normalized === "reject") return ["拒绝", "bad"];
        if (normalized === "nonsense") return ["nonsense", "warn"];
        if (normalized === "stopped") return ["stopped", "warn"];
        return [normalized || "-", ""];
      }

      function turnClass(status) {
        const normalized = String(status || "").toLowerCase();
        if (normalized === "finished") return ["finished", "ok"];
        if (normalized === "unfinished") return ["unfinished", "warn"];
        return [normalized || "-", ""];
      }

      function intentLabel(status) {
        const normalized = String(status || "").toLowerCase();
        if (normalized === "self_intro_request") return "自我介绍";
        if (normalized === "other") return "other";
        return normalized || "-";
      }

      function renderTurns(turns) {
        if (!turns.length) {
          chatMessages.innerHTML = `<div class="empty">暂无对话</div>`;
          turnSummary.innerHTML = `<div class="empty">暂无轮次状态</div>`;
          latestTurn = null;
          return;
        }

        latestTurn = turns[0];
        chatMessages.innerHTML = turns.map((turn) => {
          const [statusLabel, statusClass] = gateClass(turn.gate_status);
          return `
            <div class="turn-card">
              <div class="turn-head">
                <div>${turn.source === "web" ? "网页输入" : "语音输入"} · ${fmtDisplayTime(turn.updated_ts_ms)}</div>
                <div class="badge ${statusClass}">${statusLabel}</div>
              </div>
              <div class="rid">${escapeHtml(turn.requestid)}</div>
              <div class="bubble user">${escapeHtml(turn.input_text || "")}</div>
              <div class="bubble assistant">${escapeHtml(turn.reply_text || "")}</div>
            </div>
          `;
        }).join("");

        turnSummary.innerHTML = turns.map((turn) => {
          const [statusLabel, statusClass] = gateClass(turn.gate_status);
          const [turnLabel] = turnClass(turn.turn_result);
          return `
            <div class="log-item turn-item">
              <div><strong>${turn.source === "web" ? "网页" : "语音"}</strong> <span class="badge ${statusClass}">${statusLabel}</span></div>
              <div class="rid">${escapeHtml(turn.requestid)}</div>
              <div>轮次: ${escapeHtml(turnLabel)}</div>
              <div>意图: ${escapeHtml(intentLabel(turn.intent))}</div>
              <div>ASR: ${fmtMs(turn.asr_elapsed_ms)}</div>
              <div>Gate: ${fmtMs(turn.gate_elapsed_ms)}</div>
              <div>LLM: ${fmtMs(turn.llm_elapsed_ms)}</div>
              <div>TTS首包: ${fmtMs(turn.tts_first_packet_ms)}</div>
              <div>DualTalk满50帧: ${fmtMs(turn.dualtalk_window_ready_ms)}</div>
              <div>DualTalk请求首包: ${fmtMs(turn.dualtalk_request_first_packet_ms)}</div>
              <div>DualTalk总首包: ${fmtMs(turn.dualtalk_first_packet_ms)}</div>
              <div>FlashHead首包: ${fmtMs(turn.flashhead_first_packet_ms)}</div>
              <div>首音频帧: ${fmtMs(turn.request_to_first_audio_evt_ms)}</div>
              <div>首姿态帧: ${fmtMs(turn.request_to_first_pose_evt_ms)}</div>
              <div>首播: ${fmtMs(turn.request_to_play_start_ms)}</div>
              <div>ASR到首播: ${fmtMs(turn.asr_to_playback_ms)}</div>
              <div>模式: ${escapeHtml(turn.llm_mode || "-")}</div>
            </div>
          `;
        }).join("");

        chatMessages.scrollTop = 0;
      }

      function renderMetrics(turn) {
        if (!turn) {
          responseMetrics.innerHTML = `<div class="empty">暂无请求</div>`;
          return;
        }
        const [turnLabel] = turnClass(turn.turn_result);
        const [statusLabel] = gateClass(turn.gate_status);
        responseMetrics.innerHTML = `
          <div class="metrics-grid">
            <div class="metric highlight"><span class="metric-label">轮次</span><span class="metric-value">${escapeHtml(turnLabel)}</span></div>
            <div class="metric highlight"><span class="metric-label">拒识</span><span class="metric-value">${escapeHtml(statusLabel)}</span></div>
            <div class="metric highlight"><span class="metric-label">意图</span><span class="metric-value">${escapeHtml(intentLabel(turn.intent))}</span></div>
            <div class="metric highlight"><span class="metric-label">source</span><span class="metric-value">${escapeHtml(turn.source || "-")}</span></div>
            <div class="metric"><span class="metric-label">ASR</span><span class="metric-value">${fmtMs(turn.asr_elapsed_ms)}</span></div>
            <div class="metric"><span class="metric-label">Gate</span><span class="metric-value">${fmtMs(turn.gate_elapsed_ms)}</span></div>
            <div class="metric"><span class="metric-label">LLM</span><span class="metric-value">${fmtMs(turn.llm_elapsed_ms)}</span></div>
            <div class="metric"><span class="metric-label">TTS首包</span><span class="metric-value">${fmtMs(turn.tts_first_packet_ms)}</span></div>
            <div class="metric"><span class="metric-label">DualTalk满50帧</span><span class="metric-value">${fmtMs(turn.dualtalk_window_ready_ms)}</span></div>
            <div class="metric"><span class="metric-label">DualTalk请求首包</span><span class="metric-value">${fmtMs(turn.dualtalk_request_first_packet_ms)}</span></div>
            <div class="metric"><span class="metric-label">DualTalk总首包</span><span class="metric-value">${fmtMs(turn.dualtalk_first_packet_ms)}</span></div>
            <div class="metric"><span class="metric-label">FlashHead首包</span><span class="metric-value">${fmtMs(turn.flashhead_first_packet_ms)}</span></div>
            <div class="metric"><span class="metric-label">首音频帧</span><span class="metric-value">${fmtMs(turn.request_to_first_audio_evt_ms)}</span></div>
            <div class="metric"><span class="metric-label">首姿态帧</span><span class="metric-value">${fmtMs(turn.request_to_first_pose_evt_ms)}</span></div>
            <div class="metric"><span class="metric-label">首播</span><span class="metric-value">${fmtMs(turn.request_to_play_start_ms)}</span></div>
            <div class="metric"><span class="metric-label">ASR到首播</span><span class="metric-value">${fmtMs(turn.asr_to_playback_ms)}</span></div>
            <div class="metric"><span class="metric-label">LLM模式</span><span class="metric-value">${escapeHtml(turn.llm_mode || "-")}</span></div>
          </div>
        `;
      }

      function renderStageInputs(turn) {
        if (!turn) {
          stageInputs.innerHTML = `<div class="empty">暂无请求</div>`;
          return;
        }
        const items = [
          ["轮次输入", turn.turn_input],
          ["拒识输入", turn.reject_input],
          ["意图输入", turn.intent_input],
          ["大模型输入", turn.llm_input],
        ];
        stageInputs.innerHTML = `
          <div class="input-list">
            ${items.map(([title, value]) => `
              <div class="input-item">
                <span class="input-title">${escapeHtml(title)}</span>
                <pre class="input-text">${escapeHtml(value || "-")}</pre>
              </div>
            `).join("")}
          </div>
        `;
      }

      function renderLogs(events) {
        if (!events.length) {
          responseLog.innerHTML = `<div class="empty">暂无日志</div>`;
          return;
        }
        responseLog.innerHTML = events.slice().reverse().slice(0, 40).map((event) => `
          <div class="log-item">${escapeHtml(JSON.stringify(event, null, 2))}</div>
        `).join("");
      }

      function renderDevices(devices) {
        const input = devices?.input;
        const output = devices?.output;
        if (!input && !output) {
          deviceInfo.innerHTML = `<div class="empty">暂无设备信息</div>`;
          return;
        }
        const renderDevice = (title, item) => {
          if (!item) {
            return `<div class="log-item device-item"><span class="device-title">${title}</span><div class="empty">暂无</div></div>`;
          }
          return `
            <div class="log-item device-item">
              <span class="device-title">${title}</span>
              <span class="device-name">${escapeHtml(item.name || "-")}</span>
              <div>索引: ${escapeHtml(item.device_index ?? "-")}</div>
              <div>采样率: ${escapeHtml(item.sample_rate ?? "-")} Hz</div>
              <div>通道数: ${escapeHtml(item.channels ?? "-")}</div>
              <div>默认采样率: ${escapeHtml(item.default_samplerate ?? "-")}</div>
            </div>
          `;
        };
        deviceInfo.innerHTML = `<div class="device-grid">${[
          renderDevice("麦克风", input),
          renderDevice("扬声器", output),
        ].join("")}</div>`;
      }

      async function refreshState() {
        try {
          const response = await fetch("/api/state", { cache: "no-store" });
          const snapshot = await response.json();
          const snapshotJson = JSON.stringify(snapshot);
          if (snapshotJson !== lastSnapshotJson) {
            lastSnapshotJson = snapshotJson;
            renderTurns(snapshot.turns || []);
            renderMetrics((snapshot.turns || [])[0] || null);
            renderStageInputs((snapshot.turns || [])[0] || null);
            renderDevices(snapshot.devices || {});
            renderLogs(snapshot.events || []);
          }
          statusEl.textContent = "已连接";
        } catch (error) {
          statusEl.textContent = "刷新失败";
        }
      }

      chatForm.addEventListener("submit", async (event) => {
        event.preventDefault();
        const text = messageInput.value.trim();
        if (!text) return;
        sendResult.textContent = "发送中...";
        try {
          const response = await fetch("/api/send", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text }),
          });
          const payload = await response.json();
          if (!response.ok) throw new Error(payload.detail || "send failed");
          messageInput.value = "";
          sendResult.textContent = `已发送 requestid=${payload.requestid}`;
          await refreshState();
        } catch (error) {
          sendResult.textContent = `发送失败: ${error.message}`;
        }
      });

      messageInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey) {
          event.preventDefault();
          chatForm.requestSubmit();
        }
      });

      refreshState();
      setInterval(refreshState, 1000);
    </script>
  </body>
</html>
"""


class SendMessageRequest(BaseModel):
    text: str


class MonitorBridge(Node):
    def __init__(self):
        super().__init__("web_monitor_bridge")
        self.asr_pub = self.create_publisher(String, "/asr/text", 10)
        self.monitor_pub = self.create_publisher(String, "/monitor/events", 50)
        self.monitor_sub = self.create_subscription(
            String, "/monitor/events", self.on_monitor_event, 50
        )
        self.state_store = MonitorStateStore()

    def on_monitor_event(self, msg: String) -> None:
        try:
            data = json.loads(msg.data)
        except Exception:
            return
        self.state_store.add_event(data)

    def snapshot(self) -> dict:
        return self.state_store.snapshot()

    def publish_web_text(self, text: str) -> dict:
        payload = build_asr_payload(text.strip(), source="web", asr_elapsed_ms=0.0)
        self.asr_pub.publish(String(data=json.dumps(payload, ensure_ascii=False)))
        self.monitor_pub.publish(
            String(
                data=json.dumps(
                    build_monitor_event(
                        "asr_result",
                        payload["requestid"],
                        text=payload["text"],
                        source="web",
                        asr_elapsed_ms=0.0,
                    ),
                    ensure_ascii=False,
                )
            )
        )
        return payload


def create_app(bridge: MonitorBridge) -> FastAPI:
    app = FastAPI()

    @app.get("/")
    async def index():
        return HTMLResponse(HTML_PAGE)

    @app.get("/api/state")
    async def state():
        return bridge.snapshot()

    @app.post("/api/send")
    async def send_message(body: SendMessageRequest):
        text = (body.text or "").strip()
        if not text:
            return JSONResponse({"detail": "text is empty"}, status_code=400)
        payload = bridge.publish_web_text(text)
        return {"ok": True, "requestid": payload["requestid"]}

    return app


def main(args=None):
    rclpy.init(args=args)
    bridge = MonitorBridge()
    host = bridge.declare_parameter("web_host", "0.0.0.0").value
    port = int(bridge.declare_parameter("web_port", 8011).value)

    executor = MultiThreadedExecutor()
    executor.add_node(bridge)
    spin_thread = threading.Thread(target=executor.spin, daemon=True)
    spin_thread.start()

    app = create_app(bridge)
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning", access_log=False)
    finally:
        executor.shutdown()
        bridge.destroy_node()
        rclpy.shutdown()
        spin_thread.join(timeout=1.0)
