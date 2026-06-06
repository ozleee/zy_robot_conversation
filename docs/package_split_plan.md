# Robot Conversation 拆包计划

## 目标

将原先单一的 `robot_conversation` 大包拆成：

1. `robot_conversation_common`
   放公共 Python 模块和通用工具。
2. `robot_conversation_bringup`
   放总 launch 和场景级编排。
3. 各节点独立包
   每个可运行节点单独维护自己的 `package.xml`、`setup.py`、`launch/`、`config/`。

这样后续每个人可以只复制和维护自己负责的节点包，同时公共协议和工具保持单一来源，避免多人各自复制后逐步漂移。

## 包划分

### 公共包

- `robot_conversation_common`
  - `monitor_protocol.py`
  - `utils/emoji.py`
  - `utils/ten_turn_detection.py`
  - `utils/memory_process.py`

### bringup 包

- `robot_conversation_bringup`
  - 总 pipeline launch
  - 场景级参数和文档

### 节点包

- `robot_mic_node`
- `robot_vad_node`
- `robot_asr_node`
- `robot_llm_node`
- `robot_tts_node`
- `robot_avatar_stream_node`
- `robot_avatar_player_node`
- `robot_web_monitor_node`

## 拆分原则

1. 每个节点包必须可以单独 `ros2 launch`。
2. 公共代码只保留一份，不在各节点包里复制。
3. 总编排只放到 `bringup`，节点包只管理自己。
4. 不再保留旧 `robot_conversation` 兼容包，直接以拆分后的独立包作为唯一实现。

## 当前状态

当前代码已完成以下拆分：

1. `robot_conversation_common`
2. `robot_conversation_bringup`
3. `robot_mic_node`
4. `robot_vad_node`
5. `robot_asr_node`
6. `robot_llm_node`
7. `robot_tts_node`
8. `robot_avatar_stream_node`
9. `robot_avatar_player_node`
10. `robot_web_monitor_node`

总 launch 已切换到 `robot_conversation_bringup`，各节点均从独立包启动。

## 约定

### topic 命名先保持兼容

当前拆包后 topic 命名保持兼容，仍沿用：

- `audio_data`
- `/vad/speech_pcm`
- `/vad/event`
- `/asr/text`
- `/asr/partial_text`
- `/tts/text`
- `/vlm/interrupt`
- `tts_data`
- `tts_status`
- `clear_audio_buffer`
- `/avatar/stream`
- `/monitor/events`

### 参数管理

各节点参数统一放在各自包的 `config/*.yaml`。

## 完成标准

当前版本应满足：

1. `robot_conversation_common` 可被各节点包依赖
2. 各节点包可单独构建、单独 launch
3. `robot_conversation_bringup` 可启动完整 pipeline
4. 工作区中不再包含旧 `robot_conversation` 包
