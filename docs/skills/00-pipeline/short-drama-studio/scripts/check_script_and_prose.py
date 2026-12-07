#!/usr/bin/env python3
"""Deterministic soft-gate validator for short-drama scripts, prose, and series continuity.

Combines short-drama-factory v6.0 visual/dramatic/continuity gates (E3-E42, S1-S8, C1, N12-N14)
with human-writing Chinese anti-AI prose diagnostics.

Exit codes:
  0: No blocking ERRORs (may include craft WARNINGs and protective NOTEs).
  1: One or more blocking ERRORs found (must fix before locking script).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

FORMAT_BOUNDS = {
    "standard": {
        "os_max": 1,
        "vo_max": 1,
        "min_s": 70,
        "max_s": 135,
        "max_scenes": 2,
        "min_spoken_han": 280,
        "min_dialogue_lines": 14,
    },
    "long": {
        "os_max": 2,
        "vo_max": 1,
        "min_s": 135,
        "max_s": 215,
        "max_scenes": 3,
        "min_spoken_han": 520,
        "min_dialogue_lines": 24,
    },
    "manju": {
        "os_max": 1,
        "vo_max": 1,
        "min_s": 45,
        "max_s": 105,
        "max_scenes": 2,
        "min_spoken_han": 180,
        "min_dialogue_lines": 10,
    },
    "short": {
        "os_max": 2,
        "vo_max": 2,
        "min_s": 20,
        "max_s": 240,
        "max_scenes": 4,
        "min_spoken_han": 60,
        "min_dialogue_lines": 3,
    },
}

MODE_WEIGHTS = {
    "dialogue": {"action_s": 1.5, "min_spoken_ratio": 0.25},
    "hybrid": {"action_s": 2.5, "min_spoken_ratio": 0.20},
    "action": {"action_s": 4.0, "min_spoken_ratio": 0.12},
}

E42_MINOR_PATTERNS = [
    re.compile(r"校园霸凌|校霸|带人堵厕所|扒校服"),
    re.compile(r"(?:小学生|初中生|高中生|未成年|儿童).{0,6}(?:怀孕|产子|霸凌|虐待|殴打|侮辱|扒衣)"),
    re.compile(r"(?:霸凌|虐待|殴打|侮辱|猥亵).{0,6}(?:小学生|初中生|未成年|儿童|小孩)"),
]

E10_EXTREME_PATTERNS = [
    re.compile(r"活剖|挖眼|割舌|分尸|凌迟|虐杀|掏出内脏"),
]

E37_NEGATIVE_ACTION_PATTERNS = [
    re.compile(r"非但没[\u4e00-\u9fff]{1,6}"),
    re.compile(r"(?:连)?看都没看(?:一眼)?"),
    re.compile(r"(?:根本|完全|丝毫)?(?:没有理会|不予理会|毫无反应|不为所动)"),
    re.compile(r"一动不动(?:地)?"),
]

E4_BANNED_OPENINGS = re.compile(r"睁开眼|缓缓睁眼|拉开窗帘|照着镜子|对着镜子|咖啡馆寒暄")
E6_CHEAP_CLIFFHANGER = re.compile(r"(?:难道他就是|他究竟是谁|这到底是怎么回事)[？?]")
E14_ABSTRACT_OS = re.compile(r"五味杂陈|百感交集|心如刀绞|说不出的委屈|心中一阵酸楚|内心复杂|思绪万千")
E18A_EMPTY_EMOTION_CUE = re.compile(
    r"^(?:生气|愤怒|伤心|悲伤|开心|高兴|紧张|害怕|慌张|冷漠|淡然|平静|得意|嫉妒|绝望)(?:地|的)?$"
)
E18C_CANNED_CUES = (
    "眼神微冷",
    "淡淡开口",
    "嘴角勾起一抹冷笑",
    "眼中闪过一丝慌乱",
    "面无表情",
    "冷笑一声",
    "瞳孔地震",
)
E26_MICRO_ACTING = ("微微一怔", "眼神微动", "睫毛轻颤", "若有所思", "眼底闪过", "眉心微蹙")
STRONG_ACT_MARKERS = re.compile(r"摔|砸|拍|抓|推|抽|掏|撕|踢|撞|倒|甩|按|扣|掀|扯|捏碎|扫落")
E27_SHOT_TAG_RE = re.compile(r"【(?:特写|大特写|慢镜头|推镜|拉镜|摇镜|跟拍|航拍|转场)】")
E38_PROP_REVEAL_RE = re.compile(r"(?:掏出|拿出|举起|甩出|拍出)([^，。！？\n]{1,12})")
E38_SOURCE_HINT_RE = re.compile(r"从[^，。！？\n]{1,10}(?:里|中|下|上)?|手里|手中|桌上|袋里|包里|兜里|怀里|递过|接过")
E39_GHOST_QUESTION_RE = re.compile(r"什么([\u4e00-\u9fff]{2,6})[？?]")

DOMESTIC_CLICHE_RE = re.compile(r"武装直升机|九龙令|泔水桶|胯下之辱|无限黑卡|天凉王破")

PIVOT_PATTERNS = [
    re.compile(r"不是[^，。！？\n]{1,18}[，,]而是"),
    re.compile(r"不仅(?:仅)?是[^，。！？\n]{1,18}[，,]而是"),
    re.compile(r"并非[^，。！？\n]{1,18}[，,]而是"),
    re.compile(r"不在于[^，。！？\n]{1,18}[，,]而在于"),
    re.compile(r"与其说[^，。！？\n]{1,18}[，,](?:不如|倒不如|毋宁)"),
    re.compile(r"(?:表面上|看似)[^，。！？\n]{1,18}[，,](?:其实|实则|实际上)"),
    re.compile(r"你以为[^，。！？\n]{1,18}[，,](?:其实|实际上)"),
]

NOMINALIZATION_PATTERNS = [
    re.compile(r"进行了(?:调整|优化|分析|提升|改造|处理)"),
    re.compile(r"实现了[^，。！？\n]{1,10}的(?:增长|提升|突破)"),
    re.compile(r"起到了[^，。！？\n]{1,10}的作用"),
    re.compile(r"具有[^，。！？\n]{1,10}的意义"),
]

HARD_JARGON = (
    "赋能",
    "抓手",
    "商业闭环",
    "价值闭环",
    "底层逻辑",
    "顶层设计",
    "认知跃迁",
    "全链路",
    "组合拳",
    "降本增效",
)

CONJUNCTION_RE = re.compile(r"因为|所以|但是|然而|同时|此外|而且|并且|因此|不仅")
HAN_RE = re.compile(r"[\u4e00-\u9fff]")

SCENE_NUM = r"[0-9一二三四五六七八九十百零]+"
SCENE_HEADER_RE = re.compile(
    rf"^(?:【场景\s*(?:{SCENE_NUM})?】|\[场景\s*(?:{SCENE_NUM})?\]|场景\s*{SCENE_NUM}\s*[：:]?|[Ss]\d+\s*[：:.\-·]?)\s*(?P<loc>[^（(\n]+?)(?:[（(](?P<meta>[^）)]+)[）)])?$"
)
META_LINE_RE = re.compile(
    rf"^(?:第\s*{SCENE_NUM}\s*集|【本集(?:时长|断章卡点|完)】|\[人物\]|人物\s*[：:]|（本集完|\(本集完)"
)
CLIFFHANGER_LINE_RE = re.compile(r"^【本集断章卡点】\s*(?P<text>.+)$")
DIALOGUE_LINE_RE = re.compile(
    r"^(?P<speaker>[^△#\-\[\(（:：\n]{1,12})(?:[\(（](?P<cue>[^\)）]{1,40})[\)）])?"
    r"\s*(?P<tag>\[(?:OS|VO)\])?\s*[：:]\s*(?P<text>.+)$"
)
TAG_PREFIX_RE = re.compile(r"^(?:\[(?P<tag>OS|VO)\]|(?P<cn>内心独白|旁白)\s*[：:])\s*(?P<rest>.+)$")
VOCAL_CUE_HINT = re.compile(
    r"[｜|]|压低|拔高|喝断|轻声|耳语|沙哑|气音|发颤|带笑|冷硬|发紧|慢吞吞|连珠炮|咬牙|嗤笑|顿住|吸一口气|喘|一字一顿|大声|低声"
)


def han_count(text: str) -> int:
    return len(HAN_RE.findall(text))


def _extract_dialogue_lines(text: str) -> list[str]:
    result: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("△", "#", ">")) or SCENE_HEADER_RE.match(line) or META_LINE_RE.match(line):
            continue
        if m_dl := DIALOGUE_LINE_RE.match(line):
            if not m_dl.group("tag"):
                result.append(m_dl.group("text").strip())
    return result


def check_script(
    text: str,
    fmt: str = "standard",
    *,
    mode: str = "dialogue",
    market: str = "general",
    prev_text: str | None = None,
    ledger_text: str | None = None,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    notes: list[str] = []
    bounds = FORMAT_BOUNDS[fmt]
    mode_cfg = MODE_WEIGHTS[mode]

    raw_lines = [line.strip() for line in text.splitlines() if line.strip()]
    lines = [
        line
        for line in raw_lines
        if not line.startswith("#") and not line.startswith(">") and not re.match(r"^[-=*]{3,}$", line)
    ]
    if not lines:
        return {"ok": False, "errors": ["剧本正文为空"], "warnings": [], "notes": [], "metrics": {}}

    # E42 & E10 universal compliance hard gates
    for pat in E42_MINOR_PATTERNS:
        if m := pat.search(text):
            errors.append(f"E42 合规红线：命中未成年人保护禁止词「{m.group(0)}」")
    for pat in E10_EXTREME_PATTERNS:
        if m := pat.search(text):
            errors.append(f"E10 合规红线：命中极端血腥/违法词「{m.group(0)}」")
    if market == "domestic":
        for m in DOMESTIC_CLICHE_RE.finditer(text):
            warnings.append(f"E41 国内市场同质化预警：出现高频旧套路词「{m.group(0)}」")

    scenes: list[tuple[str, str]] = []
    story_lines: list[tuple[int, str, str]] = []  # (line_no, kind, text)
    narration_chunks: list[str] = []
    dialogue_chunks: list[str] = []
    speakers: set[str] = set()
    os_lines: list[tuple[int, str]] = []
    vo_lines: list[tuple[int, str]] = []
    action_lines = 0
    action_han = 0
    spoken_chars = 0
    dialogue_streak = 0
    max_dialogue_streak = 0
    short_dialogue_streak = 0
    max_short_dialogue_streak = 0
    window_dialogue_han = 0
    max_window_dialogue_han = 0
    vocal_cue_count = 0
    dialogue_line_count = 0
    prev_was_os_vo = False
    seen_text_so_far = ""
    cliffhanger_summary = ""

    shot_tags = E27_SHOT_TAG_RE.findall(text)
    if len(shot_tags) > 2:
        warnings.append(f"E27 剧本正文出现 {len(shot_tags)} 处镜头标签（如 {shot_tags[0]}），镜头调度应留给分镜层")

    for idx, line in enumerate(lines, 1):
        if m_cliff := CLIFFHANGER_LINE_RE.match(line):
            cliffhanger_summary = m_cliff.group("text").strip()
            continue
        if m_scene := SCENE_HEADER_RE.match(line):
            loc = m_scene.group("loc").strip()
            meta = (m_scene.group("meta") or "").strip()
            if scenes and scenes[-1] == (loc, meta):
                warnings.append(f"E40 第 {idx} 行疑似同空间同时段假切场：「{loc}（{meta}）」")
            scenes.append((loc, meta))
            seen_text_so_far += "\n" + line
            continue
        if META_LINE_RE.match(line):
            seen_text_so_far += "\n" + line
            continue

        is_os_vo = False
        if line.startswith("△"):
            action_lines += 1
            body = line.lstrip("△").strip()
            h = han_count(body)
            action_han += h
            dialogue_streak = 0
            short_dialogue_streak = 0
            window_dialogue_han = 0
            story_lines.append((idx, "action", body))
            narration_chunks.append(body)

            if h > 40:
                warnings.append(f"第 {idx} 行动作描写 {h} 字 (>40 字)，建议拆成更利落的可拍短句")
            for pat in E37_NEGATIVE_ACTION_PATTERNS:
                if m := pat.search(body):
                    errors.append(f"E37 否定式伪动作（第 {idx} 行）：「{m.group(0)}」，请改写为正面可拍姿态")
            for micro in E26_MICRO_ACTING:
                if micro in body and not STRONG_ACT_MARKERS.search(body):
                    warnings.append(f"E26 不可拍微动作（第 {idx} 行）：「{micro}」，请改为具体肢体或道具结果")
            if m_prop := E38_PROP_REVEAL_RE.search(body):
                prop_name = m_prop.group(1).strip()
                if not E38_SOURCE_HINT_RE.search(body) and prop_name[:2] not in seen_text_so_far:
                    warnings.append(f"E38 道具来源缺失（第 {idx} 行）：「{m_prop.group(0)}」未交代从何处取出")
        else:
            tag = None
            spoken = ""
            speaker = ""
            cue = ""
            if m_tag := TAG_PREFIX_RE.match(line):
                tag = m_tag.group("tag") or ("OS" if m_tag.group("cn") == "内心独白" else "VO")
                spoken = m_tag.group("rest").strip()
            elif m_dl := DIALOGUE_LINE_RE.match(line):
                speaker = m_dl.group("speaker").strip()
                cue = (m_dl.group("cue") or "").strip()
                tag = (m_dl.group("tag") or "").strip("[]") or None
                spoken = m_dl.group("text").strip()
                if speaker in {"内心独白", "旁白"}:
                    tag = "OS" if speaker == "内心独白" else "VO"

            if tag == "OS":
                is_os_vo = True
                os_lines.append((idx, spoken))
                spoken_chars += han_count(spoken)
                story_lines.append((idx, "OS", spoken))
                narration_chunks.append(spoken)
                if han_count(spoken) > 30:
                    warnings.append(f"E12 第 {idx} 行 [OS] 超过 30 字，易拖慢画面节奏")
                if m := E14_ABSTRACT_OS.search(spoken):
                    warnings.append(f"E14 第 {idx} 行 [OS] 写抽象情绪「{m.group(0)}」，应改写具体的账或利害")
            elif tag == "VO":
                is_os_vo = True
                vo_lines.append((idx, spoken))
                spoken_chars += han_count(spoken)
                story_lines.append((idx, "VO", spoken))
                narration_chunks.append(spoken)
                if han_count(spoken) > 15:
                    warnings.append(f"E12 第 {idx} 行 [VO] 超过 15 字，建议压短至 12 字内")
            elif spoken:
                dialogue_line_count += 1
                speakers.add(speaker)
                dialogue_streak += 1
                max_dialogue_streak = max(max_dialogue_streak, dialogue_streak)
                chars = han_count(spoken)
                spoken_chars += chars
                window_dialogue_han += chars
                max_window_dialogue_han = max(max_window_dialogue_han, window_dialogue_han)
                story_lines.append((idx, "dialogue", spoken))
                dialogue_chunks.append(spoken)

                if chars <= 4:
                    short_dialogue_streak += 1
                    max_short_dialogue_streak = max(max_short_dialogue_streak, short_dialogue_streak)
                else:
                    short_dialogue_streak = 0

                clauses = [han_count(c) for c in re.split(r"[，,。！？!?;；]+", spoken) if han_count(c) > 0]
                if clauses and max(clauses) > 25:
                    warnings.append(f"第 {idx} 行台词单气口 {max(clauses)} 字 (>25 字)，建议按气口拆短")

                if cue:
                    if E18A_EMPTY_EMOTION_CUE.match(cue):
                        warnings.append(f"E18a 第 {idx} 行空泛情绪括号「（{cue}）」，请改为「画面词｜语气词」")
                    for cliche in E18C_CANNED_CUES:
                        if cliche in cue:
                            warnings.append(f"E18c 第 {idx} 行网文套话括号「{cliche}」，请改为可拍动作｜语气词")
                    if VOCAL_CUE_HINT.search(cue):
                        vocal_cue_count += 1

                if m_ghost := E39_GHOST_QUESTION_RE.search(spoken):
                    term = m_ghost.group(1)
                    if term not in seen_text_so_far:
                        warnings.append(f"E39 疑似幽灵反问（第 {idx} 行）：「{m_ghost.group(0)}」前文尚未提及「{term}」")

        if is_os_vo and prev_was_os_vo:
            errors.append(f"E13 第 {idx} 行出现连续 [OS]/[VO]，禁止两条独白/旁白连排")
        prev_was_os_vo = is_os_vo
        seen_text_so_far += "\n" + line

    # True first & last story line checks
    if story_lines:
        first_idx, first_kind, first_body = story_lines[0]
        last_idx, last_kind, last_body = story_lines[-1]
        if first_kind in {"OS", "VO"}:
            errors.append(f"E13 开场首行（第 {first_idx} 行）禁止使用 [OS]/[VO]，须以强视觉动作 △ 开篇")
        elif first_kind != "action":
            warnings.append(f"E4 黄金前 3 秒建议以强视觉动作 △ 开篇（当前首行为第 {first_idx} 行台词）")
        if E4_BANNED_OPENINGS.search(first_body):
            warnings.append(f"E5 开场首行命中禁用废镜头套路：「{first_body[:20]}」")
        if last_kind in {"OS", "VO"}:
            errors.append(f"E13 集尾钩子（第 {last_idx} 行）禁止使用 [OS]/[VO] 收尾，须落在画面或短台词切点")
        if E6_CHEAP_CLIFFHANGER.search(last_body):
            warnings.append(f"E6 集尾出现廉价反问句「{last_body}」，建议改为 5–11 字硬核落地短句或动作切黑")

    if len(os_lines) > bounds["os_max"]:
        errors.append(f"E12 [OS] 数量 {len(os_lines)} 超出 {fmt} 配额上限 {bounds['os_max']}")
    if len(vo_lines) > bounds["vo_max"]:
        errors.append(f"E12 [VO] 数量 {len(vo_lines)} 超出 {fmt} 配额上限 {bounds['vo_max']}")
    if not scenes:
        errors.append("E3 缺少有效场景头（如【场景 1】筒子楼过道（夜/内）），无法定位时空与镜头")
    if len(scenes) > bounds["max_scenes"]:
        warnings.append(f"E3 本集场景数 {len(scenes)} 超过 {fmt} 推荐上限 {bounds['max_scenes']}，易稀释单场张力")
    min_spoken = bounds["min_spoken_han"] // 3 if mode == "action" else bounds["min_spoken_han"]
    min_lines = bounds["min_dialogue_lines"] // 3 if mode == "action" else bounds["min_dialogue_lines"]
    if spoken_chars < min_spoken:
        errors.append(
            f"E20 口播血肉不足：纯口播仅 {spoken_chars} 字（{fmt}/{mode} 最低硬线 {min_spoken} 字），"
            "疑似写成大纲式流水账，请补足多轮真实攻防对白"
        )
    if dialogue_line_count < min_lines:
        errors.append(
            f"E20 对白回合不足：有效对白仅 {dialogue_line_count} 句（{fmt}/{mode} 最低硬线 {min_lines} 句），"
            "请展开施压→反刺探→加码→反杀的真实你来我往"
        )
    if max_dialogue_streak >= 7:
        warnings.append(f"E24 出现连续 {max_dialogue_streak} 句纯对白未穿插 △ 视觉动作，易沦为站桩念经")
    if max_window_dialogue_han > 95:
        warnings.append(f"E19 单段连续对白达 {max_window_dialogue_han} 字 (>95 字)，建议插入动作或道具交互打断")
    if dialogue_line_count >= 6 and vocal_cue_count == 0:
        warnings.append("E18b 整集零声音/语气括号标注，请为关键台词补齐「（画面词｜语气词）」以驱动表演与原生有声")
    if mode == "action" and len(speakers) < 2:
        warnings.append("E23 行动坚持型（②）缺少质疑者/嘴替配角声口，易导致独角戏乏味")

    # Anti-AI prose checks focused on narration/action/OS/VO channel to avoid false alarms on spoken banter
    narration_text = "\n".join(narration_chunks)
    for pat in PIVOT_PATTERNS:
        for m in pat.finditer(narration_text):
            warnings.append(f"疑似 AI 翻案腔（叙述/动作层）：「{m.group(0)}」，建议正面直给判断与画面证据")
    if "——" in text:
        warnings.append("正文中出现破折号「——」，建议改用逗号或拆短句")
    for pat in NOMINALIZATION_PATTERNS:
        for m in pat.finditer(narration_text):
            warnings.append(f"名词化偏重：「{m.group(0)}」，建议改回具体动词")
    for term in HARD_JARGON:
        if term in text:
            warnings.append(f"出现 AI/商业黑话「{term}」，请改写为具象人物行动或白话筹码")

    narr_han = han_count(narration_text)
    conj_hits = len(CONJUNCTION_RE.findall(narration_text))
    conj_per_k = (conj_hits * 1000.0 / narr_han) if narr_han > 0 else 0.0
    if narr_han >= 120 and conj_per_k > 7.0:
        warnings.append(f"叙述/动作层连词密度 {conj_per_k:.1f}/千字 (>7.0)，建议删去冗余连接词")

    sentences = [
        han_count(seg)
        for seg in re.split(r"[。！？!?;\n]+", narration_text + "\n" + "\n".join(dialogue_chunks))
        if han_count(seg) >= 3
    ]
    cv = None
    if len(sentences) >= 6:
        mean = sum(sentences) / len(sentences)
        variance = sum((x - mean) ** 2 for x in sentences) / len(sentences)
        cv = math.sqrt(variance) / mean if mean > 0 else 0.0
        if cv < 0.42:
            warnings.append(f"句长变异系数 CV={cv:.2f} (<0.42)，句子偏均匀，建议长短错落变速")

    total_body_han = spoken_chars + action_han
    spoken_ratio = (spoken_chars / total_body_han) if total_body_han > 0 else 0.0
    if total_body_han >= 100 and (spoken_ratio < mode_cfg["min_spoken_ratio"] or spoken_ratio > 0.75):
        warnings.append(
            f"E21 对白字数占比 {spoken_ratio:.0%} 偏离 {mode} 模式推荐区间 [{mode_cfg['min_spoken_ratio']:.0%}, 75%]"
        )

    est_seconds = round(spoken_chars / 4.5 + action_lines * mode_cfg["action_s"] + 4.0, 1)
    if est_seconds < bounds["min_s"] or est_seconds > bounds["max_s"]:
        warnings.append(
            f"预估时长 {est_seconds}s 偏离 {fmt} 推荐区间 [{bounds['min_s']}s, {bounds['max_s']}s]"
        )

    # Protective counterexamples (NOTE level, non-blocking)
    if max_short_dialogue_streak >= 5:
        notes.append(f"N12 保护提示：出现连续 {max_short_dialogue_streak} 句 ≤4 字超短台词，注意别为压缩字数把自然句子剁碎")
    if mode == "dialogue" and dialogue_line_count > 0 and action_lines > dialogue_line_count * 2:
        notes.append("N13 保护提示：对话型剧本中动作行超过对白行 2 倍，核查是否存在低信息量注水动作")
    if est_seconds < bounds["min_s"] + 8 and not cliffhanger_summary:
        notes.append("N14 保护提示：时长贴近下限且未标注【本集断章卡点】，核查集尾张力是否过干")

    # Optional cross-episode continuity checks (--prev)
    if prev_text:
        prev_dialogues = {d for d in _extract_dialogue_lines(prev_text) if han_count(d) >= 8}
        repeated = [d for d in dialogue_chunks if d in prev_dialogues]
        if repeated:
            warnings.append(f"E8 跨集台词复读：与上集完全重复 {len(repeated)} 句（如「{repeated[0][:16]}」）")
        prev_cliff_match = re.search(r"【本集断章卡点】\s*(.+)", prev_text)
        if prev_cliff_match:
            keywords = [w for w in re.findall(r"[\u4e00-\u9fff]{2,4}", prev_cliff_match.group(1)) if w not in {"画面", "切黑", "悬念", "本集"}]
            opening_window = "\n".join(item[2] for item in story_lines[:10])
            if keywords and not any(k in opening_window for k in keywords[:5]):
                warnings.append(
                    f"C1 跨集断章接续预警：上集断章关键词 {keywords[:4]} 未在本集前 10 行正面接住"
                )

    # Optional ledger checks (--ledger)
    if ledger_text:
        required_tables = ("伏笔账", "人物账", "道具", "规则")
        missing_tables = [name for name in required_tables if name not in ledger_text]
        if missing_tables:
            warnings.append(f"S7 台账缺少栏目：{', '.join(missing_tables)}")
        dead_chars = set(
            re.findall(r"([一-龥]{2,4})\s*[｜|]\s*(?:已故|死亡|下线封存)", ledger_text)
        )
        for dead in sorted(dead_chars & speakers):
            errors.append(f"S3 死人开口红线：台账已封存角色「{dead}」在本集仍有台词")
        rev_tags = re.findall(r"反转标签\s*\[([A-I])\]", ledger_text)
        for i in range(len(rev_tags)):
            window = rev_tags[max(0, i - 2) : i]
            if rev_tags[i] in window:
                warnings.append(f"S8 反转标签 [{rev_tags[i]}] 在相邻 3 集内重复出现")
                break

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "notes": notes,
        "metrics": {
            "total_han": han_count(text),
            "spoken_han": spoken_chars,
            "action_han": action_han,
            "action_lines": action_lines,
            "dialogue_lines": dialogue_line_count,
            "scene_count": len(scenes),
            "speaker_count": len(speakers),
            "vocal_cue_count": vocal_cue_count,
            "os_count": len(os_lines),
            "vo_count": len(vo_lines),
            "max_dialogue_streak": max_dialogue_streak,
            "spoken_ratio": round(spoken_ratio, 3),
            "conjunctions_per_1k": round(conj_per_k, 2),
            "sentence_cv": round(cv, 3) if cv is not None else None,
            "estimated_duration_s": est_seconds,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="校验短剧剧本、视听可拍性、反 AI 文风与跨集连续性")
    parser.add_argument("path", help="剧本文本或 Markdown 文件路径")
    parser.add_argument(
        "--format",
        dest="fmt",
        choices=tuple(FORMAT_BOUNDS),
        default="standard",
        help="体裁档位（默认 standard）",
    )
    parser.add_argument(
        "--mode",
        choices=tuple(MODE_WEIGHTS),
        default="dialogue",
        help="冲突形态权重（默认 dialogue；行动坚持型② 传 action）",
    )
    parser.add_argument(
        "--market",
        choices=("general", "domestic"),
        default="general",
        help="市场口径（默认 general；国内平台可传 domestic）",
    )
    parser.add_argument("--prev", help="可选：上一集剧本文件路径，用于跨集复读与断章接续校验")
    parser.add_argument("--ledger", help="可选：四台账文件路径，用于 S3 死人开口/S7/S8 校验")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    args = parser.parse_args()

    text = Path(args.path).read_text(encoding="utf-8")
    prev_text = Path(args.prev).read_text(encoding="utf-8") if args.prev else None
    ledger_text = Path(args.ledger).read_text(encoding="utf-8") if args.ledger else None
    result = check_script(
        text,
        args.fmt,
        mode=args.mode,
        market=args.market,
        prev_text=prev_text,
        ledger_text=ledger_text,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if result["ok"] else "FAIL"
        print(f"[{status}] 剧本与文风校验（{args.fmt}/{args.mode}）| 指标: {result['metrics']}")
        for item in result["errors"]:
            print(f"  [ERROR] {item}")
        for item in result["warnings"]:
            print(f"  [WARN]  {item}")
        for item in result["notes"]:
            print(f"  [NOTE]  {item}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
