# 声源转头节点实现文档

## 目标

参考 `/home/zy0049-lr/cshen/code/sound_ws_2/src/arith_face_pkg/arith_face_pkg/arith_face_node.py` 中 `status=1` 阶段的逻辑，在当前仓库新增一个只做“声源转头”的 ROS2 节点，并接入 [robot_conversation_bringup/launch/pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py](/home/zy0049-lr/cshen/code/zy_robot_conversation/robot_conversation_bringup/launch/pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py)。

这个新节点只保留以下能力：

- 订阅当前颈部角度
- 订阅声源定位角度
- 计算声源角度与当前 `yaw` 的差值
- 生成目标 `yaw`
- 发布到 `/neck/neck_ctrl_command`

不保留以下能力：

- 相机采集
- RetinaFace / FaceNet
- `status=3` 人脸跟踪
- 说话人识别
- `/zy_speaker_name`
- `/zy_sound_trigger`

## 参考逻辑拆解

参考节点里和这次需求真正相关的逻辑只有两段：

1. `/sound_level/sound_level_state` 回调
   - 取 `msg.level * 30` 作为声源方位角
   - 屏蔽 `{120, 150, 180, 210, 240}` 这些角度
   - 收到有效角度后进入 `status=1`

2. `status == 1` 时下发脖子角度
   - 当前颈部角来自 `/neck/neck_ctrl_state`
   - 当前 `yaw = neck_yaw / 100.0`
   - 目标 `yaw = sound_angle`
   - 最终经 `convert_0_360_to_180` 和限幅后发布到 `/neck/neck_ctrl_command`

也就是说，参考实现的 `status=1` 本质上不是“跟踪”，而是“一旦收到声源角度，就把头转到声源方向”。

## 在当前仓库里的落地边界

### 建议新节点职责

建议新增一个独立节点，例如：

- 节点名：`sound_source_yaw_node`
- 包名建议：`robot_sound_yaw_node`

原因：

- 逻辑和 `avatar_player` 的文本驱动动作不是一类职责
- 这个节点依赖外部的 `sound_level_interface`
- 后续如果要单独开关，独立包最清晰

如果这次追求最小改动，也可以先放到 `robot_avatar_player_node` 包里，但从职责划分上不如独立包干净。

## 话题与消息

### 输入

1. 当前颈部状态
   - topic: `/neck/neck_ctrl_state`
   - msg: `neck_interface/NeckControlState`
   - 关键字段：`neck_yaw`

2. 声源定位结果
   - topic: `/sound_level/sound_level_state`
   - msg: `sound_level_interface/SoundLevelState`
   - 关键字段：`level`

### 输出

1. 颈部控制命令
   - topic: `/neck/neck_ctrl_command`
   - msg: `neck_interface/NeckControlCommand`
   - 本次只重点写 `neck_yaw`
   - `neck_pitch` 建议固定为 0 或保持可配
   - `neck_roll` 固定 0

## 角度语义

### 当前角度

- `/neck/neck_ctrl_state.neck_yaw` 单位是 `0.01` 度
- 使用时转换为：

```text
current_yaw_deg = neck_yaw / 100.0
```

### 声源角度

参考节点直接做：

```text
sound_angle_deg = msg.level * 30
```

因此当前实现假设：

- `level` 不是“分贝”，而是离散方位索引
- 乘以 `30` 后得到 `0~330` 的环形角度

这个假设来自参考工程，不是当前仓库内部定义出来的。

### 差值与目标角

这里建议明确区分两个概念：

1. `delta_yaw_deg`
   - 用于求“当前头朝向到声源方向”的最短旋转量

2. `target_yaw_deg`
   - 最终发到 `/neck/neck_ctrl_command.neck_yaw` 的绝对目标角

建议计算：

```text
delta_yaw_deg = normalize_to_180(sound_angle_deg - current_yaw_deg)
target_yaw_deg = current_yaw_deg + delta_yaw_deg
target_yaw_deg = clamp(target_yaw_deg, -95.0, 95.0)
```

其中：

```text
normalize_to_180(x) = (x + 180) % 360 - 180
```

注意：

- 从结果上看，`target_yaw_deg` 会等价于把声源角规范到当前机械角度语义后再发送
- “算角度差”是有必要的，因为它解决的是环形角度的最短路径问题
- 但最终下发给 `/neck/neck_ctrl_command.neck_yaw` 的值，仍建议是“目标绝对角”，不要直接发差值

原因：

