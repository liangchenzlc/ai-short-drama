from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="保存短剧工作台的设置、故事梗概、全局大纲以及分集大纲/正文。",
    usage=(
        "先读取最新内容与版本再修改。局部改词改句优先用 edit_episode_text（提供唯一 "
        "old_text 或前端选区 span），同集多处局部修改可在一次调用的 actions 中按顺序批量提交"
        "（共用同一初始 row_version）；大幅改写整集或已在代码工作区完成整稿修订时，直接用 "
        "update_episode 整段保存（非空剧本自动归档历史并支持撤销）。写入故事文档或长分集全文时"
        "单次只提交 1 个全文动作且勿与其它工具并行调用，长字段建议分批每次只写 1~2 个字段，"
        "正常修改请省略 allow_clear。若任务已锁定单个 episode_id，不可增删或重排分集；"
        "方法产出的文本文件先提取字段再保存。"
    ),
    recovery=(
        "同事务提交，修改非空剧本自动归档历史并支持撤销。若返回 text_not_found / "
        "text_ambiguous / text_span_mismatch，先核对错误 details 中的 action_index、"
        "old_text_preview 与 nearest_match（或 match_previews）再修正重试；版本冲突时"
        "重读最新内容再试；范围拒绝则停止重试并说明。"
    ),
    example=(
        '{"project_id":"101","workspace_id":"201","actions":[{"action":"edit_episode_text",'
        '"episode_id":"301","row_version":"2","field":"script",'
        '"old_text":"她推开门。","new_text":"她深吸一口气，猛地推开铁门。"}]}'
    ),
).render()
