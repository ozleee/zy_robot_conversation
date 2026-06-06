# robot_conversation_bringup 模块说明

`robot_conversation_bringup` 是本工作区的统一启动包，用于把多个节点按预设组合拉起。

## 1. 功能概览

- 提供完整语音对话链路 launch
- 提供网页文本调试链路 launch
- 统一引用各包配置文件

## 2. 目录结构

```text
robot_conversation_bringup
├── launch/
│   ├── pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py
│   └── pipeline_flashhead_facexformer_web_text_tts_pcm.launch.py
├── package.xml
└── setup.py
```

## 3. 启动入口

主要 launch：

- `pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py`
  - 语音链路：`mic + vad + asr + llm + tts + avatar_stream + avatar_player`
- `pipeline_flashhead_facexformer_web_text_tts_pcm.launch.py`
  - 文本链路：`llm + tts + avatar_stream + avatar_player`
  - 环境变量 `ENABLE_WEB_MONITOR_UI=true` 时附带启动 `robot_web_monitor_node`

## 4. 启动方式

完整语音链路：

```bash
ros2 launch robot_conversation_bringup \
  pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py
```

网页文本链路：

```bash
ENABLE_WEB_MONITOR_UI=true \
ros2 launch robot_conversation_bringup \
  pipeline_flashhead_facexformer_web_text_tts_pcm.launch.py
```

