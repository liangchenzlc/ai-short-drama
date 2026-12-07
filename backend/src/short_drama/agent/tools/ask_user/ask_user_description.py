from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="缺少会改变创作方向的关键决策时，暂停并向用户展示结构化选择面板。",
    usage=(
        "仅在关键分歧无法从上下文判断时调用；不用于进度播报或无必要追问。"
        "每题提供 2–4 个不含编号的具体选项（界面自带「其他」），单选须且仅须标一个 "
        "recommended=true，多选至少一个（仅为推荐标识，不预选）；单题无补充背景时 "
        "question 与 label 相同。"
    ),
    recovery=(
        "挂起当前运行直到用户回复或跳过；若返回 single_select_requires_one_recommended "
        "则补标推荐项后重试。用户跳过时勿把推荐项当同意，按已知信息继续且不做需确认的动作。"
    ),
    example=(
        '{"title":"确定反转方向","question":"主角如何发现真相？","fields":[{"key":"reveal",'
        '"label":"发现方式","type":"single_select","required":true,"options":['
        '{"value":"recording","label":"录音证据","recommended":true},'
        '{"value":"witness","label":"证人出现","recommended":false}]}]}'
    ),
).render()
