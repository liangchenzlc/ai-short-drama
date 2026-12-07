from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="在当前隔离沙箱工作区执行单条受限 shell 命令。",
    usage=(
        "仅用于文件工具无法完成的构建、测试或脚本计算；搜索文件优先用 ls/glob/grep。"
        "不访问宿主机、凭据或绕过业务受理流程；跑 Skill 脚本前先核对 compatibility 条件。"
    ),
    recovery=(
        "返回合并输出与退出码，不直接写项目数据库；缺依赖时不自动安装，非幂等命令结果未知"
        "先核对产物再决定，超大输出缩窄范围或分文件读。"
    ),
    example='{"command":"python -m pytest tests/test_example.py -q","timeout":120}',
).render()
