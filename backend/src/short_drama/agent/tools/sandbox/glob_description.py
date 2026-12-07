from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="按 glob 通配模式查找当前沙箱工作区中的文件路径。",
    usage="已知文件类型或路径模式时查找文件；搜索文件内容请改用 grep。",
    recovery="只读返回匹配路径列表；无结果时放宽 pattern 或用 ls 确认目录。",
    example='{"pattern":"src/**/*.py","path":"/workspace"}',
).render()
