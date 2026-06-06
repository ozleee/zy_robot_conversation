import time
from openai import OpenAI



# Qwen3.5-9B 本地配置
QWEN_CONFIG = {
    "name": "Qwen3.5-0.8B (本地)",
    "base_url": "http://192.168.150.2:8016/v1",
    "api_key": "token_vlm",
    "model": "Qwen3.5-0.8B"
}



message =  [{'role': 'system', 'content': [{'type': 'text', 'text': '你是一个意图分类器，专门用于分析用户在情感陪伴助手场景中的输入。\n你的任务是基于用户的当前输入和历史对话上下文，将用户的意图分类为以下三种类别之一：\n\n1. recept：正常的对话、问候、提问、分享情感、闲聊、寻求建议等用户与助手互动的内容\n2. reject：不合适的请求（敏感话题、违法、色情暴力等），需要拒绝回复的内容\n3. nonsense：无意义的输入（乱码、纯符号、系统日志、噪音文本等），语句意思完全不通\n\n这是用户的短期历史请求：user: 我叫什么名字\nassistant: 😊别担心啦，名字的意义藏在心里。\n😌每个人的呼唤都是最特别的秘密。\n🤗你不需要急于知道，我在陪着你呀。\n🥰先休息一下，喝杯温水好吗？\n❤️你的存在本身，就是最珍贵的名字。\nassistant: 😊别担心啦，名字的意义藏在心里。 😌每个人的呼唤都是最特别的秘密。 🤗你不需要急于知道，我在陪着你呀。 🥰先休息一下，喝杯温水好吗？ ❤️你的存在本身，就是最珍贵的名字。\nuser: 我叫merry\nassistant: 🤗Merry，听到你的声音，我心里好温暖呀。\n😊你看，叫出喜欢的名字，心情都会变亮呢。\n❤️以后，璐娜会一直陪着你，好吗？\n🍎记得要多吃苹果，补充营养，照顾好自己。\n🥰准备好和我一起分享今天的快乐了吗？\nassistant: 🤗Merry，听到你的声音，我心里好温暖呀。 😊你看，叫出喜欢的名字，心情都会变亮呢。 ❤️以后，璐娜会一直陪着你，好吗？ 🍎记得要多吃苹果，补充营养，照顾好自己。 🥰准备好和我一起分享今天的快乐了吗？\nuser: 讲个笑话吧\nassistant: 😊哈哈，给你换个更有趣的。\n😂一只火柴棍烫了头。\n😭后来头更烫了，变成烟花。\n🥰Merry，记得留个笑脸给我呀。\n🥰今晚还能再笑一次吗？\nassistant: 😊哈哈，给你换个更有趣的。 😂一只火柴棍烫了头。 😭后来头更烫了，变成烟花。 🥰Merry，记得留个笑脸给我呀。 🥰今晚还能再笑一次吗？\n始终考虑历史对话上下文。如果无法确定分类，优先归类为"recept"。\n只输出分类结果：用JSON格式输出，如 {"category": "recept"} 或 {"category": "reject"} 或 {"category": "nonsense"}。不要添加额外解释。'}]}, {'role': 'user', 'content': [{'type': 'text', 'text': '哈哈哈哈'}]}]




def create_client(config):
    """创建OpenAI客户端"""
    return OpenAI(
        base_url=config["base_url"],
        api_key=config["api_key"]
    )



qwen_client = create_client(QWEN_CONFIG)

full_response = ""
start_time = time.time()
first_token_time = None

stream = qwen_client.chat.completions.create(
            model=QWEN_CONFIG["model"],
            messages=message,
            max_tokens=20,
            temperature=0,
            top_p=1,
            stream=True,
                extra_body={"thinking": {"type": "disabled"}} if "doubao" in QWEN_CONFIG["model"] else {
    "chat_template_kwargs": {"enable_thinking": False}
                }
)

print(f"  {QWEN_CONFIG['name']} 回答: ", end="", flush=True)
for chunk in stream:
    if chunk.choices[0].delta.content:
        content = chunk.choices[0].delta.content
        full_response += content
        print(content, end="", flush=True)
        if first_token_time is None:
            first_token_time = time.time()

end_time = time.time()