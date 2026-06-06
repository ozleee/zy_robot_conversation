# robot_conversation_common 模块说明

`robot_conversation_common` 存放工作区共用的协议定义和工具函数，供多个节点复用。

## 1. 功能概览

- 统一 ASR 请求体与监控事件格式
- 提供设备、emoji、轮次检测、记忆处理等工具
- 作为多个节点的公共依赖包

## 2. 目录结构

```text
robot_conversation_common
├── robot_conversation_common/monitor_protocol.py
├── robot_conversation_common/utils/
│   ├── device_list.py
│   ├── emoji.py
│   ├── memory_process.py
│   └── ten_turn_detection.py
├── package.xml
└── setup.py
```

## 3. 主要内容

- `monitor_protocol.py`
  - `build_asr_payload()`
  - `parse_asr_payload()`
  - `build_monitor_event()`
- `utils/emoji.py`
  - LLM 输出中的 emoji 处理
- `utils/ten_turn_detection.py`
  - 轮次检测客户端封装
- `utils/memory_process.py`
  - 对话记忆相关辅助逻辑

## 4. 使用方式

本包无独立运行节点，作为依赖被其他包直接导入。

