# neck_interface 模块说明

`neck_interface` 是本工作区的 ROS2 接口包，提供脖子控制消息定义，供数字人播放节点向下游执行层发送姿态控制命令。

## 1. 功能概览

- 定义自定义消息 `NeckControlCommand`
- 约定脖子控制话题 `/neck/neck_ctrl_command`
- 作为 `robot_avatar_player_node` 的接口依赖

## 2. 目录结构

```text
neck_interface
├── msg/
│   └── NeckControlCommand.msg
└── package.xml
```

## 3. 接口说明

消息文件：`msg/NeckControlCommand.msg`

字段：

- `time`
- `action`
- `neck_pitch`
- `neck_yaw`
- `neck_roll`
- `x`
- `y`
- `z`

## 4. 构建方式

```bash
colcon build --symlink-install --packages-select neck_interface
source install/setup.bash
```

