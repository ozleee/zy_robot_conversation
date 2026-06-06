import json


def process_memories(memories, score_threshold=0.7, max_count=5):
    if isinstance(memories, str):
        try:
            memories = json.loads(memories)
        except json.JSONDecodeError:
            print("Error: memory_context is a string but not valid JSON")
            return ""

    if not isinstance(memories, dict) or "results" not in memories:
        return ""

    filtered = [m for m in memories["results"] if m.get("score", 0.0) >= score_threshold]
    if len(filtered) == 0:
        return ""

    sorted_mem = sorted(
        filtered,
        key=lambda x: x.get("updated_at") or x.get("created_at", ""),
        reverse=True,
    )
    if len(sorted_mem) == 0:
        return ""

    return "\n".join([f"- {m['memory']}" for m in sorted_mem[:max_count]])


def transform_history(history):
    new_history = []

    for entry in history:
        role = entry.get("role")
        raw_content = entry.get("content")
        if role == "system":
            continue
        else:
            if isinstance(raw_content, list):
                content = raw_content[0].get("text", "")
            else:
                content = raw_content.get("text", "")

        new_history.append(
            {
                "role": role,
                "content": content.split("这是来自用户的请求内容：")[-1].strip(),
            }
        )

    return new_history
