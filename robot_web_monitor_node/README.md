# robot_web_monitor_node 模块说明

`robot_web_monitor_node` 提供一个轻量 Web 页面，用于查看对话链路状态，并允许直接在浏览器里发送文本进入 `/asr/text`。

## 1. 功能概览

- 提供 FastAPI + Uvicorn Web 服务
- 展示最近对话、耗时、设备和日志信息
- 订阅 `/monitor/events` 维护监控状态
- 提供页面输入框，直接把文本注入 `/asr/text`

## 2. 目录结构

```text
robot_web_monitor_node
├── config/web_monitor.yaml
├── launch/web_monitor.launch.py
├── robot_web_monitor_node/web_monitor_node.py
├── robot_web_monitor_node/web_monitor_state.py
├── package.xml
└── setup.py
```

## 3. 节点入口

- 可执行名：`web_monitor_node`
- 入口函数：`robot_web_monitor_node.web_monitor_node:main`
- 节点名：`web_monitor_bridge`

## 4. 输入输出接口

- 订阅 `/monitor/events`
- 发布 `/asr/text`
- 发布 `/monitor/events`（补充 web 输入事件）

HTTP 接口：

- `GET /`：监控页面
- `GET /api/state`：当前状态快照
- `POST /api/send`：发送文本

## 5. 启动方式

```bash
ros2 launch robot_web_monitor_node web_monitor.launch.py
```

默认访问地址：`http://127.0.0.1:8011`

