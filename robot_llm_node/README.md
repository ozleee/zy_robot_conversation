# robot_llm_node 模块说明

`robot_llm_node` 是机器人对话系统的核心 LLM 节点，负责将 ASR 文本送入大模型，按流式分段策略输出给 TTS，并集成记忆检索、共情响应和可视化记忆管理功能。

## 1. 功能概览

### 1.1 流式对话

- 订阅 `/asr/text` 接收语音识别文本
- 调用兼容 OpenAI 接口的大模型服务
- 按字符预算与标点策略分段输出 `/tts/text`
- 支持图像输入缓存，适配多模态模型
- 在请求切换时发布 `/vlm/interrupt`
- 发布全链路监控事件到 `/monitor/events`
- Tool Mode 支持外部 Agent 调度

### 1.2 记忆系统

**三层架构** — 本地 SQLite → 云端 MemOS → 查询缓存，按配置灵活组合：

| 模式 | 说明 | 延时 |
|------|------|------|
| `local` | 仅本地 SQLite，不依赖网络 | <1ms |
| `both` | 本地优先，未命中跳过云端（避免超时阻塞） | <1ms（本地命中） |
| `cloud` | 仅 MemOS 云端语义检索 | ~200-500ms |

- **本地存储**：SQLite 数据库（WAL 模式），关键词匹配检索，平均 <1ms
- **去重策略**：Jaccard 相似度（阈值 0.75），保留更新记忆
- **后台同步**：定时同步（30 分钟），云端数据直接写入 SQLite
- **异步提取**：后台线程提取记忆，不阻塞回复
- **精准触发**：首轮跳过 + 个人相关信号词检测 + 拒识过滤
- **Gate 并行**：拒识/意图/记忆搜索并行执行，Gate 延迟 = max(三者)
  - 拒识 + 意图：~164ms
  - 记忆检索（本地）：<1ms

### 1.3 共情响应

- 基于关键词的情绪检测（happy / sad / tired / lonely / angry / calm）
- 情绪驱动的 System Prompt 增强
- 可配置共情风格（gentle / enthusiastic / calm）
- 7 维度共情质量评估（emotional_resonance, appropriateness, personalization, naturalness, warmth, proactiveness, emotional_guidance）

### 1.4 记忆管理面板

浏览器访问的专业可视化看板，支持：

- 记忆 CRUD：查看 / 添加 / 编辑 / 删除（事实 + 偏好）
- 搜索与过滤：关键词搜索 + 类型筛选 + 分页
- 访问量统计：30 天趋势图 + 日均访问量
- 关注领域分析：TOP 10 关键词 + 高频词云
- 最近活动：按时间线展示记忆变更
- 一键同步 / 去重

## 2. 目录结构

```text
robot_llm_node/
├── config/
│   └── llm.yaml                          # 全部配置（LLM/记忆/共情/MemOS）
├── launch/
│   └── llm.launch.py                     # ROS2 launch 文件
├── robot_llm_node/
│   ├── __init__.py
│   ├── llm_streamer_node.py              # 主节点（~1400 行）
│   ├── conversation_profiles.py          # System Prompt 集中配置
│   └── utils/                            # 解耦工具模块
│       ├── __init__.py
│       ├── memory.py                     # 记忆管理（本地+云端+同步）
│       ├── empathy.py                    # 情绪检测 + 共情 Prompt
│       └── empathy_benchmarks.py         # 共情质量评测基准
├── local_memory/                         # 本地记忆存储目录（可配置）
│   └── memories_{user_id}.db
├── view/
│   ├── index.html                        # 记忆管理面板前端
│   └── memory_server.py                  # 记忆管理 HTTP 服务器
├── test/
│   ├── test_companion_e2e.py             # 端到端测试（含共情评测）
│   └── test_memory_with_ros2.py          # 记忆模块 ROS2 测试
├── package.xml
└── setup.py
```

## 3. 节点入口

- 可执行名：`vlm_node`
- 入口函数：`robot_llm_node.llm_streamer_node:main`
- 节点名：`llm_streamer_node`

## 4. 输入输出接口

### Topic

| 方向 | Topic | 类型 | 说明 |
|------|-------|------|------|
| 订阅 | `/asr/text` | String | ASR 识别文本输入 |
| 订阅 | `/camera/image` | Image | 相机图像输入 |
| 发布 | `/tts/text` | String | TTS 文本输出（流式分段） |
| 发布 | `/vlm/interrupt` | String | 中断消息（新轮切换） |
| 发布 | `/monitor/events` | String | 全链路监控事件 |

### 主要 ROS 参数

详见 `config/llm.yaml`。

## 5. 配置说明

