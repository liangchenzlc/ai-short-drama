from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="按真实记忆身份读取账号长期记忆正文，可指定版本核对。",
    when_to_use="目录或搜索结果表明一条记忆相关，需要核对其完整内容时调用。",
    avoid="不要猜测记忆身份或版本；不要把已遗忘来源重新作为当前有效事实。",
    prerequisites=(
        "ids 来自 memory_catalog/search_memory；versions 可选，仅核对映射中指定的记忆版本；"
        "offset/character_limit 用于长正文分页。"
    ),
    effect="只读；版本和遗忘来源过滤由服务端校验，读取计入当前任务字符预算。",
    returns="返回正文、当前版本和字符分页范围，不含来源摘要；后续修改须依据当前版本。",
    recovery="版本不符时重新读取目录获取新版本；分页使用响应中的下一位置。",
    example='{"ids":["375104027219726700"],"versions":{"375104027219726700":"2"},"offset":0,"character_limit":4000}',
).render()
