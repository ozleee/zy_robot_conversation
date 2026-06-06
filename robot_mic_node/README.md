# robot_mic_node 模块说明

`robot_mic_node` 负责从本机麦克风采集音频，转换为 `Int16 PCM` 并持续发布到对话链路入口。

## 1. 功能概览

- 采集声卡输入流
- 支持按设备索引选择输入设备
- 支持单声道与双声道输入兼容
- 发布设备信息到 `/monitor/events`

## 2. 目录结构

```text
robot_mic_node
├── config/mic.yaml
├── launch/mic.launch.py
├── robot_mic_node/mic_node.py
├── package.xml
└── setup.py
```

## 3. 节点入口

- 可执行名：`mic_node`
- 入口函数：`robot_mic_node.mic_node:main`
- 节点名：`mic_node`

## 4. 输入输出接口

- 发布 `audio_data`（`std_msgs/Int16MultiArray`）
- 发布 `/monitor/events`（设备信息）

主要参数：

- `sample_rate`：默认 `16000`
- `channels`：默认 `1`
- `frame_ms`：默认 `32`
- `device_index`：默认 `-1`，自动选设备

## 5. 启动方式

```bash
ros2 launch robot_mic_node mic.launch.py
```

