# robot_avatar_stream_node 模块说明

`robot_avatar_stream_node` 是 TTS 与数字人播放器之间的“流式编排层”。  
它不直接做音频合成，也不直接播放画面，而是把 `TTS 文本`、`TTS PCM`、`姿态服务结果` 组织成统一的逐帧事件流，再发布给 `robot_avatar_player_node`。

这个节点的核心价值是两件事：

- 把“文本请求”和“音频 chunk”重新绑定成一个稳定的 `request_id`
- 把两路异步姿态结果对齐成同一帧后，再向下游发布 `/avatar/stream`

## 1. 功能概览

- 订阅 `/tts/text`，记录当前要播放的文本请求
- 订阅 `tts_data`，接收 TTS 输出的流式 PCM
- 调用 `pose_ws_url` 对应的 WebSocket 服务，获取逐帧头像流结果
- 调用 `dualtalk_url` 对应的 HTTP 服务，获取头部姿态窗口结果
- 把 `pose frame + dualtalk pose + pcm frame` 合并为统一事件
- 发布 `/avatar/stream` 给 `robot_avatar_player_node`
- 支持请求切换、显式中断、过期 PCM 丢弃
- 把关键耗时和首包时延发到 `/monitor/events`

## 2. 模块定位

在整个链路里，它位于：

```text
/asr/text
   -> robot_llm_node
   -> /tts/text
   -> robot_tts_node
   -> tts_data
   -> robot_avatar_stream_node
   -> /avatar/stream
   -> robot_avatar_player_node
```

更具体一点：

- `robot_tts_node` 负责“文本 -> PCM”
- `robot_avatar_stream_node` 负责“PCM -> 可播放的数字人流事件”
- `robot_avatar_player_node` 负责“真正消费这些事件并执行播放/显示/姿态控制”

## 3. 目录结构

```text
robot_avatar_stream_node
├── config/
│   └── avatar_stream.yaml
├── launch/
│   └── avatar_stream.launch.py
├── robot_avatar_stream_node/
│   └── merged_stream_pose_from_pcm_publisher_node.py
├── package.xml
└── setup.py
```

说明：

- `merged_stream_pose_from_pcm_publisher_node.py`：主节点实现，包含请求管理、双路服务调用、帧对齐、打断逻辑
- `config/avatar_stream.yaml`：运行参数
- `launch/avatar_stream.launch.py`：单模块启动入口

## 4. 节点入口

- 可执行名：`merged_stream_pose_from_pcm_publisher_node`
- 入口函数：`robot_avatar_stream_node.merged_stream_pose_from_pcm_publisher_node:main`
- 节点名：`merged_stream_pose_from_pcm_publisher_node`

## 5. 整体流程图

### 5.1 上下游关系

```text
              /tts/text
                  |
                  v
        robot_avatar_stream_node
          |                  |
          |                  +-------------------------------+
          |                                                  |
          v                                                  v
       tts_data                                        pose_ws_url
   (PCM chunk with meta)                         (stream_pose_from_pcm_ws)
          |                                                  |
          |                                                  v
          |                                            pose frame
          |
          +---------------------> dualtalk_url --------------------+
                                (dualtalk_window)                 |
                                                                  v
                                                             dualtalk pose
                                                                  |
                                                                  v
                        pose frame + dualtalk pose + pcm frame 对齐
                                          |
                                          v
                                   /avatar/stream
                                          |
                                          v
                              robot_avatar_player_node
```

### 5.2 节点内部逻辑图

```text
收到 /tts/text
   -> 解析 request_id / text
   -> 清空 pending_segments，只保留最新请求元信息
   -> 若当前 active_worker 属于旧 request_id，则中断旧 worker

收到 tts_data
   -> 从 layout.dim 提取 request_id / status
   -> 校验是否是当前请求
   -> 若 worker 尚未启动，则用 pending_segments 创建新 worker
   -> PCM 持续送入 worker.feed_pcm()

worker 内部并行两条支路：
   1. WebSocket 支路：
      PCM chunk -> pose_ws_url -> 逐帧返回 frame/image
   2. Dualtalk 支路：
      PCM frame buffer -> 滑窗切片 -> dualtalk_url -> 返回 pose window

两路结果按 frame_idx 汇合
   -> 拼入对应音频帧
   -> 统一发布 /avatar/stream frame 事件

所有帧处理完成
   -> 发布 done 事件
```

