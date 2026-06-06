# robot_asr_node 模块说明

`robot_asr_node` 是语音识别模块，基于 SenseVoice 对 VAD 裁切后的语音做离线识别，并向后续对话模块发布文本。

## 1. 功能概览

- 订阅 `/vad/speech_pcm` 和 `/vad/event`
- 使用 `SenseVoiceSmall` 做识别
- 识别结束后发布 `/asr/text`
- 可选发布 `/asr/partial_text`
- 默认保留最近录音片段，便于回放与排障

## 2. 目录结构

```text
robot_asr_node
├── config/asr.yaml
├── launch/asr.launch.py
├── robot_asr_node/asr_node.py
├── robot_asr_node/checkpoints/SenseVoiceSmall/
├── package.xml
└── setup.py
```

## 3. 节点入口

- 可执行名：`asr_node`
- 入口函数：`robot_asr_node.asr_node:main`
- 节点名：`asr_node`

## 4. 输入输出接口

- 订阅 `/vad/speech_pcm`
- 订阅 `/vad/event`
- 发布 `/asr/text`
- 发布 `/asr/partial_text`
- 发布 `/monitor/events`

`/asr/text` 默认使用 JSON 字符串，包含：

```json
{"requestid":"...","text":"你好","source":"voice"}
```

## 5. 启动方式

```bash
ros2 launch robot_asr_node asr.launch.py
```

