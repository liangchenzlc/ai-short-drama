from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="在缺少会改变创作方向的关键信息时暂停并向用户收集结构化选择。",
    when_to_use="不同答案会导致明显不同的剧情、目标、角色或写入方案，且无法从已授权上下文判断时调用。",
    avoid="不要用它发送普通进度说明、已知事实确认或把开放式写作任务拆成无必要的问题。",
    prerequisites=(
        "每个 field 的 label 是直接问用户的完整问题，包含用户指定的措辞。"
        "单题没有必要的补充背景时，question 与 label 相同；不复述用户要求或承诺等待。"
        "每题提供 2–4 个具体 options，label 不加编号，description 不重复 label。"
        "给单选建议的那一个选项设 recommended: true，其余为 false；多选至少一个为 true。"
        "‘不要替我选’仍须加建议：这是标识，不预选且不算答案。界面自带‘其他’。"
    ),
    effect="创建持久问题并挂起当前 Run，直到用户提交回答、明确选择不回答或任务被停止。",
    returns=(
        "恢复后返回回答状态、结构化 values、补充文本及关联消息身份；"
        "用户不回答时返回 skipped 和空 values。"
    ),
    recovery=(
        "若返回 single_select_requires_one_recommended，把对应题的一个选项设为 "
        "recommended: true，保留用户原选项。"
        "等待期间不要重复调用；用户不回答时，不把推荐项当成同意，也不要重复追问同一决定，"
        "按已知信息继续，不执行必须由用户确认的动作。答案过期或任务已停止时重新核对目标。"
    ),
    example='{"title":"确定反转方向","question":"主角如何发现真相？","fields":[{"key":"reveal","label":"发现方式","type":"single_select","required":true,"options":[{"value":"recording","label":"录音证据","recommended":true},{"value":"witness","label":"证人出现","recommended":false}]}]}',
).render()
