from short_drama.agent.tools.contracts import ToolDescription

DESCRIPTION = ToolDescription(
    purpose="读取当前账号助手的媒体生成开关及各类型是否可执行。",
    when_to_use="准备生成媒体前，需要判断本次账号策略是否允许提交时调用。",
    avoid="不要把此结果当成项目权限、模型可用性或供应商成功保证；此工具不能修改设置。",
    prerequisites="无需输入参数；结果按调用时账号配置计算。",
    effect="只读，不改变开关、权限、模型配置或任务状态。",
    returns="返回媒体总开关、已配置模型类型和当前场景可用类型；标准工作台支持图片和分镜视频，画布依自身协议。配置音视频模型不代表原生有声视频或配音可用。",
    recovery="能力关闭时停止媒体提交并说明限制，不要反复调用以尝试打开开关。",
    example="{}",
).render()
