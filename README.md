# zy_robot_conversation 工作区说明

`zy_robot_conversation` 是一个面向机器人语音交互场景的 ROS2 工作区，用于把“听见用户说话”到“生成回复并驱动数字人播报”这一整条链路串联起来。项目覆盖了麦克风采音、语音活动检测（VAD）、语音识别（ASR）、大模型对话（LLM）、语音合成（TTS）、数字人口型/姿态流生成、头部动作执行以及 Web 监控调试等关键环节，目标是提供一套可集成、可联调、可拆分运行的机器人对话基础设施。

## 0. 项目介绍

这个工作区的核心定位，不是单一算法模块，而是一套完整的“机器人对话运行时系统”。它将多个独立节点通过 ROS2 topic、launch 和统一配置组织在一起，使机器人能够接收实时语音输入，完成语义理解和文本生成，再把回复转成可播放的音频与数字人动作输出，形成一套端到端的人机交互闭环。

从工程角度看，项目强调三件事：

- 链路完整：覆盖从输入、理解、生成到执行与监控的全流程，而不是只验证某一个模型节点
- 组合灵活：既支持完整语音链路，也支持网页文本直驱、纯音频播放、带数字人或不带数字人的多种运行模式
- 便于联调：提供 bringup、启动脚本、Web 监控页和统一监控事件，方便快速定位问题和验证系统状态

项目适合以下场景：

- 机器人语音对话系统集成与联调
- 数字人播报、头部动作、表情控制链路验证
- 大模型对话能力在 ROS2 系统中的接入与流式输出
- 在没有完整硬件条件时，通过 Web 文本输入替代语音前端进行后链路调试

整体上，这个仓库更偏“系统集成层”而不是“单点算法研究层”。仓库中的各个包分别承担采音、切句、识别、生成、播报和监控职责，通过 `robot_conversation_bringup` 统一拉起，通过根目录脚本快速切换不同运行模式。这样做的好处是：在研发阶段可以单独替换某个环节，在交付阶段也可以按照硬件条件和业务目标裁剪整条链路。

如果从一条典型对话流程来理解本项目，可以概括为：

1. 机器人从麦克风持续接收 PCM 音频流
2. VAD 从连续音频中识别出有效说话片段
3. ASR 将语音片段转换为文本
4. LLM 基于识别文本生成回复，并按流式分段输出
5. TTS 将回复文本合成为可播放的 PCM 音频
6. 数字人流节点根据文本和音频生成播放流
7. 播放节点驱动音频、画面、头部姿态和表情执行
8. Web 监控节点同步展示关键状态，并支持人工注入文本调试

因此，`zy_robot_conversation` 可以被理解为一套面向具身机器人/数字人交互的对话中台工作区：上接传感器输入和文本指令，下接音频播放、头部控制和可视化监控，中间通过可配置的 AI 能力模块完成语义处理与响应生成。

## 1. 功能概览

- 语音输入链路：`audio_data -> /vad/speech_pcm -> /asr/text`
- 对话生成链路：`/asr/text -> /tts/text -> tts_data`
- 数字人链路：`tts_data + /tts/text -> /avatar/stream -> 头部/画面播放`
- Web 调试链路：浏览器页面可直接向 `/asr/text` 注入文本，并展示 `/monitor/events`

## 2. 目录结构

```text
zy_robot_conversation
├── neck_interface
├── robot_mic_node
├── robot_vad_node
├── robot_asr_node
├── robot_llm_node
├── robot_tts_node
├── robot_avatar_stream_node
├── robot_avatar_player_node
├── robot_web_monitor_node
├── robot_conversation_bringup
├── robot_conversation_common
└── docs
```

## 3. 典型数据流

```text
麦克风 -> robot_mic_node -> audio_data
      -> robot_vad_node -> /vad/speech_pcm, /vad/event
      -> robot_asr_node -> /asr/text
      -> robot_llm_node -> /tts/text, /vlm/interrupt
      -> robot_tts_node -> tts_data, tts_status, clear_audio_buffer
      -> robot_avatar_stream_node -> /avatar/stream
      -> robot_avatar_player_node -> /neck/neck_ctrl_command 等执行接口

浏览器 -> robot_web_monitor_node -> /asr/text
全链路状态 -> /monitor/events
```

