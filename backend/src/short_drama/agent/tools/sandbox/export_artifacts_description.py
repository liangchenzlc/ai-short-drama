from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="把当前沙箱工作区中的成品文件归档为可交接或下载的会话资源。",
    usage="仅导出已完成的成品相对路径；勿导出临时文件或凭据，不能凭摘要声称已归档。",
    recovery="返回真实 ResourceRef/result_refs；失败保持原文件，修复后重试。",
    example='{"paths":["outputs/continuity-report.md"]}',
).render()
