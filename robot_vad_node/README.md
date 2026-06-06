# robot_vad_node 模块说明

`robot_vad_node` 用于从连续麦克风流中检测语音段，输出“是否在说话”事件和有效语音 PCM。

## 1. 功能概览

- 优先使用 Silero VAD，失败时回退到 WebRTC VAD
- 对输入音频做缓存与定长分帧
- 发布语音开始/结束事件
- 输出裁切后的语音片段供 ASR 使用

## 2. 目录结构

```text
robot_vad_node
├── config/vad.yaml
├── launch/vad.launch.py
├── robot_vad_node/imp_vad_node.py
├── package.xml
└── setup.py
```

## 3. 节点入口

- 可执行名：`imp_vad_mode`
- 入口函数：`robot_vad_node.imp_vad_node:main`
- 节点名：`imp_vad_node`

## 4. 输入输出接口

- 订阅 `audio_data`
- 发布 `/vad/speech_pcm`
- 发布 `/vad/event`（`Bool`，`true/false` 表示进入或退出说话状态）

主要参数：

- `sample_rate`：默认 `16000`
- `threshold`：默认 `0.95`
- `pre_speech_ms` / `post_speech_ms`
- `trigger_consecutive_frames`
- `use_silero`

## 5. 启动方式

```bash
ros2 launch robot_vad_node vad.launch.py
```