## 4. 快速启动

```bash
colcon build --symlink-install
source install/setup.bash

ros2 launch robot_conversation_bringup \
  pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py
```

纯网页文本调试链路：

```bash
ENABLE_WEB_MONITOR_UI=true \
ros2 launch robot_conversation_bringup \
  pipeline_flashhead_facexformer_web_text_tts_pcm.launch.py
```

### 4.1 启动脚本

仓库根目录提供了 6 个常用启动脚本，脚本会自动完成以下动作：

- 设置 `ROS_DOMAIN_ID=15`
- 配置 Web 监控相关环境变量
- 清理 `build/`、`install/`、`log/`
- `source` ROS2 环境；其中 `pcm` 类脚本还会额外 `source` 上游控制工作区环境
- 执行 `colcon build --packages-up-to robot_conversation_bringup`
- 启动对应的 bringup launch

建议先按“是否需要头部动作”和“是否需要 ASR / Web 监控”来理解这 6 个脚本。

#### 4.1.1 PCM 类脚本：带数字人流和头部控制

这一类脚本包含 3 个 `pcm` 启动脚本，它们都会走 `avatar_stream -> avatar_player` 链路，不只是播放声音，还会下发头部控制命令。因此它们适合接了头部执行机构、表情系统或数字人播放链路的完整机器人环境。

对应能力：

- 带 TTS PCM 音频输出
- 带数字人流生成与播放
- 会发布头部控制消息，驱动舵机动作
- 依赖上游控制工作区环境：`zy_upper_body_ctrl_bare`

头部控制消息定义来自 `neck_interface/msg/NeckControlCommand.msg`：

```text
# topic: /neck/neck_ctrl_command
uint8 time
uint8 action
int16 neck_pitch
int16 neck_yaw
int16 neck_roll
int16 x
int16 y
int16 z
```

这个消息用于向头部执行侧发送姿态控制指令，其中：

- `action` 用于表示动作类型
- `neck_pitch` / `neck_yaw` / `neck_roll` 用于表示头部俯仰、偏航、横滚
- `x` / `y` / `z` 预留或用于扩展位置控制

如果当前环境没有头部舵机、脖子控制板或对应下游驱动，优先使用后面的 `audio` 类脚本。

#### 1. `run_pipeline_flashhead_facexformer_stream_wake_tts_pcm.sh`

职责：

- 启动完整全流程链路
- 包含麦克风、VAD、ASR、LLM、TTS、数字人流、头像播放
- 默认带 Web 监控页面
- 会发送头部舵机控制消息

使用范围：

- 适合完整机器人联调
- 适合验证真实语音输入到头部动作输出的全闭环
- 适合需要浏览器观察链路状态、同时保留 ASR 前端的场景

对应链路：

```text
mic -> vad -> asr -> llm -> tts -> avatar_stream -> avatar_player
                                     \-> web_monitor(默认开启)
```

使用方式：

```bash
bash run_pipeline_flashhead_facexformer_stream_wake_tts_pcm.sh
```

相关环境变量：

- `ENABLE_WEB_MONITOR_UI`：默认 `true`
- `WEB_MONITOR_HOST`：默认 `0.0.0.0`
- `WEB_MONITOR_PORT`：默认 `8011`

#### 2. `run_pipeline_flashhead_facexformer_stream_wake_tts_pcm_without_web.sh`

职责：

- 启动带 ASR 的完整语音链路
- 不启动网页监控页面
- 保留数字人链路和头部舵机控制

使用范围：

- 适合本地纯语音联调
- 适合不需要浏览器页面、只关注机器人执行效果的环境
- 适合部署时尽量减少额外 Web 进程的场景

对应链路：

```text
mic -> vad -> asr -> llm -> tts -> avatar_stream -> avatar_player
```

使用方式：

```bash
bash run_pipeline_flashhead_facexformer_stream_wake_tts_pcm_without_web.sh
```

说明：

- 该脚本内部固定 `ENABLE_WEB_MONITOR_UI=false`
- 会发送 `/neck/neck_ctrl_command`

#### 3. `run_pipeline_flashhead_facexformer_web_text_tts_pcm.sh`

职责：

- 启动不带 ASR 的网页文本调试链路
- 从网页直接输入文本到 `/asr/text`
- 保留数字人链路和头部舵机控制
- 默认带 Web 监控页面