## 6. 运行逻辑详解

## 6.1 请求建立

节点先订阅 `/tts/text`。每来一条文本，都会被视为一段新的 TTS 请求元信息。

输入支持两种格式：

1. JSON 字符串

```json
{"text":"你好，我是机器人","requestid":"req-001"}
```

2. 普通字符串

```text
你好，我是机器人
```

如果没有 `requestid`，节点会退化为 `hash(text)`。

收到文本后，节点不会立刻创建 worker 去处理，因为真正驱动数字人的是后续 `tts_data` 中的 PCM。  
所以这里先做两件事：

- 清空 `pending_segments`
- 只保留“最新的 request 元信息”

这样设计的目的是：后面即使旧请求的 PCM 迟到，也不会再错误绑定到上一轮。

## 6.2 PCM 接入与 worker 启动

节点订阅 `tts_data`，其消息类型是 `Int16MultiArray`。  
在这个工程里，TTS 节点会把 `request_id` 和 `status` 编到 `layout.dim.label` 里，例如：

- `request_id:req-001`
- `status:chunk`

当 `robot_avatar_stream_node` 收到 PCM 后，会先做三步判断：

1. 这段 PCM 是否带 `request_id`
2. 这个 `request_id` 是否仍然等于当前活跃请求
3. 当前是否已有 `active_worker`

行为如下：

- 如果 PCM 属于旧请求，直接丢弃
- 如果没有 `active_worker`，但 `pending_segments` 里有对应文本元信息，则立即创建 worker
- 如果收到空数据 PCM，视为这一段音频结束，调用 `finish_segment()`

也就是说，这个节点是由 `文本元信息` 和 `PCM 流` 共同驱动的：

- `/tts/text` 决定“这是谁的请求”
- `tts_data` 决定“什么时候真正开始处理”

## 6.3 worker 内部并发模型

每个请求对应一个 `SegmentStreamWorker`。  
一个 worker 内部会并行跑两条支路：

### A. WebSocket 流支路

作用：从 `pose_ws_url` 获取逐帧数字人结果。

流程：

```text
PCM chunk
  -> 放入 ws_queue
  -> ws_sender 发送到 pose_ws_url
  -> ws_receiver 持续接收 frame/done/error
  -> frame 写入 pose_frames[frame_idx]
```

WebSocket 首先发送：

```json
{"type":"start","include_image":true,"visualize":false}
```

之后每个 PCM chunk 被包装成：

```json
{
  "type": "audio_chunk",
  "sample_rate": 16000,
  "pcm16_base64": "..."
}
```

当这一段语音结束时，会再发送：

```json
{"type":"done"}
```

WebSocket 返回的核心事件有：

- `frame`：一帧头像流结果
- `done`：这一路已经处理完
- `error`：服务端错误

### B. Dualtalk 窗口支路

作用：从 `dualtalk_url` 获取头部姿态结果。

流程：

```text
PCM bytes
  -> 按 25fps 切成固定 frame
  -> 累积成一个窗口
  -> 调用 dualtalk_url
  -> 返回 pose window
  -> 做 overlap fuse
  -> 按 frame_idx 写入 dualtalk_frames
```

这里有两个关键参数：

- `window_frames`：一次送给 dualtalk 的窗口长度，默认 `50`
- `fuse_frames`：相邻窗口重叠融合长度，默认 `10`

这是为了避免窗口边界处姿态跳变太明显。

## 6.4 帧对齐与统一发布

节点不会在任一路先返回时立即发布，而是等待同一 `frame_idx` 的三类数据尽量齐全：

- `pose frame`
- `dualtalk pose`
- `pcm frame`

内部做法是维护两个 map：

- `pose_frames[frame_idx]`
- `dualtalk_frames[frame_idx]`

