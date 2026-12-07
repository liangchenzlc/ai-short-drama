# 上游来源、许可合规审计与融合取舍记录（UPSTREAM）

`短剧全流程导演`（`short-drama-studio`）是一套面向本平台多模型产品环境与双工作台（短剧工作台 `standard` + 无限画布 `infinite_canvas`）深度原生设计的一体化 AIGC 短剧与漫剧 Skill。

## 许可合规底线
- **仅吸收明确允许商用与再分发的开源源**（`MIT` / `Apache-2.0` / `MIT-0` / `CC BY 4.0` / `CC0 1.0` 及本项目自有方法论）。
- **明确排除并禁抄正文**：所有未声明许可证的社区包（含 `manju-script-generator` 及部分 ClawHub/GitHub 无 LICENSE 仓库）、非商用许可（`CC BY-NC` / `CC BY-NC-ND` / `CC BY-NC-SA`）、以及强传染许可（`GPL-3.0` / `AGPL-3.0`）。

---

## 一、主干架构源

| 项目 | 地址 / 版本 | 许可 | 核心吸收内容 | 改造与避坑 |
|---|---|---|---|---|
| **drama-skills** | `zenstory-ai/drama-skills` · v0.14.0 | MIT | 软硬门禁分级治理；三层资产隔离；10 类参考图契约与 `LOCK-*` 智能豁免；高潮 7 支点与观众信息遮蔽 3 打法；多模型能力画像与显式有损降级；MiniMax H3 6 段毫秒协议；107 项真机探针（#42/#48/#52/#61/#62/#67/#70/#74/#76/#79/#80/#84/#89/#90/#92/#94/#98/#101/#104） | 移除外部 CLI 与 Markdown 正则数据库，原生接入本平台双工作台与工具回执引擎 |

## 二、视觉资产、分镜导演、专项场面与提示词模板源

| 项目 | 地址 / 版本 | 许可 | 核心吸收内容 | 改造与避坑 |
|---|---|---|---|---|
| **shuohao-skills** | `eternityspring/shuohao-skills` · v2.0–2.1 | Apache-2.0 | `character-refs` 星型单母图派生（`front-full → face-front 去下装 / side / back / 细节槽`）；三区「分区光照」角色板；服装优先语序 + 75% 词级防撞脸门 + ≤1 有因磨损；场景 16:9 L 形母图与两档保养材质（日常磨损 vs 专人维护宫殿）；道具尺度词与 L 形开合板；`novel-staging` 认图落地站位与 Beat Claiming | 不采用其较薄的 60 集骨架，统一多模型编译层 |
| **manju-laoli-skill** | `lixiaoxiao9888-create/manju-laoli-skill` · V8.2.0-SLIM | MIT | 角色 16:9 四格「单脸锚点无脸保头」板与 3:2 八格板；`character-diversity-engine` 防网红脸四廓形/六维骨相/自然不对称/60:30:10 色轮；场景 16:9 五宫格（替代旧低分九宫格）与方案 C+/C++ 等轴测彩棋白模；`CHAR_STATE/SET_STATE` 与单镜偏离三件套；E01–E15 情境映射；8 级四轴矩阵；14 套零导演名参数化风格与能力门控（`Fight★/VFX★`）及 6 对互斥技法；空间物理约束 `S1–X` 与 A/B 构图白名单；Lubezki×Deakins 阴影侧取景与 10–15cm 推轨；表演 5 支柱/4 杠杆/FACS 配方；打斗 5 幕弧/11 动力链/4 拍变速/IAU 负载/防破三态/Mode K/三档 Impact/1vN 与 4 空间收口；群戏 4 步与群演 3 层门控；反光道具禁光照词与粉红大象正向改写 | 彻底剔除其 174 文件/153KB `SKILL.md` 上下文坍缩与 104 条冲突正则补丁；提炼为结构化单次可读手册 |
| **OnlyShot** | `A-cat-with-carrots/OnlyShot` · v0.7.0 | MIT | 资产证件照（中性平光）vs 分镜电影海报（三层景深戏剧光）二分法；6 段标签角色卡与 8 段标签关键帧长模板；5 派剪影与 5 特写人格锚定；竖屏 36 格变速时长分布；1500 字悬崖、≤5 条负向与敏感词平替表；17 种工业失败模式 | 解绑 dreamina CLI 与拟人地标特化 |
| **Master-director** | `liangie7420/Master-director` | MIT | 4+1 连续性分类；`offset` 精准尾帧提取；**实测态 > 计划态**；`prepared ≠ generated ≠ visually_accepted` 诚实状态纪律；多模型能力画像（含 Hailuo 02 vs 2.3 差异） | 复用本平台任务与回执系统，不引入本地 SQLite CLI |
| **ai-short-drama-skill (Dramake)** | `xixihhhh/ai-short-drama-skill` · v0.9.0 | MIT | 参考图权威唯一赢家；**尾帧链深硬上限（默认 2、硬上限 3 → 回溯基础母图重锚）**；5 态表演母版；`generation_block` vs `edit_beat`；6 字段高危物理事件契约；`prop_id` vs `text_plate_id` 双权威分离；冷观众 4+2 验收门；喜剧节拍纪律 | 去除分散 CSV 文件形态 |
| **seedance-2.0** | `Emily2040/seedance-2.0` · v6.7.0 | MIT | `Director's Read` 叙事 10 项/非叙事 2 行；8 列分镜表与纸面预演；多镜负载公式 $S = D/(\text{beats}+L)$；Direct-for-the-Model 中间墙写法；2D 非摄影语法；I2V Hold/React 双模与 FLF 模板；Anti-Slop 可测量判据；11 项续接交接卡与 6 档返修 | 升级为多模型通用编译框架 |
| **seedance-2-5-video-director** | `liyue-aigc/seedance-2-5-video-director` | MIT | Seedance 2.5 30/10/10 硬上限与 1–8 甜区；多张单视角 > 单张多视角；前向 `prepend` / 后向 `append` 无歧义化；长镜头与整图故事板官方范例 | 归入视频方言层 |
| **awesome-seedance-2.5-prompts & 2.0-prompts** | `AtlasCloudAI`（本地归档） | CC BY 4.0 | 三层通用视频提示词编译架构；3 域排布 + 尾段高价锁；Seedance 2.5 `() <> {} 【】` 与 2.0 无时间戳镜序范例；禁三视图直接喂视频官方口径 | 剔除厂商 API 绑定与电商广告模板 |
| **portrait-texture-edit** | 本项目自有合成（仅取 MIT 证据源） | MIT / 项目自有 | 身份锁/画框锁/光学锁三不越界；「绝不靠造脏模拟真实」皮肤三光学信号；四行局部质感精修；多轮编辑必带根母图；禁用 `8K/HDR/超写实/完美无瑕` | 严格过滤未核实许可的 4 个非 MIT 外部条目 |
| **镜头语汇表（shot-grammar）** | 本项目自有（结构参考 `video-shotcraft` Apache-2.0） | 项目自有 / Apache-2.0 | 五种合法切镜理由（空间/权力/信息/情绪/节奏）；三层时长不可混用；4 张高频展开卡（建场/权力差/揭示/反应）；首帧不得偷用终点事实 | 融入 Stage 4 分镜方法论 |