- 当前仓库里 [text2pose_stream_player_node.py](/home/zy0049-lr/cshen/code/zy_robot_conversation/robot_avatar_player_node/robot_avatar_player_node/text2pose_stream_player_node.py#L227) 发布到 `/neck/neck_ctrl_command` 的 `neck_yaw` 是绝对角语义
- 如果这个新节点改成发增量，会和现有执行接口语义不一致

## 建议保留的参考实现细节

### 1. 声源角度屏蔽

保留参考实现里的屏蔽角集合：

```text
{120, 150, 180, 210, 240}
```

理解为环麦某几个扇区不可信或需要过滤。

建议做成参数：

- `blocked_sound_angles_deg: [120, 150, 180, 210, 240]`

### 2. `pitch` 固定覆盖

参考节点支持：

- `force_pitch_override`
- `fixed_pitch_value`

建议保留，默认：

- `force_pitch_override: true`
- `fixed_pitch_value: 0.0`

这样可以只转 `yaw`，不动 `pitch`。

### 3. `yaw` 限幅

参考节点把输出 `yaw` 限制在 `[-95, 95]`。

建议保留为参数：

- `yaw_min_deg: -95.0`
- `yaw_max_deg: 95.0`

## 建议简化后的节点状态机

这次不需要完整状态机，只保留一个“收到有效声源就转头”的最小实现。

### 简化版逻辑

- 默认待命
- 收到 `/sound_level/sound_level_state` 后：
  - 如果角度被屏蔽，直接忽略
  - 如果还没收到过 `/neck/neck_ctrl_state`，直接忽略并打日志
  - 否则计算 `delta_yaw_deg`
  - 生成目标 `target_yaw_deg`
  - 发布一次 `/neck/neck_ctrl_command`

### 是否需要 `status`

实现上可以保留一个内部 `status` 变量，只定义：

- `0`: idle
- `1`: sound_turning

但从功能上看，这次完全可以不做成持续状态机，直接在声源回调里完成一次下发，逻辑更干净。

我的建议是：

- 文档阶段先按“无持续状态机、事件触发一次发送”设计
- 如果后续联调发现必须复用参考代码结构，再加 `status`

## 与当前 pipeline 的冲突点

这是这次实现里最需要先确认的地方。

当前 `pcm` pipeline 里已经有 [pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py](/home/zy0049-lr/cshen/code/zy_robot_conversation/robot_conversation_bringup/launch/pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py) 启动的 `merged_avatar_stream_player_node`，而它本身就在持续发布 `/neck/neck_ctrl_command`。

相关代码：

- [merged_avatar_stream_player_node.py](/home/zy0049-lr/cshen/code/zy_robot_conversation/robot_avatar_player_node/robot_avatar_player_node/merged_avatar_stream_player_node.py)
- [text2pose_stream_player_node.py](/home/zy0049-lr/cshen/code/zy_robot_conversation/robot_avatar_player_node/robot_avatar_player_node/text2pose_stream_player_node.py#L227)

并且 `merged_avatar_stream_player_node` 在播报结束后还会进入 listening motion，持续发送轻微头部动作。

这意味着如果新节点也直接发 `/neck/neck_ctrl_command`，会出现两个发布者同时控制同一个执行话题。

### 本次确认方案

本次先按你的确认执行：

1. 新增 `sound_source_yaw_node`
2. 直接接入 pipeline
3. 不修改 `avatar_player` 代码
4. 不关闭 `enable_listening_motion`

这意味着第一版允许两个节点同时发布 `/neck/neck_ctrl_command`：

- `merged_avatar_stream_player_node`
- `sound_source_yaw_node`

已知结果：

- 空闲阶段 listening motion 可能覆盖声源转头下发的 `yaw`
- 播报阶段 `avatar_player` 的流式头部动作也可能覆盖声源转头
- 第一版先接受这个冲突，用于快速联调链路

### 后续可选优化

如果后面你想解决冲突，再做以下任一方案：

1. 关闭 `avatar_player` 的 listening motion
2. 增加 neck command mux，统一裁决 `/neck/neck_ctrl_command`
3. 改成由 `avatar_player` 内部消费声源角，再由它单点输出脖子命令

## launch 接入方式

目标文件：

- [pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py](/home/zy0049-lr/cshen/code/zy_robot_conversation/robot_conversation_bringup/launch/pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py)

建议在 `nodes` 列表中新增：

1. `sound_source_yaw_node`
2. 给 `merged_avatar_stream_player_node` 追加参数覆盖

逻辑上它应属于“执行侧节点”，因此建议放在：

- `robot_avatar_stream_node` 之后
- `robot_avatar_player_node` 前后都可以

因为它只依赖 ROS topic，不依赖前后启动顺序；从可读性上建议放在 `avatar_player_node` 前面，表示“同属执行层控制”。

## 参数建议

建议第一版支持这些参数：

- `neck_state_topic`: `/neck/neck_ctrl_state`
- `sound_topic`: `/sound_level/sound_level_state`
- `neck_command_topic`: `/neck/neck_ctrl_command`
- `force_pitch_override`: `true`
- `fixed_pitch_value`: `0.0`
- `yaw_min_deg`: `-95.0`
- `yaw_max_deg`: `95.0`
- `blocked_sound_angles_deg`: `[120, 150, 180, 210, 240]`
- `sound_level_step_deg`: `30.0`
- `ignore_if_no_neck_state`: `true`
- `command_cooldown_ms`: `300`
- `min_delta_to_send_deg`: `3.0`

其中建议额外加两个抗抖参数：

1. `command_cooldown_ms`
   - 防止环麦短时间连续出角度，导致头部频繁抖动

2. `min_delta_to_send_deg`
   - 如果这次声源方向和当前头部方向只差很小，就不发命令

这两个参数不是参考节点强制要求的，但对真实设备更稳。

## 伪代码

```python
on_neck_state(msg):
    current_pitch_deg = msg.neck_pitch / 100.0
    current_yaw_deg = msg.neck_yaw / 100.0
    current_roll_deg = msg.neck_roll / 100.0
    cache latest neck state

on_sound_state(msg):
    sound_angle_deg = int(msg.level * sound_level_step_deg)

    if sound_angle_deg in blocked_sound_angles_deg:
        return

    if no latest neck state:
        return

    delta_yaw_deg = normalize_to_180(sound_angle_deg - current_yaw_deg)
    if abs(delta_yaw_deg) < min_delta_to_send_deg:
        return

    if now - last_publish_time < command_cooldown_ms:
        return

    target_yaw_deg = clamp(current_yaw_deg + delta_yaw_deg, yaw_min_deg, yaw_max_deg)

    cmd = NeckControlCommand()
    cmd.time = now_sec_mod_256
    cmd.action = latest_action or 0
    cmd.neck_yaw = int(target_yaw_deg * 100)
    cmd.neck_roll = 0
    cmd.neck_pitch = int(fixed_pitch_value * 100) if force_pitch_override else latest_pitch_raw
    cmd.x = latest_x
    cmd.y = latest_y
    cmd.z = latest_z
    publish(cmd)
```

## 依赖说明

当前仓库内：

- 已有 `neck_interface/NeckControlCommand.msg`
- 没有 `neck_interface/NeckControlState.msg`
- 没有 `sound_level_interface` 包

因此第一版如果希望当前工作区自洽、单独编译，建议这样处理：

1. 直接把 `sound_ws_2/src/sound_level_interface` 拷贝到当前工作区
2. 给当前仓库的 `neck_interface` 补上 `NeckControlState.msg`
3. 同步修改 `neck_interface/CMakeLists.txt`，把 `NeckControlState.msg` 加入 `rosidl_generate_interfaces(...)`

这样做的好处是：

- 新节点依赖都在当前工作区内
- 不再强依赖外部 overlay 里是否已经编译过这些消息
- 后续 `colcon build` 更稳定

其中：

- `sound_level_interface` 适合直接原样拷贝成一个独立 interface 包
- `NeckControlState.msg` 更适合直接补到现有 `neck_interface`，因为当前仓库已经有同名包，不建议再新建第二个相近接口包

如果临时不想拷贝接口包，也可以继续依赖外部环境：

- `/home/zy0049-lr/cshen/code/zy_upper_body_ctrl_bare.new/zy_upper_body_ctrl_bare/install/setup.bash`

但这只是运行时方便，不能替代当前仓库内的接口声明。

## 第一版验收标准

第一版建议只验这几项：

1. 启动 pipeline 后，新节点正常起来
2. 新节点能收到 `/neck/neck_ctrl_state`
3. 新节点能收到 `/sound_level/sound_level_state`
4. 收到有效声源角后，向 `/neck/neck_ctrl_command` 发布一次目标绝对 `yaw`
5. 角度超出机械范围时，会被限制在 `[-95, 95]`
6. 被屏蔽角度不会触发转头
7. 即使 `avatar_player` 仍在发送脖子命令，新节点链路本身仍可独立工作

## 我认为当前逻辑上最合理的结论

如果按你的描述“只用到 `status=1`，订阅消息得到的角度和声源定位得到的角度，算一个角度差然后发送 `yaw` 角度”，并结合你刚确认的约束，那最终实现按下面这个口径：

- 订阅当前颈部 `yaw`
- 订阅声源定位角度
- 用二者差值决定最短转向
- 最终发布目标绝对 `yaw`
- 不做人脸检测和后续跟踪
- 接入 `pcm` pipeline
- 第一版先不处理和 `avatar_player` 的控制冲突

## 当前已确认项

1. 最终发送绝对 `yaw`
2. `avatar_player` 先保持原样，不改 listening motion
3. `sound_level_interface` 可以拷贝到当前工作区一起编译
