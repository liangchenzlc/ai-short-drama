#!/usr/bin/env python3
"""Deterministic soft-gate validator for short-drama scripts, prose, and series continuity.

Combines short-drama-factory v6.0 visual/dramatic/continuity gates (E3-E42, S1-S8, C1, N12-N15)
with human-writing Chinese anti-AI prose diagnostics, plus v2 script-generation gates (E43-E49).

All volume/quota numbers are read from ``assets/script-config.json`` (single source of truth).
If the config is missing, embedded fallback defaults are used so the script still runs standalone.

Gate grading rationale:
  - ERROR (exit 1): 篇幅不足、场次表字段缺失、钩子缺失、赌局配额不达标、电报体、合规红线。
    这些是「写没写够 / 结构有没有」的问题，不存在估算误差。
  - WARNING (exit 0): 超上限、时长越界、句长分布轻微偏离、废句、换场跳空。
    时长与字数上限来自公式估算而非实测，存在标定误差，做成硬门禁会误杀好稿；
    篇幅偏短是本项目要治的核心问题，故下限为 ERROR、上限为 WARNING。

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
from typing import Any

# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

CONFIG_PATH = Path(__file__).resolve().parent.parent / "assets" / "script-config.json"

FALLBACK_CONFIG: dict[str, Any] = {
    "duration_formula": {"chars_per_second": 4.5, "breath_seconds": 4.0},
    "modes": {
        "dialogue": {"action_s": 1.5, "spoken_ratio": [0.25, 0.75]},
        "hybrid": {"action_s": 2.5, "spoken_ratio": [0.20, 0.75]},
        "action": {"action_s": 4.0, "spoken_ratio": [0.12, 0.75]},
    },
    "formats": {
        "standard": {
            "label": "标准竖屏短剧",
            "seconds": [90, 120],
            "scenes": [2, 3],
            "core_props_max": 2,
            "os_max": 1,
            "vo_max": 1,
            "by_mode": {
                "dialogue": {"spoken_han": [300, 450], "dialogue_lines": [18, 24], "action_lines": [10, 18]},
                "hybrid": {"spoken_han": [220, 340], "dialogue_lines": [14, 18], "action_lines": [12, 20]},
                "action": {"spoken_han": [130, 260], "dialogue_lines": [8, 12], "action_lines": [12, 18]},
            },
        },
        "long": {
            "label": "长剧集",
            "seconds": [150, 195],
            "scenes": [3, 4],
            "core_props_max": 3,
            "os_max": 2,
            "vo_max": 1,
            "by_mode": {
                "dialogue": {"spoken_han": [460, 700], "dialogue_lines": [24, 32], "action_lines": [20, 30]},
                "hybrid": {"spoken_han": [350, 620], "dialogue_lines": [20, 28], "action_lines": [20, 28]},
                "action": {"spoken_han": [160, 480], "dialogue_lines": [10, 18], "action_lines": [20, 28]},
            },
        },
        "manju": {
            "label": "漫剧",
            "seconds": [60, 90],
            "scenes": [2, 2],
            "core_props_max": 2,
            "os_max": 1,
            "vo_max": 1,
            "by_mode": {
                "dialogue": {"spoken_han": [180, 320], "dialogue_lines": [10, 16], "action_lines": [8, 14]},
                "hybrid": {"spoken_han": [110, 270], "dialogue_lines": [8, 14], "action_lines": [10, 16]},
                "action": {"spoken_han": [60, 240], "dialogue_lines": [5, 10], "action_lines": [8, 12]},
            },
        },
        "short": {
            "label": "独立短片",
            "seconds": [30, 180],
            "scenes": [1, 4],
            "core_props_max": 4,
            "os_max": 2,
            "vo_max": 2,
            "by_mode": {
                "dialogue": {"spoken_han": [60, 560], "dialogue_lines": [4, 28], "action_lines": [4, 24]},
                "hybrid": {"spoken_han": [50, 450], "dialogue_lines": [4, 22], "action_lines": [4, 24]},
                "action": {"spoken_han": [30, 320], "dialogue_lines": [2, 14], "action_lines": [4, 24]},
            },
        },
    },
    "bet_structure": {
        "main_bet": {
            "count_per_episode": 1,
            "max_scenes": 2,
            "time_share": [0.55, 0.70],
            "spoken_share_min": 0.60,
            "dialogue_lines_share_min": 0.60,
            "turns_min": 2,
            "hook_min": 1,
        },
        "secondary": {"time_share": [0.20, 0.35], "spoken_share_min": 0.12, "turns_min": 1, "hook_min": 1},
        "bridge": {"time_share_max": 0.15, "hook_required": False, "require_state_change": True},
        "legal_combos": {
            "standard": [
                {"scenes": 2, "unit_types": ["main_bet", "main_bet"]},
                {"scenes": 2, "unit_types": ["main_bet", "secondary"]},
                {"scenes": 3, "unit_types": ["main_bet", "main_bet", "secondary"]},
                {"scenes": 3, "unit_types": ["main_bet", "secondary", "bridge"]},
            ]
        },
    },
    "dialogue_length": {
        "short_knife": {"min_han": 3, "max_han": 8, "share_max": 0.30},
        "medium": {"min_han": 9, "max_han": 20, "share_range": [0.40, 0.70]},
        "long": {"min_han": 21, "max_han": 40, "share_min": 0.15},
        "max_line_han": 40,
        "max_clause_han": 25,
        "tiny_line_max_han": 4,
        "max_consecutive_tiny_lines": 4,
        "error_short_knife_share_above": 0.45,
        "error_long_share_below": 0.08,
    },
    "scene_table_required_fields": [
        "场次ID", "所属单元", "场景", "时间", "人物", "场内目标", "主动阻碍",
        "筹码物证", "信息差变化", "场尾不可逆改变", "场级钩子", "配额",
    ],
    "scene_table_unit_types": ["main_bet", "secondary", "bridge"],
    "opening_30s": {
        "first_line_must_be_action": True,
        "chip_within_first_n_dialogue_lines": 5,
        "chip_markers": ["钱", "万", "块", "元", "名额", "资格", "期限", "小时", "分钟", "截止", "点前", "天内", "签字", "手印", "合同", "房", "车", "存折", "债"],
    },
}

_CONFIG_CACHE: dict[str, Any] | None = None


def load_config(path: Path | None = None) -> dict[str, Any]:
    """Load script-config.json, falling back to embedded defaults."""
    global _CONFIG_CACHE
    if path is None and _CONFIG_CACHE is not None:
        return _CONFIG_CACHE
    target = path or CONFIG_PATH
    if target.is_file():
        try:
            cfg = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            print(f"[NOTE]  {target.name} 解析失败（{exc}），回退内置默认值", file=sys.stderr)
            cfg = FALLBACK_CONFIG
    else:
        print(f"[NOTE]  未找到 {target}，回退内置默认值", file=sys.stderr)
        cfg = FALLBACK_CONFIG
    if path is None:
        _CONFIG_CACHE = cfg
    return cfg


def get_bounds(cfg: dict[str, Any], fmt: str, mode: str) -> dict[str, Any]:
    """Resolve format x mode bounds into a flat dict."""
    fcfg = cfg["formats"][fmt]
    mcfg = fcfg["by_mode"][mode]
    return {
        "label": fcfg.get("label", fmt),
        "min_s": fcfg["seconds"][0],
        "max_s": fcfg["seconds"][1],
        "min_scenes": fcfg["scenes"][0],
        "max_scenes": fcfg["scenes"][1],
        "core_props_max": fcfg.get("core_props_max", 2),
        "os_max": fcfg["os_max"],
        "vo_max": fcfg["vo_max"],
        "min_spoken_han": mcfg["spoken_han"][0],
        "max_spoken_han": mcfg["spoken_han"][1],
        "min_dialogue_lines": mcfg["dialogue_lines"][0],
        "max_dialogue_lines": mcfg["dialogue_lines"][1],
        "min_action_lines": mcfg["action_lines"][0],
        "max_action_lines": mcfg["action_lines"][1],
        "action_s": cfg["modes"][mode]["action_s"],
        "min_spoken_ratio": cfg["modes"][mode]["spoken_ratio"][0],
        "max_spoken_ratio": cfg["modes"][mode]["spoken_ratio"][1],
    }


# ---------------------------------------------------------------------------
# Regex patterns (existing E-gates, unchanged)
# ---------------------------------------------------------------------------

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

# v2: new scene header form  ## EP001-SC001 内 · 地点 · 夜
SCENE_ID_HEADER_RE = re.compile(
    r"^#{0,6}\s*(?P<sid>EP\d{3,}-SC\d{3,})\s+"
    r"(?P<space>内|外|内外)\s*·\s*(?P<loc>[^·\n]+?)\s*·\s*(?P<meta>[^\n]+?)\s*$"
)

SCENE_HEADER_RE = re.compile(
    rf"^(?:【场景\s*(?:{SCENE_NUM})?】|\[场景\s*(?:{SCENE_NUM})?\]|场景\s*{SCENE_NUM}\s*[：:]?|[Ss]\d+\s*[：:.\-·]?)\s*"
    r"(?P<loc>[^（(\n]+?)(?:[（(](?P<meta>[^）)]+)[）)])?$"
)

META_LINE_RE = re.compile(
    rf"^(?:第\s*{SCENE_NUM}\s*集|【本集(?:时长|断章卡点|完)】|【场尾钩子】|\[人物\]|人物\s*[：:]|（本集完|\(本集完)"
)
CLIFFHANGER_LINE_RE = re.compile(r"^【本集断章卡点】\s*(?P<text>.+)$")
SCENE_HOOK_LINE_RE = re.compile(r"^【场尾钩子】\s*(?P<text>.+)$")

DIALOGUE_LINE_RE = re.compile(
    r"^(?P<speaker>[^△#\-\[\(（:：\n]{1,12})(?:[\(（](?P<cue>[^\)）]{1,40})[\)）])?"
    r"\s*(?P<tag>\[(?:OS|VO)\])?\s*[：:]\s*(?P<text>.+)$"
)
TAG_PREFIX_RE = re.compile(r"^(?:\[(?P<tag>OS|VO)\]|(?P<cn>内心独白|旁白)\s*[：:])\s*(?P<rest>.+)$")
VOCAL_CUE_HINT = re.compile(
    r"[｜|]|压低|拔高|喝断|轻声|耳语|沙哑|气音|发颤|带笑|冷硬|发紧|慢吞吞|连珠炮|咬牙|嗤笑|顿住|吸一口气|喘|一字一顿|大声|低声"
)

# ---------------------------------------------------------------------------
# v2 patterns (E46-E49)
# ---------------------------------------------------------------------------

E47_RECAP_MARKERS = re.compile(r"三年前|当年|那时候|你还记得|想当年|从前|那一年|多年前")
E47_PLEASANTRY_RE = re.compile(
    r"^(?:你好|您好|谢谢|谢谢你|多谢|对不起|抱歉|没关系|不客气|辛苦了|再见|拜拜|早|早安|晚安|吃了吗|好久不见)[。！？!?，,]*$"
)
E48_TRANSFER_CUE_RE = re.compile(
    r"出门|离开|下楼|上楼|走向|推门|走出|走进|来到|赶到|转身|穿过|推开|冲出|进入|回到|跟出|跟到|尾随|"
    r"踏出|迈出|跨出|退到|挪到|跑出|追出|下了|上了|出了|进了|奔|"
    r"插销|反锁|锁门|关上|掩上|带上|推上|进屋|进门|入内|跨进|迈进|踏进|闪进|钻进|落座|坐回"
)
E49_CHIP_RE = re.compile(
    r"\d|钱|万|块|元|名额|资格|期限|小时|分钟|截止|点前|天内|签字|手印|合同|房|车|存折|债|录取|分数|工期|订单|股权|遗产"
)


def han_count(text: str) -> int:
    return len(HAN_RE.findall(text))


def _han_ngrams(text: str, n: int = 3) -> set[str]:
    han = "".join(HAN_RE.findall(text))
    return {han[i : i + n] for i in range(len(han) - n + 1)} if len(han) >= n else set()


def _extract_dialogue_lines(text: str) -> list[str]:
    result: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("△", "#", ">")) or SCENE_HEADER_RE.match(line) or META_LINE_RE.match(line):
            continue
        if SCENE_ID_HEADER_RE.match(line):
            continue
        if m_dl := DIALOGUE_LINE_RE.match(line):
            if not m_dl.group("tag"):
                result.append(m_dl.group("text").strip())
    return result


# ---------------------------------------------------------------------------
# Layer A: scene table parsing (E43-E45)
# ---------------------------------------------------------------------------

def parse_scene_table(text: str) -> dict[str, Any]:
    """Parse a Markdown scene table. Returns {'found': bool, 'header': [...], 'rows': [...]}."""
    lines = [ln.rstrip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if "|" not in ln or "场次ID" not in ln:
            continue
        header_cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if "场次ID" not in header_cells:
            continue
        rows: list[dict[str, str]] = []
        j = i + 1
        if j < len(lines) and re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", lines[j]):
            j += 1
        while j < len(lines):
            row_ln = lines[j].strip()
            if not row_ln.startswith("|"):
                break
            cells = [c.strip() for c in row_ln.strip().strip("|").split("|")]
            if len(cells) >= 2 and not re.match(r"^[\s:\-]+$", cells[0]):
                row = {header_cells[k]: (cells[k] if k < len(cells) else "") for k in range(len(header_cells))}
                rows.append(row)
            j += 1
        return {"found": True, "header": header_cells, "rows": rows}
    return {"found": False, "header": [], "rows": []}


def check_scene_table(
    table: dict[str, Any],
    cfg: dict[str, Any],
    fmt: str,
    scene_stats: list[dict[str, Any]],
) -> tuple[list[str], list[str], list[str], dict[str, Any]]:
    """Validate Layer A scene table. Returns (errors, warnings, notes, metrics)."""
    errors: list[str] = []
    warnings: list[str] = []
    notes: list[str] = []
    metrics: dict[str, Any] = {}

    if not table["found"]:
        notes.append("未提供场次表（Layer A），E43/E44/E45 跳过；建议用 --scene-table 传入或与正文同文件")
        return errors, warnings, notes, metrics

    header = table["header"]
    rows = table["rows"]
    required = cfg["scene_table_required_fields"]
    missing_cols = [f for f in required if f not in header]
    if missing_cols:
        errors.append(f"E43 场次表缺少必填列：{', '.join(missing_cols)}")
        return errors, warnings, notes, metrics

    if not rows:
        errors.append("E43 场次表无数据行")
        return errors, warnings, notes, metrics

    unit_types = cfg["scene_table_unit_types"]
    bet = cfg["bet_structure"]
    unit_seq: list[str] = []

    for idx, row in enumerate(rows, 1):
        sid = row.get("场次ID", "").strip()
        if not re.match(r"^EP\d{3,}-SC\d{3,}$", sid):
            errors.append(f"E43 第 {idx} 行场次ID「{sid or '(空)'}」不符合 EP001-SC001 格式")
        for field in required:
            if field == "场级钩子":
                continue  # 钩子按场型分级，单独校验
            if not row.get(field, "").strip():
                errors.append(f"E43 场次 {sid or idx} 字段「{field}」为空")

        unit = row.get("所属单元", "").strip()
        if unit and unit not in unit_types:
            errors.append(f"E43 场次 {sid or idx} 所属单元「{unit}」不在 {unit_types} 内")
        elif unit:
            unit_seq.append(unit)

        hook = row.get("场级钩子", "").strip()
        state_change = row.get("场尾不可逆改变", "").strip()
        if unit == "bridge":
            if not state_change:
                errors.append(f"E44 衔接场 {sid or idx} 无场尾状态变化（衔接场不强制钩，但必须有状态变化）")
        elif unit in ("main_bet", "secondary"):
            if not hook:
                errors.append(f"E44 场次 {sid or idx}（{unit}）缺少场级钩子")

    metrics["unit_sequence"] = unit_seq
    metrics["table_rows"] = len(rows)

    main_count = unit_seq.count("main_bet")
    if unit_seq:
        if main_count == 0:
            errors.append("E45 场次表未标注任何 main_bet（每集须有且仅有 1 个主赌局）")
        elif main_count > bet["main_bet"]["max_scenes"]:
            errors.append(f"E45 主赌局跨 {main_count} 个场景，超过上限 {bet['main_bet']['max_scenes']}")

        combos = bet["legal_combos"].get(fmt)
        if combos and unit_seq not in [c["unit_types"] for c in combos]:
            errors.append(
                f"E45 单元序列 {unit_seq} 不在 {fmt} 合法组合内："
                + " / ".join("+".join(c["unit_types"]) for c in combos)
            )

    if scene_stats and unit_seq and len(unit_seq) == len(scene_stats):
        total_s = sum(s["est_seconds"] for s in scene_stats) or 1.0
        main_s = sum(s["est_seconds"] for s, u in zip(scene_stats, unit_seq) if u == "main_bet")
        share = main_s / total_s
        metrics["main_bet_time_share"] = round(share, 3)
        total_spoken = sum(s["spoken_han"] for s in scene_stats) or 1
        main_spoken = sum(s["spoken_han"] for s, u in zip(scene_stats, unit_seq) if u == "main_bet")
        spoken_share = main_spoken / total_spoken
        metrics["main_bet_spoken_share"] = round(spoken_share, 3)

        # 占比只在存在非主赌局场景时才有意义；主赌局跨满全场时恒为 100%，不判
        if main_count < len(unit_seq):
            lo, hi = bet["main_bet"]["time_share"]
            if share < lo or share > hi:
                errors.append(f"E45 主赌局时长占比 {share:.0%} 偏离目标区间 [{lo:.0%}, {hi:.0%}]")
            if spoken_share < bet["main_bet"]["spoken_share_min"]:
                errors.append(
                    f"E45 主赌局口播占比 {spoken_share:.0%} 低于下限 {bet['main_bet']['spoken_share_min']:.0%}"
                )
        else:
            notes.append("主赌局跨满全部场景，占比恒为 100%，跳过 E45 占比校验")
    elif unit_seq and scene_stats and len(unit_seq) != len(scene_stats):
        warnings.append(
            f"E45 场次表 {len(unit_seq)} 行与正文 {len(scene_stats)} 个场景头数量不一致，无法校验时长占比"
        )

    return errors, warnings, notes, metrics


# ---------------------------------------------------------------------------
# Main script check
# ---------------------------------------------------------------------------

def check_script(
    text: str,
    fmt: str = "standard",
    *,
    mode: str = "dialogue",
    market: str = "general",
    prev_text: str | None = None,
    ledger_text: str | None = None,
    scene_table_text: str | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = config or load_config()
    bounds = get_bounds(cfg, fmt, mode)
    dl = cfg["dialogue_length"]

    errors: list[str] = []
    warnings: list[str] = []
    notes: list[str] = []

    raw_lines = [line.strip() for line in text.splitlines() if line.strip()]
    lines = [
        line
        for line in raw_lines
        # 场景头允许写成 Markdown 标题（## EP001-SC001 ...），不能被 # 过滤误杀
        if (not line.startswith("#") or SCENE_ID_HEADER_RE.match(line))
        and not line.startswith(">")
        and not re.match(r"^[-=*]{3,}$", line)
    ]
    if not lines:
        return {"ok": False, "errors": ["剧本正文为空"], "warnings": [], "notes": [], "metrics": {}}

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
    scene_stats: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    story_lines: list[tuple[int, str, str]] = []
    narration_chunks: list[str] = []
    dialogue_chunks: list[str] = []
    dialogue_lengths: list[int] = []
    speakers: set[str] = set()
    os_lines: list[tuple[int, str]] = []
    vo_lines: list[tuple[int, str]] = []
    action_lines = 0
    action_han = 0
    spoken_chars = 0
    dialogue_line_count = 0
    dialogue_streak = 0
    max_dialogue_streak = 0
    short_dialogue_streak = 0
    max_short_dialogue_streak = 0
    window_dialogue_han = 0
    max_window_dialogue_han = 0
    vocal_cue_count = 0
    prev_was_os_vo = False
    seen_text_so_far = ""
    cliffhanger_summary = ""
    scene_hooks: list[str] = []
    recap_lines: list[int] = []
    pleasantry_lines: list[int] = []
    last_action_body = ""
    pending_action_for_recap = ""
    first_dialogue_lines: list[str] = []
    scene_transitions: list[tuple[int, str, str, str]] = []

    shot_tags = E27_SHOT_TAG_RE.findall(text)
    if len(shot_tags) > 2:
        warnings.append(f"E27 剧本正文出现 {len(shot_tags)} 处镜头标签（如 {shot_tags[0]}），镜头调度应留给分镜层")

    def _new_scene(loc: str, meta: str, sid: str) -> None:
        nonlocal cur
        if cur is not None:
            cur["est_seconds"] = round(
                cur["spoken_han"] / cfg["duration_formula"]["chars_per_second"]
                + cur["action_lines"] * bounds["action_s"],
                2,
            )
            scene_stats.append(cur)
        cur = {
            "sid": sid,
            "loc": loc,
            "meta": meta,
            "spoken_han": 0,
            "action_lines": 0,
            "dialogue_lines": 0,
            "action_bodies": [],
            "est_seconds": 0.0,
        }

    for idx, line in enumerate(lines, 1):
        if m_cliff := CLIFFHANGER_LINE_RE.match(line):
            cliffhanger_summary = m_cliff.group("text").strip()
            continue
        if m_hook := SCENE_HOOK_LINE_RE.match(line):
            scene_hooks.append(m_hook.group("text").strip())
            seen_text_so_far += "\n" + line
            continue

        m_sid = SCENE_ID_HEADER_RE.match(line)
        m_scene = m_sid or SCENE_HEADER_RE.match(line)
        if m_scene:
            if m_sid:
                loc = m_sid.group("loc").strip()
                meta = m_sid.group("meta").strip()
                sid = m_sid.group("sid")
            else:
                loc = m_scene.group("loc").strip()
                meta = (m_scene.group("meta") or "").strip()
                sid = ""
            if scenes and scenes[-1] == (loc, meta):
                warnings.append(f"E40 第 {idx} 行疑似同空间同时段假切场：「{loc}（{meta}）」")
            if scenes and last_action_body:
                scene_transitions.append((idx, last_action_body, loc, meta, len(scenes)))
            scenes.append((loc, meta))
            _new_scene(loc, meta, sid)
            last_action_body = ""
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
            pending_action_for_recap = body
            last_action_body = body
            if cur is not None:
                cur["action_lines"] += 1
                cur["action_bodies"].append(body)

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
                if cur is not None:
                    cur["spoken_han"] += han_count(spoken)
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
                if cur is not None:
                    cur["spoken_han"] += han_count(spoken)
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
                dialogue_lengths.append(chars)
                if cur is not None:
                    cur["spoken_han"] += chars
                    cur["dialogue_lines"] += 1
                if len(first_dialogue_lines) < cfg["opening_30s"]["chip_within_first_n_dialogue_lines"]:
                    first_dialogue_lines.append(spoken)

                if chars <= dl["tiny_line_max_han"]:
                    short_dialogue_streak += 1
                    max_short_dialogue_streak = max(max_short_dialogue_streak, short_dialogue_streak)
                else:
                    short_dialogue_streak = 0

                clauses = [han_count(c) for c in re.split(r"[，,。！？!?;；]+", spoken) if han_count(c) > 0]
                if clauses and max(clauses) > dl["max_clause_han"]:
                    warnings.append(
                        f"第 {idx} 行台词单气口 {max(clauses)} 字 (>{dl['max_clause_han']} 字)，建议按气口拆短"
                    )
                if chars > dl["max_line_han"]:
                    warnings.append(
                        f"第 {idx} 行台词 {chars} 字 (>{dl['max_line_han']} 字)，建议拆成两句或插动作断开"
                    )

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

                # E47 waste-line heuristics
                if pending_action_for_recap and chars <= 20:
                    shared = _han_ngrams(spoken) & _han_ngrams(pending_action_for_recap)
                    if len(shared) >= 2:
                        warnings.append(
                            f"E47 疑似复述刚演完的动作（第 {idx} 行）：台词与上一行动作共享片段「{'/'.join(sorted(shared)[:3])}」"
                        )
                pending_action_for_recap = ""
                if E47_RECAP_MARKERS.search(spoken):
                    recap_lines.append(idx)
                if E47_PLEASANTRY_RE.match(spoken):
                    pleasantry_lines.append(idx)

        if is_os_vo and prev_was_os_vo:
            errors.append(f"E13 第 {idx} 行出现连续 [OS]/[VO]，禁止两条独白/旁白连排")
        prev_was_os_vo = is_os_vo
        seen_text_so_far += "\n" + line

    if cur is not None:
        cur["est_seconds"] = round(
            cur["spoken_han"] / cfg["duration_formula"]["chars_per_second"]
            + cur["action_lines"] * bounds["action_s"],
            2,
        )
        scene_stats.append(cur)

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
        errors.append("E3 缺少有效场景头（如 ## EP001-SC001 内 · 地点 · 夜），无法定位时空与镜头")
    if len(scenes) > bounds["max_scenes"]:
        warnings.append(f"E3 本集场景数 {len(scenes)} 超过 {fmt} 推荐上限 {bounds['max_scenes']}，易稀释单场张力")
    if len(scenes) < bounds["min_scenes"]:
        warnings.append(f"E3 本集场景数 {len(scenes)} 低于 {fmt} 推荐下限 {bounds['min_scenes']}")

    # P2-10: E40 x max_scenes linkage
    if len(scenes) >= bounds["max_scenes"] and len({loc for loc, _ in scenes}) == 1:
        errors.append(
            f"E40 场景数已达上限 {bounds['max_scenes']} 但全部场景同地点「{scenes[0][0]}」，"
            "疑似用同空间时段切分凑场次"
        )

    if spoken_chars < bounds["min_spoken_han"]:
        errors.append(
            f"E20 口播血肉不足：纯口播仅 {spoken_chars} 字（{fmt}/{mode} 最低硬线 {bounds['min_spoken_han']} 字），"
            "疑似写成大纲式流水账，请补足多轮真实攻防对白"
        )
    if spoken_chars > bounds["max_spoken_han"]:
        warnings.append(
            f"E20 口播超上限：纯口播 {spoken_chars} 字（{fmt}/{mode} 上限 {bounds['max_spoken_han']} 字），"
            "易超出目标时长，建议压掉重复信息而非压缩句长"
        )
    if dialogue_line_count < bounds["min_dialogue_lines"]:
        errors.append(
            f"E20 对白回合不足：有效对白仅 {dialogue_line_count} 句（{fmt}/{mode} 最低硬线 {bounds['min_dialogue_lines']} 句），"
            "请展开施压→反刺探→加码→反杀的真实你来我往"
        )
    if dialogue_line_count > bounds["max_dialogue_lines"]:
        warnings.append(
            f"E20 对白回合超上限：有效对白 {dialogue_line_count} 句（{fmt}/{mode} 上限 {bounds['max_dialogue_lines']} 句）"
        )
    if action_lines < bounds["min_action_lines"]:
        warnings.append(f"E20 动作行不足：{action_lines} 行（{fmt}/{mode} 下限 {bounds['min_action_lines']} 行）")
    if action_lines > bounds["max_action_lines"]:
        warnings.append(f"E20 动作行超上限：{action_lines} 行（{fmt}/{mode} 上限 {bounds['max_action_lines']} 行）")

    if max_dialogue_streak >= 7:
        warnings.append(f"E24 出现连续 {max_dialogue_streak} 句纯对白未穿插 △ 视觉动作，易沦为站桩念经")
    if max_window_dialogue_han > 140:
        warnings.append(f"E19b 单段连续对白达 {max_window_dialogue_han} 字 (>140 字)，建议插入动作或道具交互打断")
    if dialogue_line_count >= 6 and vocal_cue_count == 0:
        warnings.append("E18b 整集零声音/语气括号标注，请为关键台词补齐「（画面词｜语气词）」以驱动表演与原生有声")
    if mode == "action" and len(speakers) < 2:
        warnings.append("E23 行动坚持型（②）缺少质疑者/嘴替配角声口，易导致独角戏乏味")

    # E19 (v2): per-scene accumulation instead of per continuous run
    scene_dialogue_cap = bounds["max_spoken_han"] * 0.85
    for s in scene_stats:
        if s["spoken_han"] > scene_dialogue_cap:
            warnings.append(
                f"E19 场景 {s['sid'] or s['loc']} 口播 {s['spoken_han']} 字 > 单场上限 {scene_dialogue_cap:.0f} 字，"
                "单场吃掉全集对白，其余场景过浅"
            )

    # E46: dialogue length distribution (asymmetric: short has cap only, long has floor only)
    dist_metrics: dict[str, Any] = {}
    if len(dialogue_lengths) >= 8:
        total = len(dialogue_lengths)
        sk = sum(1 for n in dialogue_lengths if dl["short_knife"]["min_han"] <= n <= dl["short_knife"]["max_han"])
        md = sum(1 for n in dialogue_lengths if dl["medium"]["min_han"] <= n <= dl["medium"]["max_han"])
        lg = sum(1 for n in dialogue_lengths if dl["long"]["min_han"] <= n <= dl["long"]["max_han"])
        shares = {"short_knife": sk / total, "medium": md / total, "long": lg / total}
        dist_metrics = {k: round(v, 3) for k, v in shares.items()}
        dist_metrics["other"] = round((total - sk - md - lg) / total, 3)

        if shares["short_knife"] > dl["short_knife"]["share_max"]:
            warnings.append(
                f"E46 短刀句偏多：占 {shares['short_knife']:.0%} > 上限 {dl['short_knife']['share_max']:.0%}，"
                "台词有碎片化风险"
            )
        mlo, mhi = dl["medium"]["share_range"]
        if shares["medium"] < mlo or shares["medium"] > mhi:
            warnings.append(f"E46 中句占比 {shares['medium']:.0%} 偏离目标 [{mlo:.0%}, {mhi:.0%}]")
        if shares["long"] < dl["long"]["share_min"]:
            warnings.append(
                f"E46 长句偏少：占 {shares['long']:.0%} < 下限 {dl['long']['share_min']:.0%}，"
                "人物可能说不出一句完整盘算"
            )
        if shares["short_knife"] > dl["error_short_knife_share_above"]:
            errors.append(
                f"E46 电报体：短刀句占 {shares['short_knife']:.0%} > {dl['error_short_knife_share_above']:.0%}，"
                "台词被压成碎片，请补长句承载完整盘算"
            )
        if shares["long"] < dl["error_long_share_below"]:
            errors.append(
                f"E46 缺长句：21–40 字长句仅占 {shares['long']:.0%} < {dl['error_long_share_below']:.0%}，"
                "人物说不出一句完整盘算"
            )
    else:
        notes.append(f"对白仅 {len(dialogue_lengths)} 句（<8），E46 句长分布不做判定")

    if max_short_dialogue_streak > dl["max_consecutive_tiny_lines"]:
        errors.append(
            f"E46 连续 {max_short_dialogue_streak} 句 ≤{dl['tiny_line_max_han']} 字超短台词"
            f"（上限 {dl['max_consecutive_tiny_lines']} 句），疑似为压字数把句子剁碎"
        )

    # E47: waste lines
    if len(recap_lines) >= 2:
        warnings.append(
            f"E47 疑似互背旧事：第 {recap_lines} 行等多处出现「当年/三年前/那时候」类背景复述，"
            "熟人之间不替观众背诵双方心知肚明的旧事"
        )
    if pleasantry_lines:
        warnings.append(f"E47 疑似无功能寒暄：第 {pleasantry_lines} 行为纯客套句，请改为带盘算的台词")

    # E48: scene transition gaps（前场末行动作 或 后场首行动作 任一交代了空间转移即放行）
    for idx, prev_action, loc, meta, scene_idx in scene_transitions:
        next_first_action = ""
        if scene_idx < len(scene_stats) and scene_stats[scene_idx]["action_bodies"]:
            next_first_action = scene_stats[scene_idx]["action_bodies"][0]
        if not E48_TRANSFER_CUE_RE.search(prev_action) and not E48_TRANSFER_CUE_RE.search(next_first_action):
            warnings.append(
                f"E48 换场跳空：第 {idx} 行切入「{loc}（{meta}）」前后均未交代出口或空间转移"
            )

    # E49: opening chip
    if first_dialogue_lines and not any(E49_CHIP_RE.search(d) for d in first_dialogue_lines):
        warnings.append(
            f"E49 SC001 前 {len(first_dialogue_lines)} 句对白未亮出具体筹码"
            "（钱/名额/时限/物证），前 30 秒抓不住人"
        )

    narration_text = "\n".join(narration_chunks)
    body_text = "\n".join(item[2] for item in story_lines)
    for pat in PIVOT_PATTERNS:
        for m in pat.finditer(narration_text):
            warnings.append(f"疑似 AI 翻案腔（叙述/动作层）：「{m.group(0)}」，建议正面直给判断与画面证据")
    # 破折号只查正文通道，不查元信息行（【本集断章卡点】等允许用破折号做说明）
    if "——" in body_text:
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
    if total_body_han >= 100 and (
        spoken_ratio < bounds["min_spoken_ratio"] or spoken_ratio > bounds["max_spoken_ratio"]
    ):
        warnings.append(
            f"E21 对白字数占比 {spoken_ratio:.0%} 偏离 {mode} 模式推荐区间 "
            f"[{bounds['min_spoken_ratio']:.0%}, {bounds['max_spoken_ratio']:.0%}]"
        )

    est_seconds = round(
        spoken_chars / cfg["duration_formula"]["chars_per_second"]
        + action_lines * bounds["action_s"]
        + cfg["duration_formula"]["breath_seconds"],
        1,
    )
    if est_seconds < bounds["min_s"] or est_seconds > bounds["max_s"]:
        warnings.append(f"预估时长 {est_seconds}s 偏离 {fmt} 推荐区间 [{bounds['min_s']}s, {bounds['max_s']}s]")

    if max_short_dialogue_streak >= 5 and max_short_dialogue_streak <= dl["max_consecutive_tiny_lines"]:
        notes.append(
            f"N12 保护提示：出现连续 {max_short_dialogue_streak} 句 ≤{dl['tiny_line_max_han']} 字超短台词，"
            "注意别为压缩字数把自然句子剁碎"
        )
    if mode == "dialogue" and dialogue_line_count > 0 and action_lines > dialogue_line_count * 2:
        notes.append("N13 保护提示：对话型剧本中动作行超过对白行 2 倍，核查是否存在低信息量注水动作")
    if est_seconds < bounds["min_s"] + 8 and not cliffhanger_summary:
        notes.append("N14 保护提示：时长贴近下限且未标注【本集断章卡点】，核查集尾张力是否过干")
    if scene_hooks and len(scene_hooks) < len(scenes):
        notes.append(f"N15 保护提示：{len(scenes)} 个场景仅 {len(scene_hooks)} 个【场尾钩子】，核查是否漏标")

    table_src = scene_table_text if scene_table_text is not None else text
    table = parse_scene_table(table_src)
    t_err, t_warn, t_note, t_metrics = check_scene_table(table, cfg, fmt, scene_stats)
    errors.extend(t_err)
    warnings.extend(t_warn)
    notes.extend(t_note)

    if prev_text:
        prev_dialogues = {d for d in _extract_dialogue_lines(prev_text) if han_count(d) >= 8}
        repeated = [d for d in dialogue_chunks if d in prev_dialogues]
        if repeated:
            warnings.append(f"E8 跨集台词复读：与上集完全重复 {len(repeated)} 句（如「{repeated[0][:16]}」）")
        prev_cliff_match = re.search(r"【本集断章卡点】\s*(.+)", prev_text)
        if prev_cliff_match:
            keywords = [
                w for w in re.findall(r"[\u4e00-\u9fff]{2,4}", prev_cliff_match.group(1))
                if w not in {"画面", "切黑", "悬念", "本集"}
            ]
            opening_window = "\n".join(item[2] for item in story_lines[:10])
            if keywords and not any(k in opening_window for k in keywords[:5]):
                warnings.append(
                    f"C1 跨集断章接续预警：上集断章关键词 {keywords[:4]} 未在本集前 10 行正面接住"
                )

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

    metrics = {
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
        "max_short_dialogue_streak": max_short_dialogue_streak,
        "spoken_ratio": round(spoken_ratio, 3),
        "conjunctions_per_1k": round(conj_per_k, 2),
        "sentence_cv": round(cv, 3) if cv is not None else None,
        "estimated_duration_s": est_seconds,
        "scene_hooks": len(scene_hooks),
        "dialogue_length_shares": dist_metrics,
        "per_scene": [
            {
                "sid": s["sid"],
                "loc": s["loc"],
                "spoken_han": s["spoken_han"],
                "action_lines": s["action_lines"],
                "est_seconds": s["est_seconds"],
            }
            for s in scene_stats
        ],
    }
    metrics.update(t_metrics)

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "notes": notes,
        "metrics": metrics,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="校验短剧剧本、视听可拍性、反 AI 文风与跨集连续性")
    parser.add_argument("path", help="剧本文本或 Markdown 文件路径（Layer B 纯净正文）")
    parser.add_argument(
        "--format",
        dest="fmt",
        choices=tuple(FALLBACK_CONFIG["formats"]),
        default="standard",
        help="体裁档位（默认 standard）",
    )
    parser.add_argument(
        "--mode",
        choices=tuple(FALLBACK_CONFIG["modes"]),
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
    parser.add_argument("--scene-table", help="可选：Layer A 场次表文件路径（缺省时从正文同文件解析）")
    parser.add_argument("--config", help="可选：script-config.json 路径（缺省用 assets/script-config.json）")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    args = parser.parse_args()

    cfg = load_config(Path(args.config) if args.config else None)
    text = Path(args.path).read_text(encoding="utf-8")
    prev_text = Path(args.prev).read_text(encoding="utf-8") if args.prev else None
    ledger_text = Path(args.ledger).read_text(encoding="utf-8") if args.ledger else None
    scene_table_text = Path(args.scene_table).read_text(encoding="utf-8") if args.scene_table else None

    result = check_script(
        text,
        args.fmt,
        mode=args.mode,
        market=args.market,
        prev_text=prev_text,
        ledger_text=ledger_text,
        scene_table_text=scene_table_text,
        config=cfg,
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