使用范围：

- 适合前端语音链路还没接好时，单独联调 LLM、TTS 和头部动作
- 适合演示文本驱动数字人播报
- 适合快速验证头部控制消息和数字人输出是否正常

对应链路：

```text
web_input -> llm -> tts -> avatar_stream -> avatar_player
              \-> web_monitor(默认开启)
```

使用方式：

```bash
bash run_pipeline_flashhead_facexformer_web_text_tts_pcm.sh
```

说明：

- 不启动麦克风、VAD、ASR
- 会发送 `/neck/neck_ctrl_command`

#### 4.1.2 Audio 类脚本：只播放音频，不发送头部舵机指令

这一类脚本包含 3 个 `audio` 启动脚本，它们会保留 `robot_avatar_stream_node`，使链路仍然经过数字人流编排层；但最终播放端使用的是 `simple_audio_player_node`，只做音频播放，不走头部控制执行，因此不会发送头部舵机控制消息。

对应能力：

- 带 TTS 音频输出
- 带 `robot_avatar_stream_node` 数字人流编排
- 不发送 `/neck/neck_ctrl_command`
- 不依赖头部控制环境，适合纯音频设备或桌面调试

#### 4. `run_pipeline_flashhead_facexformer_web_text_tts_audio.sh`

职责：

- 启动不带 ASR 的网页文本调试链路
- 带 Web 监控页面
- 最终只做音频播放，不驱动头部动作

使用范围：

- 适合没有麦克风前端时，直接从网页输入文本测试 LLM 和 TTS
- 适合没有头部硬件时做后链路验证
- 适合快速验证“网页输入 -> 音频播报”流程

对应链路：

```text
web_input -> llm -> tts -> avatar_stream -> simple_audio_player
              \-> web_monitor(默认开启)
```

使用方式：

```bash
bash run_pipeline_flashhead_facexformer_web_text_tts_audio.sh
```

说明：

- 不带 ASR
- 带网页监控
- 不发送头部舵机指令

#### 5. `run_pipeline_flashhead_facexformer_stream_wake_tts_audio.sh`

职责：

- 启动带 ASR 的语音输入链路
- 最终只播放音频
- 默认不带网页监控
- 不驱动头部动作

使用范围：

- 适合需要真实语音输入，但当前没有数字人头部硬件的环境
- 适合验证“mic -> vad -> asr -> llm -> tts -> audio”整条语音链路
- 适合纯音箱播报方案

对应链路：

```text
mic -> vad -> asr -> llm -> tts -> avatar_stream -> simple_audio_player
```

使用方式：

```bash
bash run_pipeline_flashhead_facexformer_stream_wake_tts_audio.sh
```

说明：

- 带 ASR
- 默认不带网页监控
- 不发送头部舵机指令

#### 6. `run_pipeline_flashhead_facexformer_stream_wake_tts_audio_with_web.sh`

职责：

- 启动带 ASR 的语音输入链路
- 带 Web 监控页面
- 最终只播放音频
- 不驱动头部动作

使用范围：

- 适合需要真实语音输入，同时又希望在网页侧观察链路状态的环境
- 适合验证“mic -> vad -> asr -> llm -> tts -> audio + web_monitor”整条链路
- 适合没有数字人头部硬件、但需要保留监控页面的调试场景

对应链路：

```text
mic -> vad -> asr -> llm -> tts -> avatar_stream -> simple_audio_player
                                     \-> web_monitor(默认开启)
```

使用方式：

```bash
bash run_pipeline_flashhead_facexformer_stream_wake_tts_audio_with_web.sh
```

说明：

- 带 ASR
- 带网页监控
- 不发送头部舵机指令

#### 4.1.3 脚本选择建议

如果只是想快速判断应该用哪个脚本，可以按下面的方式选择：

