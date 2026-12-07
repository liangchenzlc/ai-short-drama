from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="将已就绪的真实图位采用为素材或分镜的当前主图。",
    usage="仅在明确需要设为主图且已核对该图位后调用；勿凭生成顺序猜图位或采用未就绪图位。",
    recovery="推进相关版本并返回 adopted 状态与 result_refs；版本冲突先重读图组目录再决定。",
    example=(
        '{"project_id":"375104027219726336","target_kind":"shot","target_id":"375104027219726500",'
        '"item_id":"375104027219726520","expected_primary_version":"1",'
        '"expected_item_version":"1","expected_target_version":"2",'
        '"group_id":"375104027219726510"}'
    ),
).render()