### 5.1 LLM 服务

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `base_url` | `http://192.168.150.2:8003/v1` | 大模型 API 地址 |
| `api_key` | `token_vlm` | API 密钥 |
| `model` | `Qwen3.5-9B` | 模型名称 |
| `max_tokens` | `80` | 最大生成 token 数 |
| `char_budget` | `1000` | 上下文字符预算 |
| `conversation_profile` | `zh` | 对话配置名 |

### 5.2 分段策略

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `seg_min` | `2` | 最小分段字符数 |
| `seg_soft` | `8` | 软分段目标字符数 |
| `seg_max` | `25` | 最大分段字符数 |
| `timeout_soft` | `0.6` | 软超时（秒） |
| `timeout_hard` | `1.2` | 硬超时（秒） |

### 5.3 记忆系统

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `enable_memory` | `true` | 启用记忆功能 |
| `memory_mode` | `both` | 记忆模式：both / local / cloud |
| `memory_storage_dir` | `local_memory` | 本地记忆存储目录（相对 robot_llm_node 包目录） |
| `memory_timeout_s` | `0.5` | 云端检索超时（秒） |
| `memory_skip_first_turn` | `true` | 首轮跳过记忆检索 |
| `memory_max_local` | `500` | 本地记忆最大条数（事实+偏好各 500） |
| `memory_dedup_threshold` | `0.75` | 去重相似度阈值（Jaccard） |
| `memory_min_score` | `0.5` | 本地记忆搜索最低分数阈值（越高越严格） |
| `memory_score_floor` | `0.55` | 记忆结果二次过滤分数底线 |
| `memory_min_docs` | `2` | 至少 N 条达标记忆才注入 prompt |

#### MemOS 云端配置

| 参数 | 说明 |
|------|------|
| `memos_base_url` | MemOS API 地址 |
| `memos_api_key` | MemOS API 密钥 |
| `memos_user_id` | 用户标识 |

#### 后台同步

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `enable_memory_sync` | `true` | 启用后台同步 |
| `memory_sync_direction` | `cloud_to_local` | 同步方向：cloud_to_local / bidirectional |
| `memory_sync_interval_s` | `1800` | 同步间隔（秒），默认 30 分钟 |

#### 触发控制

- `memory_skip_keywords`：跳过记忆的关键词（你好、谢谢、再见等）
- `memory_personal_signals`：个人相关信号词（我、我的、上次、记得等），仅命中时才触发检索

### 5.4 共情配置

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `enable_empathy` | `true` | 启用共情响应 |
| `empathy_style` | `gentle` | 共情风格：gentle / enthusiastic / calm |

### 5.5 记忆存储路径

本地记忆使用 SQLite 数据库存储在 `robot_llm_node/local_memory/` 目录下，文件名格式为 `memories_{user_id}.db`。

可在 `llm.yaml` 中修改 `memory_storage_dir`：

```yaml
# 相对路径（相对于 robot_llm_node 包目录）
memory_storage_dir: "local_memory"

# 或绝对路径
memory_storage_dir: "/data/memories/"
```

## 6. 启动方式

### 6.1 ROS2 节点

```bash
ros2 launch robot_llm_node llm.launch.py
```

### 6.2 记忆管理面板

```bash
cd robot_llm_node/view
python3 memory_server.py [--port 8080] [--host 0.0.0.0] [--user-id default]
```

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--port` | `8080` | HTTP 端口 |
| `--host` | `0.0.0.0` | 绑定地址 |
| `--user-id` | `default` | 用户标识 |
| `--storage-dir` | 自动解析 | 存储目录（默认与 llm.yaml 一致） |

启动后访问 `http://<host>:8080` 打开记忆管理面板。

### 6.3 完整启动脚本

```bash
# 带 TTS 音频输出
bash run_pipeline_flashhead_facexformer_stream_wake_tts_audio.sh

# 带 Web 文本+TTS
bash run_pipeline_flashhead_facexformer_web_text_tts_audio.sh
```

## 7. 测试

```bash
# 端到端测试（含共情评测）
cd robot_llm_node/test
python3 test_companion_e2e.py

# 记忆模块测试
python3 test_memory_with_ros2.py
```

## 8. 架构设计

### 8.1 流式对话流程

```
ASR → /asr/text → llm_streamer_node → /tts/text → TTS
                          │
              ┌───────────┼───────────┐
              ▼           ▼           ▼
        MemoryManager  EmpathyManager  ConversationProfiles
              │           │
              ▼           ▼
        LocalStore(SQLite)  System Prompt
        (<1ms)              (+empathy)
              │
        Background Sync (30min, cloud→SQLite)
              │
        Visit Tracker → Dashboard (port 8080)
```

### 8.2 Gate 并行模型

```
用户输入
  │
  ├── 拒识判断 ─────┐
  ├── 意图判断 ─────┤  并行执行 (ThreadPoolExecutor)
  ├── 记忆检索 ─────┤
  │                 │
  └── Gate 总延迟 = max(三者)
                    │
              VLM 流式生成 → 分段发布 /tts/text
```