只要某个 `frame_idx` 同时存在于这两个 map 中，就会触发 `_flush_ready_frames()`：

1. 取出 `pose frame`
2. 拼入当前帧对应的 `audio_pcm16_base64`
3. 拼入 `dualtalk_pose`
4. 组成统一 JSON
5. 发布到 `/avatar/stream`

所以 `/avatar/stream` 是一个“已经对齐好的播放器输入流”，下游基本不需要再做复杂同步。

## 7. `/avatar/stream` 事件格式

这个节点发布的不是单一消息类型，而是 JSON 字符串事件流。常见事件如下。

### 7.1 `request`

表示新请求开始。

```json
{
  "type": "request",
  "request_id": "req-001",
  "request_token": 12,
  "text": "你好",
  "request_ts": 1710000000.0
}
```

### 7.2 `frame`

表示一帧可播放事件。

典型字段包括：

- `type`
- `frame_idx`
- `request_id`
- `request_token`
- `image_base64` 或 `raw_image_base64`
- `audio_pcm16_base64`
- `dualtalk_pose`
- `sample_rate`

### 7.3 `done`

表示当前请求的全部帧都已发布完毕。

```json
{
  "type": "done",
  "request_id": "req-001",
  "request_token": 12
}
```

### 7.4 `interrupt`

表示当前请求被打断，播放器应尽快清空当前流。

```json
{
  "type": "interrupt",
  "request_id": "req-001",
  "request_token": 12
}
```

### 7.5 `error`

表示当前请求在姿态服务阶段失败。

```json
{
  "type": "error",
  "request_id": "req-001",
  "request_token": 12,
  "message": "..."
}
```

## 8. 打断逻辑详解

这个模块的打断设计分成两类：

- 隐式打断：新请求到来，替换旧请求
- 显式打断：收到 `/vlm/interrupt`

## 8.1 隐式打断：新文本请求覆盖旧请求

当收到新的 `/tts/text` 且 `request_id` 与当前 `active_worker` 不同，节点会：

1. 清掉 `pending_segments`
2. 把最新请求压入 `pending_segments`
3. 取出旧的 `active_worker`
4. 对旧 worker 调用 `interrupt()`

旧 worker 被打断后会：

- 设置 `stop_event`
- 向 WebSocket 发送中断哨兵
- 结束内部线程
- 发布 `/avatar/stream` 的 `interrupt` 事件
- 发布 `player_feedback` 的 `cleared` 状态

这样下游播放器就知道：旧请求立刻作废，不要再继续播。

## 8.2 显式打断：收到 `/vlm/interrupt`

节点会解析如下消息：

```json
{"status":"interrupt","requestid":"req-001"}
```

只要 `status == "interrupt"`，就会触发打断流程：

1. 在 `request_state_lock` 下取出当前 `request_id` 和 `request_token`
2. 将 `current_request_token += 1`
3. 清空 `pending_segments`
4. 摘掉当前 `active_worker`
5. 如果 worker 存在，则执行 `worker.interrupt()`
6. 如果此时没有 worker，也会主动补发一个 `/avatar/stream interrupt` 事件

这里 `request_token` 很关键。  
它不是上游传入的业务 request_id，而是本节点内部的“当前版本号”。

作用是：

- 即使旧线程晚到几帧返回，也会因为 token 过期而被视为无效
- 可以防止异步服务回包串到新请求里

## 8.3 过期 PCM 丢弃逻辑

打断之后，旧 TTS 线程有可能还会吐出几段迟到的 PCM。  
为防止这些脏数据进入新请求，节点做了两层保护：

1. 如果 `chunk_request_id != active_worker.request_id`，直接丢弃
2. 如果 worker 尚未启动，但 `chunk_request_id != pending_request_id`，也直接丢弃

所以这个节点对“旧音频尾包”是有明确隔离的。

## 9. 完成逻辑

一个请求并不是在收到最后一个 PCM chunk 就结束，而是必须同时满足：

- `segment_done == True`
- `ws_done == True`
- `dualtalk_done == True`
- `pose_frames` 已清空
- `dualtalk_frames` 已清空
- 还没有发过 final event