## 三、剧本、钩子与反 AI 味行文源

| 项目 | 地址 / 版本 | 许可 | 核心吸收内容 | 改造与避坑 |
|---|---|---|---|---|
| **short-drama-factory** | `lixiaoxiao9888-create/short-drama-factory` · v6.0 | MIT | 操作型六栏世界规则卡与古装/现代礼法排雷；前置人物戏剧圣经五件套（含反派必填赌注与换层升档职能、质疑者配角）；10 项单集写前契约卡；中观戏剧工艺（五问定因、7 步戏剧生成链、单场成立七问、三线可见变化、信号三步闭环）；行动坚持型② 完整骨架与 6×6 列语义切换；前三集 4 节奏型与长档 6 崩坏点；`(画面词｜语气词)` 四维表演括号与 E3–E42 视听可拍门禁；评审官/修复器分离协议（11 字段问题卡、七级修订顺序、5 条回退判据、N12–N14 保护性反例）；热/冷四台账与 L1–L5 跨集交接卡；优化≠改编消歧与剥壳留核降维外化 | 原生映射到本平台工作台四字段与 `Subject.summary`/`Episode.outline`，剔除本地 CLI、单一平台硬编码与过拟合词表 |
| **hongguo-shortdrama-screenwriting** | `zhu5859243-free/hongguo-shortdrama-screenwriting` · v4.0 | MIT | 5 问立项检验；一句话 4 要素合同；前 30 秒黄金三角；期待树与 4 种信息差轮换；3 条付费卡点铁律；删三分之一朗读法；核心角色配额 | 去单一平台化，通用于短剧/漫剧 |
| **human-writing** | `KKKKhazix/human-writing` | MIT | 反翻案腔模式集、旁白零破折号、反名词化、左重嵌套拆分、连词密度 ≤7/千字、句长方差 CV≥0.42、动作替代情绪翻译、黑话清零 | 与高密度短剧口语对白分工 |
| **awesome-short-drama-skills** | `UnderleveledBuilder/awesome-short-drama-skills` | CC0 1.0 | 121 个短剧开源项目全景索引与盲测对比参考 | 仅作索引与许可筛查基准 |
