# robot_tts_node 模块说明

`robot_tts_node` 是 TTS 桥接节点，负责把 `/tts/text` 转发到 Triton gRPC 推理服务，并把返回音频流转换成 ROS 可消费的 PCM 数据。

## 1. 功能概览

- 订阅 `/tts/text`
- 兼容带 `requestid` 的 JSON 文本
- 调用 Triton gRPC 流式推理
- 输出 `tts_data`、`tts_status`
- 响应 `/vlm/interrupt` 并发布 `clear_audio_buffer`
- 支持参考音频 + 参考文本的音色克隆模式

## 2. 目录结构

```text
robot_tts_node
├── config/tts.yaml
├── launch/tts.launch.py
├── robot_tts_node/raw_pcm_tts_forward_node.py
├── robot_tts_node/default_assets.py
├── robot_tts_node/utils/
├── package.xml
└── setup.py
```

## 3. 节点入口

- 可执行名：`raw_pcm_tts_forward_node`
- 入口函数：`robot_tts_node.raw_pcm_tts_forward_node:main`
- 节点名：`raw_pcm_tts_forward_node`

## 4. 输入输出接口

- 订阅 `/tts/text`
- 订阅 `/vlm/interrupt`
- 发布 `tts_data`
- 发布 `tts_status`
- 发布 `clear_audio_buffer`
- 发布 `/monitor/events`

主要参数：

- `server_addr` / `server_port` / `model_name`
- `reference_audio` / `reference_text`
- `grpc_output_sr` / `target_sr`
- `warmup_enabled`

## 5. 启动方式

```bash
ros2 launch robot_tts_node tts.launch.py
```

## 6. 独立 gRPC 连通性测试

不依赖 ROS，只测试 Triton TTS gRPC 是否可连通，并把生成音频保存到本地：

```bash
PYTHONPATH=robot_tts_node python3 -m robot_tts_node.test_tts_grpc_client \
  --text "你好，这是一个 TTS gRPC 连通性测试" \
  --output ./tts_grpc_test_output.wav
```

如果已经安装过该包，也可以直接使用：

```bash
test_tts_grpc_client --text "你好，这是一个 TTS gRPC 连通性测试"
```