- 需要完整全流程、带 ASR、带网页监控、还要驱动头部动作：`run_pipeline_flashhead_facexformer_stream_wake_tts_pcm.sh`
- 需要带 ASR、但不要网页监控，同时还要驱动头部动作：`run_pipeline_flashhead_facexformer_stream_wake_tts_pcm_without_web.sh`
- 不需要 ASR，想从网页直接输文本，同时还要驱动头部动作：`run_pipeline_flashhead_facexformer_web_text_tts_pcm.sh`
- 不需要 ASR，只想网页输文本并播放音频，不需要头部动作：`run_pipeline_flashhead_facexformer_web_text_tts_audio.sh`
- 需要 ASR，只想播放音频，不需要头部动作：`run_pipeline_flashhead_facexformer_stream_wake_tts_audio.sh`
- 需要 ASR，想保留网页监控，同时只播放音频、不需要头部动作：`run_pipeline_flashhead_facexformer_stream_wake_tts_audio_with_web.sh`

#### 4.1.4 新增麦克风或扬声器时的配置方法

如果更换了新的麦克风或扬声器，不要直接只改启动脚本。这个工作区里，音频输入和输出设备参数分别由不同节点读取，因此需要先确认设备信息，再同步修改对应配置文件。

建议按下面的顺序处理：

1. 先查看当前机器识别到的音频设备列表
2. 确认目标麦克风的设备索引、输入通道数、默认采样率
3. 确认目标扬声器的设备索引、输出通道数、默认采样率
4. 同步修改麦克风节点和音频播放节点的参数
5. 重新启动链路验证

首先，使用设备查看脚本：

```bash
python3 robot_conversation_common/robot_conversation_common/utils/device_list.py
```

这个脚本会输出当前机器的音频设备信息，重点关注以下字段：

- 麦克风输入设备重点看：`设备索引`、`最大输入通道`、`默认采样率`
- 扬声器输出设备重点看：`设备索引`、`最大输出通道`、`默认采样率`

其中最重要的是确认：

- 麦克风实际要使用哪个 `device_index`
- 麦克风支持的 `sample_rate` 和 `channels`
- 扬声器实际要使用哪个 `output_device`
- 扬声器支持的 `output_sample_rate` 和 `output_channels`

确认完设备信息后，需要同时修改下面两个配置文件。

1. 麦克风输入节点配置：`robot_mic_node/config/mic.yaml`

当前关键参数包括：

```yaml
sample_rate: 16000
channels: 1
device_index: 9
```

这里需要根据新麦克风设备修改：

- `device_index`：改成新的麦克风设备索引
- `sample_rate`：改成该麦克风实际支持、并准备使用的输入采样率
- `channels`：改成该麦克风实际输入通道数，通常是 `1` 或 `2`

2. 音频播放节点配置：`robot_avatar_player_node/config/audio_player.yaml`

当前关键参数包括：

```yaml
output_sample_rate: 48000
output_channels: 1
output_device: 9
```

这里需要根据新扬声器设备修改：

- `output_device`：改成新的扬声器设备索引
- `output_sample_rate`：改成该扬声器实际支持、并准备使用的输出采样率
- `output_channels`：改成该扬声器实际输出通道数，通常是 `1` 或 `2`

注意事项：

- 输入设备和输出设备不一定是同一个索引，不能只改一边
- 麦克风和扬声器的采样率也不一定相同，必须分别确认
- 如果设备只支持双声道输出，而配置成单声道，或者反过来，可能会导致播放异常
- 如果设备索引在重启后发生变化，需要重新执行 `device_list.py` 确认
- `audio` 链路和 `pcm` 链路都依赖这些底层音频设备配置，因此换设备后建议统一检查

修改完成后，建议优先做两步验证：

1. 先启动一个 `audio` 脚本，确认基础“采音/播音”链路是否正常
2. 再启动完整链路，确认 ASR、TTS、数字人流和监控页面是否都正常工作

## 5. 包职责

- `robot_mic_node`：采集麦克风 PCM，发布 `audio_data`
- `robot_vad_node`：语音活动检测，切出有效语音片段
- `robot_asr_node`：基于 SenseVoice 做离线识别
- `robot_llm_node`：调用大模型并按段流式输出文本
- `robot_tts_node`：把文本转成流式 PCM 音频
- `robot_avatar_stream_node`：把 TTS 音频转成数字人播放流
- `robot_avatar_player_node`：执行头像播放、头部姿态与画面更新
- `robot_web_monitor_node`：提供 Web 输入与状态监控页面
- `robot_conversation_bringup`：统一 launch 入口
- `robot_conversation_common`：公共协议与工具函数
- `neck_interface`：脖子控制消息定义