只有这些条件都满足，节点才会真正发布：

```json
{"type":"done", ...}
```

这意味着它采用的是“严格完成判定”：

- 不是音频停了就结束
- 而是所有异步支路的结果都已经对齐并发完，才认为结束

这样下游播放器拿到 `done` 时，基本可以认为这一轮确实播完了。

## 10. 输入输出接口

### 10.1 订阅

1. `/tts/text`（`std_msgs/String`）

- 用于声明当前请求的文本内容和 `request_id`
- 推荐使用 JSON 格式，便于和 `tts_data` 绑定

2. `tts_data`（`std_msgs/Int16MultiArray`）

- 由 `robot_tts_node` 发布的流式 PCM
- `layout.dim.label` 中附带 `request_id` 和 `status`

3. `/vlm/interrupt`（`std_msgs/String`）

- 显式中断消息

### 10.2 发布

1. `/avatar/stream`（`std_msgs/String`）

- 面向播放器的统一事件流

2. `player_feedback`（`std_msgs/String`）

- 本节点自身的状态反馈，例如 `new_request`、`done`、`cleared`、`error`

3. `/monitor/events`（`std_msgs/String`）

- 监控事件，主要用于看首包和耗时

## 11. 主要参数说明

当前默认配置见 `config/avatar_stream.yaml`：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `pose_ws_url` | `ws://192.168.150.2:20001/v1/stream_pose_from_pcm_ws` | 流式头像服务 |
| `dualtalk_url` | `http://192.168.150.2:20002/v1/dualtalk_window` | 窗口姿态服务 |
| `sample_rate` | `16000` | 输入 PCM 采样率，当前实现要求固定为 16000 |
| `window_frames` | `50` | dualtalk 滑窗长度 |
| `fuse_frames` | `10` | 相邻窗口融合长度 |
| `include_image` | `true` | 是否让 pose 服务返回图像 |
| `visualize` | `false` | 是否启用调试可视化 |
| `text_topic` | `/tts/text` | 文本输入话题 |
| `pcm_topic` | `tts_data` | PCM 输入话题 |
| `interrupt_topic` | `/vlm/interrupt` | 中断话题 |
| `stream_topic` | `/avatar/stream` | 输出事件流话题 |
| `feedback_topic` | `player_feedback` | 反馈话题 |
| `request_timeout_connect_s` | `5.0` | dualtalk 连接超时 |
| `request_timeout_read_s` | `300.0` | dualtalk 读取超时 |

注意：

- 当前实现里 `sample_rate` 只能是 `16000`，否则节点直接报错
- `window_frames` 必须大于 `fuse_frames`

## 12. 监控事件

节点会向 `/monitor/events` 发布若干关键事件，常见包括：

- `flashhead_first_packet`
- `dualtalk_window_ready`
- `dualtalk_first_packet`

这些事件通常用来观察：

- 从请求建立到姿态首帧返回的耗时
- Dualtalk 首次可计算窗口耗时
- 不同后端服务的首包性能

## 13. 启动方式

### 13.1 单模块启动

```bash
ros2 launch robot_avatar_stream_node avatar_stream.launch.py
```

### 13.2 在全链路中启动

```bash
ros2 launch robot_conversation_bringup \
  pipeline_flashhead_facexformer_stream_wake_tts_pcm.launch.py
```

## 14. 联调建议

如果这个模块表现异常，优先检查以下几项：

1. `/tts/text` 和 `tts_data` 是否带一致的 `request_id`
2. `tts_data` 是否正常发出结束包，避免 worker 长时间不收尾
3. `pose_ws_url` 是否能正常返回 `frame` 和 `done`
4. `dualtalk_url` 是否能返回足够长度的 pose window
5. `/avatar/stream` 中是否连续出现 `interrupt`，说明上游在频繁切请求

最常见问题通常不是这个节点本身“没发布”，而是：

- 文本和 PCM 绑定错位
- 旧请求尾包被持续送入
- 上游姿态服务有一路返回慢或失败

