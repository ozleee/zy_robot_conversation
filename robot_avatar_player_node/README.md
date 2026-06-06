# robot_avatar_player_node 模块说明

`robot_avatar_player_node` 负责消费 `/avatar/stream`，执行音频播放、图像展示和头部姿态控制，是数字人侧的最终执行节点。

## 1. 功能概览

- 订阅 `/avatar/stream`
- 处理逐帧姿态与图像事件
- 向下游发布脖子控制与表情控制命令
- 支持播放完成后回正与 listening motion
- 输出播放器状态到 `player_feedback` 与 `/monitor/events`

## 2. 目录结构

```text
robot_avatar_player_node
├── config/avatar_player.yaml
├── launch/avatar_player.launch.py
├── robot_avatar_player_node/merged_avatar_stream_player_node.py
├── robot_avatar_player_node/merged_stream_pose_from_text_avatar_player_node.py
├── robot_avatar_player_node/control_specs.py
├── robot_avatar_player_node/utils/
├── package.xml
└── setup.py
```

## 3. 节点入口

- 可执行名：`merged_avatar_stream_player_node`
- 入口函数：`robot_avatar_player_node.merged_avatar_stream_player_node:main`
- 节点名：`merged_avatar_stream_player_node`

## 4. 输入输出接口

- 订阅 `/avatar/stream`
- 发布 `player_feedback`
- 发布 `/neck/neck_ctrl_command`
- 发布 `/head/face_command`
- 发布 `/monitor/events`

主要参数：

- `stream_topic`
- `target_sr`
- `speed`
- `default_image_path`
- `return_to_init_duration_s`
- `enable_listening_motion`
- `image_window_enabled`
- `image_window_require_display_env`

## 5.1 无图形环境兼容

播放器节点默认会尝试使用 OpenCV 窗口显示数字人图像。

如果进程运行在 SSH、无桌面或无 `DISPLAY` / `WAYLAND_DISPLAY` 的环境中，节点会自动关闭图像窗口功能，进入 headless 模式：

- 继续播放语音
- 继续发送脖子和表情舵机控制指令
- 不因为 `cv2` 建窗失败导致节点退出

相关参数：

- `image_window_enabled`：是否启用图像窗口
- `image_window_require_display_env`：是否要求存在显示环境变量；默认 `true`

## 6. 启动方式

```bash
ros2 launch robot_avatar_player_node avatar_player.launch.py
```
