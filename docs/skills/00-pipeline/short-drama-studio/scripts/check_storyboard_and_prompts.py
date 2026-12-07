#!/usr/bin/env python3
"""Deterministic soft-gate validator for 4-layer storyboard & multi-model prompt specs.

Supports product-grade multi-model video dialects:
  seedance-2.5 | seedance-2.0 | minimax-h3 | hailuo-2.3 | kling-4.0 | kling-3.0
  wan-3.0 | wan-2.6 | veo-3.1 | sora-2 | vidu-q2 | vidu-q3 | generic

Input JSON shape:
{
  "model": "seedance-2.5",
  "shots": [
    {
      "shot_id": "SHOT-01",
      "duration_s": 5,
      "channel": "image_to_video",
      "first_frame_media_id": "101",
      "last_frame_media_id": null,
      "reference_media_ids": [],
      "reference_roles": [
        {"slot": 1, "subject_id": "char_linwan", "form_id": "base", "role": "主体"}
      ],
      "chain_depth": 0,
      "keyframe_prompt": "...",
      "video_prompt": "..."
    }
  ]
}

Exit codes:
  0: No blocking deterministic ERRORs (may include WARNINGs).
  1: One or more blocking ERRORs found.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SEEDANCE_TAG_RE = re.compile(r"@(?:图片|Image\s*)(\d+)", re.IGNORECASE)
H3_TAG_RE = re.compile(r"<Picture\s+(\d+)>", re.IGNORECASE)
KLING_TAG_RE = re.compile(r"@Image(\d+)", re.IGNORECASE)
WAN3_TAG_RE = re.compile(r"(?<!@)图(\d+)")
TIME_RANGE_RE = re.compile(r"\[(\d+):(\d{2})\s*[–—\-~至]\s*(\d+):(\d{2})\]")

KEYFRAME_TEMPORAL_RE = re.compile(
    r"镜头(?:缓缓|慢慢|快速|迅速)?(?:推进|拉远|摇向|横移|跟拍|环绕|甩镜)"
    r"|随后(?:转身|起身|走向|抬手)|慢慢(?:抬起|转身|走近)|接着(?:递出|拍桌)"
)
VIDEO_LEAK_RE = re.compile(
    r"承接上一段|接下一大分镜|接下一段|接上段|Director's Read"
    r"|权力转移[：:]|隐藏诉求[：:]|潜台词反差[：:]|戏剧功能[：:]"
)
PINK_ELEPHANT_RE = re.compile(r"不要(?:发光|微笑|笑|出现文字|有雾|看镜头)|别(?:发光|笑|有雾)")
MANNEQUIN_CROWD_RE = re.compile(r"(?:其余人|其他人|背景人物|众人)(?:全部|完全)?(?:静止)?不动")
REFLECTIVE_IGNITE_RE = re.compile(
    r"(?:玉佩|玉镯|金属|匕首|长剑|镜面|镜子)[^，。！？\n]{0,12}(?:反射火光|刺眼高光|闪耀光点|泛着火光)"
)
AI_CLICHE_IMAGE_RE = re.compile(
    r"\b(?:8K|16K|HDR|cinematic|photorealistic|hyperrealistic|masterpiece)\b"
    r"|超写实|大师杰作|完美无瑕|水光肌|零毛孔",
    re.IGNORECASE,
)
ASSET_FLAT_FINGERPRINT_RE = re.compile(r"棚拍平光|中性平光|纯白背景|无缝白底|三视图|四视图")
CHAR_4GRID_RE = re.compile(r"(?:四宫格|2[×xX]2|四视图).{0,80}(?:正面|全身)|(?:左上|右上|左下|右下)")
PROP_4GRID_RE = re.compile(r"(?:四宫格|2[×xX]2|四视图).{0,80}(?:正面|侧面|背面|细节)|(?:左上|右上|左下|右下)")
SCENE_5GRID_RE = re.compile(r"(?:五宫格|共\s*5\s*格|九宫格|3[×xX]3)")
SINGLE_FRAME_EXTRACT_HINT_RE = re.compile(r"单画面|单一完整|严禁分屏|禁.*分屏|不继承.*四宫格|不继承.*五宫格")

MODEL_PROFILES: dict[str, dict] = {
    "seedance-2.5": {
        "max_refs": 30,
        "sweet_refs": 8,
        "min_s": 4,
        "max_s": 30,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 4000,
        "ref_style": "seedance",
    },
    "seedance-2.0": {
        "max_refs": 9,
        "sweet_refs": 5,
        "min_s": 4,
        "max_s": 15,
        "flf_supported": False,
        "flf_r2v_exclusive": True,
        "timestamps": "forbid",
        "vid_cap": 3000,
        "ref_style": "seedance",
    },
    "minimax-h3": {
        "max_refs": 9,
        "sweet_refs": 6,
        "min_s": 4,
        "max_s": 15,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 7000,
        "ref_style": "h3",
    },
    "hailuo-2.3": {
        "max_refs": 1,
        "sweet_refs": 1,
        "min_s": 6,
        "max_s": 10,
        "flf_supported": False,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 2000,
        "ref_style": "generic",
    },
    "kling-4.0": {
        "max_refs": 10,
        "sweet_refs": 6,
        "min_s": 3,
        "max_s": 30,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 2500,
        "ref_style": "kling",
    },
    "kling-3.0": {
        "max_refs": 7,
        "sweet_refs": 5,
        "min_s": 3,
        "max_s": 15,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 2500,
        "ref_style": "kling",
    },
    "wan-3.0": {
        "max_refs": 10,
        "sweet_refs": 6,
        "min_s": 2,
        "max_s": 30,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 20000,
        "ref_style": "wan3",
    },
    "wan-2.6": {
        "max_refs": 6,
        "sweet_refs": 4,
        "min_s": 5,
        "max_s": 15,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 4000,
        "ref_style": "generic",
    },
    "veo-3.1": {
        "max_refs": 3,
        "sweet_refs": 3,
        "min_s": 4,
        "max_s": 8,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 4000,
        "ref_style": "prose",
    },
    "sora-2": {
        "max_refs": 3,
        "sweet_refs": 2,
        "min_s": 4,
        "max_s": 20,
        "flf_supported": False,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 4000,
        "ref_style": "prose",
    },
    "vidu-q2": {
        "max_refs": 7,
        "sweet_refs": 4,
        "min_s": 4,
        "max_s": 8,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 2048,
        "ref_style": "generic",
    },
    "vidu-q3": {
        "max_refs": 7,
        "sweet_refs": 5,
        "min_s": 4,
        "max_s": 16,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 2048,
        "ref_style": "generic",
    },
    "generic": {
        "max_refs": 10,
        "sweet_refs": 6,
        "min_s": 2,
        "max_s": 30,
        "flf_supported": True,
        "flf_r2v_exclusive": True,
        "timestamps": "allow",
        "vid_cap": 4000,
        "ref_style": "generic",
    },
}


def resolve_profile(raw_model: str) -> tuple[str, dict]:
    m = raw_model.lower().strip()
    if "seedance" in m:
        key = "seedance-2.0" if ("2.0" in m or "2-0" in m) else "seedance-2.5"
    elif "h3" in m or "minimax" in m:
        key = "minimax-h3"
    elif "hailuo" in m and "2.3" in m:
        key = "hailuo-2.3"
    elif "kling" in m:
        key = "kling-3.0" if ("3.0" in m or "3-0" in m or "o3" in m) else "kling-4.0"
    elif "wan" in m:
        key = "wan-2.6" if ("2.6" in m or "2-6" in m) else "wan-3.0"
    elif "veo" in m:
        key = "veo-3.1"
    elif "sora" in m:
        key = "sora-2"
    elif "vidu" in m:
        key = "vidu-q2" if "q2" in m else "vidu-q3"
    else:
        key = m if m in MODEL_PROFILES else "generic"
    return key, MODEL_PROFILES[key]


def _to_seconds(mm: str, ss: str) -> int:
    return int(mm) * 60 + int(ss)


def check_shot(shot: dict, default_model: str) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    sid = str(shot.get("shot_id") or "UNKNOWN")
    model_raw = str(shot.get("model") or default_model)
    model_key, profile = resolve_profile(model_raw)

    channel = shot.get("channel") or shot.get("video_operation")
    first_id = shot.get("first_frame_media_id")
    last_id = shot.get("last_frame_media_id")
    refs = shot.get("reference_media_ids") or []
    roles = shot.get("reference_roles") or []
    duration_s = shot.get("duration_s")
    if duration_s is None and isinstance(shot.get("duration_ms"), int):
        duration_s = round(shot["duration_ms"] / 1000)
    chain_depth = int(shot.get("chain_depth") or 0)
    kf_prompt = str(shot.get("keyframe_prompt") or "")
    vid_prompt = str(shot.get("video_prompt") or "")

    # 1. Dual-channel mutual exclusion & model limits
    if last_id and not first_id:
        errors.append(f"{sid}: 提供了 last_frame_media_id 但缺少 first_frame_media_id")
    if profile["flf_r2v_exclusive"] and first_id and refs:
        errors.append(
            f"{sid}: 违反双通道互斥——first_frame_media_id 与 reference_media_ids 不能同时传入"
        )
    if channel == "image_to_video" and refs and not first_id and len(refs) > 2:
        errors.append(f"{sid}: image_to_video 通道最多 2 张首尾帧，多参考请改用 reference_to_video")
    if channel == "reference_to_video" and first_id:
        errors.append(f"{sid}: reference_to_video 通道禁止同时传 first_frame_media_id")
    if not profile["flf_supported"] and first_id and last_id:
        errors.append(f"{sid}: 目标模型 {model_key} 不支持首尾帧双图插值（FLF2V）")

    max_refs = profile["max_refs"]
    sweet_refs = profile["sweet_refs"]
    if len(refs) > max_refs:
        errors.append(f"{sid}: 参考图数量 {len(refs)} 超过模型 {model_key} 上限 {max_refs}")
    elif len(refs) > sweet_refs:
        warnings.append(
            f"{sid}: 参考图 {len(refs)} 张高于 {model_key} 稳定甜区 (≤{sweet_refs})，请核实每张职责"
        )

    # 2. Dialect-aware reference tag & cross-model leak validation
    ref_style = profile["ref_style"]
    seedance_tags = [int(n) for n in SEEDANCE_TAG_RE.findall(vid_prompt)]
    h3_tags = [int(n) for n in H3_TAG_RE.findall(vid_prompt)]
    wan3_tags = [int(n) for n in WAN3_TAG_RE.findall(vid_prompt)]

    if first_id and (seedance_tags or h3_tags):
        errors.append(f"{sid}: 首帧/首尾帧通道禁止在视频提示词中出现 @图片N / <Picture N> 标签")

    if ref_style == "seedance":
        for idx in seedance_tags:
            if idx < 1 or idx > len(refs):
                errors.append(
                    f"{sid}: 视频提示词引用了 @图片{idx}，但实际 reference_media_ids 仅 {len(refs)} 张"
                )
        if h3_tags:
            errors.append(f"{sid}: Seedance 提示词混入了 MiniMax H3 语法 <Picture N>")
    elif ref_style == "h3":
        if seedance_tags:
            errors.append(f"{sid}: MiniMax H3 提示词混入了 Seedance 语法 @图片N，请改用 <Picture N>")
        for idx in h3_tags:
            if idx < 1 or idx > len(refs):
                errors.append(
                    f"{sid}: 视频提示词引用了 <Picture {idx}>，但实际 reference_media_ids 仅 {len(refs)} 张"
                )
        if vid_prompt and "non_diegetic_music" not in vid_prompt:
            warnings.append(
                f"{sid}: MiniMax H3 提示词未声明 non_diegetic_music（无配乐请显式写 non_diegetic_music: N/A）"
            )
    elif ref_style == "wan3":
        if seedance_tags or h3_tags:
            errors.append(f"{sid}: Wan 3.0 提示词禁止使用 @图片N / <Picture N>，请改用 图1 / 图2")
        for idx in wan3_tags:
            if idx < 1 or idx > len(refs):
                errors.append(
                    f"{sid}: 视频提示词引用了 图{idx}，但实际 reference_media_ids 仅 {len(refs)} 张"
                )
    elif ref_style == "prose":
        if seedance_tags or h3_tags:
            errors.append(f"{sid}: {model_key} 不支持 @图片N / <Picture N> 标签，请改用自然语言描述")
    elif ref_style == "kling":
        kling_tags = [int(n) for n in KLING_TAG_RE.findall(vid_prompt)]
        for idx in kling_tags:
            if idx < 1 or idx > len(refs):
                errors.append(
                    f"{sid}: 视频提示词引用了 @Image{idx}，但实际 reference_media_ids 仅 {len(refs)} 张"
                )

    # 3. Same-segment same-character multi-form isolation
    forms_by_subject: dict[str, set[str]] = {}
    for entry in roles:
        subj = entry.get("subject_id")
        form = entry.get("form_id")
        if subj and form:
            forms_by_subject.setdefault(str(subj), set()).add(str(form))
    for subj, forms in forms_by_subject.items():
        if len(forms) > 1:
            errors.append(
                f"{sid}: 违反同段多形态隔离——主体 {subj} 在同一视频段同时挂载了多个形态 {sorted(forms)}"
            )

    # 4. Tail-frame chain depth cap
    if chain_depth > 3 and first_id:
        errors.append(
            f"{sid}: 尾帧连续接力链深={chain_depth} (>3)，必须切 reference_to_video 回溯基础母图重锚"
        )
    elif chain_depth == 3 and first_id:
        warnings.append(f"{sid}: 尾帧链深已达上限 3，下一镜务必回溯基础母图重锚")

    # 5. Four-layer artifact separation checks
    if kf_prompt:
        if len(kf_prompt) > 1500:
            errors.append(f"{sid}: 分镜生图词 {len(kf_prompt)} 字超过 1500 字通用安全上限")
        if m := KEYFRAME_TEMPORAL_RE.search(kf_prompt):
            errors.append(f"{sid}: 分镜生图词混入时间/运镜描述「{m.group(0)}」（须为单快门静帧）")
        if m := AI_CLICHE_IMAGE_RE.search(kf_prompt):
            warnings.append(f"{sid}: 分镜生图词含塑料感 AI 词「{m.group(0)}」，建议替换为可测量物理量")
        if m := ASSET_FLAT_FINGERPRINT_RE.search(kf_prompt):
            warnings.append(f"{sid}: 分镜生图词疑混入资产证件照平光/多视图指纹「{m.group(0)}」")

    if vid_prompt:
        vid_cap = profile["vid_cap"]
        if len(vid_prompt) > vid_cap:
            errors.append(f"{sid}: 视频提示词 {len(vid_prompt)} 字超过 {model_key} 上限 {vid_cap}")
        for m in VIDEO_LEAK_RE.finditer(vid_prompt):
            errors.append(f"{sid}: 视频提示词泄露内部导演/交接话术「{m.group(0)}」")
        if m := PINK_ELEPHANT_RE.search(vid_prompt):
            warnings.append(f"{sid}: 视频正文含粉红大象否定词「{m.group(0)}」，建议正面描述画面")
        if m := MANNEQUIN_CROWD_RE.search(vid_prompt):
            warnings.append(f"{sid}: 出现「{m.group(0)}」易导致群演变木偶，改为具体持续闲事")
        if m := REFLECTIVE_IGNITE_RE.search(vid_prompt):
            warnings.append(f"{sid}: 反光道具写光照词「{m.group(0)}」易触发自燃发光，改为哑光材质色")

        # Timeline checks
        ranges = [
            (_to_seconds(m.group(1), m.group(2)), _to_seconds(m.group(3), m.group(4)))
            for m in TIME_RANGE_RE.finditer(vid_prompt)
        ]
        if ranges:
            if profile["timestamps"] == "forbid":
                errors.append(
                    f"{sid}: {model_key} 禁止使用绝对时间戳，改用 镜头1/镜头2 顺序体 + 末态锁"
                )
            else:
                prev_end = 0
                for seg_idx, (start, end) in enumerate(ranges, 1):
                    if end <= start:
                        errors.append(f"{sid}: 时间段 {seg_idx} 起止无效 ({start}s–{end}s)")
                    if seg_idx == 1 and start != 0:
                        errors.append(f"{sid}: 首段时间戳必须从 0:00 开始，实际为 {start}s")
                    if seg_idx > 1 and start != prev_end:
                        errors.append(
                            f"{sid}: 时间段 {seg_idx} 不连续/重叠（前段止于 {prev_end}s，本段起于 {start}s）"
                        )
                    prev_end = end
                if isinstance(duration_s, int) and prev_end != duration_s:
                    errors.append(
                        f"{sid}: 时间轴总止点 {prev_end}s 与镜头时长 {duration_s}s 不一致"
                    )

    if isinstance(duration_s, int):
        min_s, max_s = profile["min_s"], profile["max_s"]
        if duration_s < min_s or duration_s > max_s:
            errors.append(f"{sid}: 时长 {duration_s}s 超出 {model_key} 合法区间 [{min_s}, {max_s}]")
        elif model_key == "seedance-2.5" and 16 <= duration_s <= 24:
            warnings.append(
                f"{sid}: Seedance 2.5 时长 {duration_s}s 落入 16–24s 尴尬区，建议 4–15s 或 25–30s"
            )

    return errors, warnings


def check_assets(assets: list[dict]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    waves_by_id: dict[str, int] = {}
    ready_ids: set[str] = set()
    for asset in assets:
        aid = str(asset.get("asset_id") or asset.get("name") or "UNKNOWN_ASSET")
        wave = int(asset.get("wave") or 1)
        waves_by_id[aid] = wave
        if asset.get("has_primary") or asset.get("media_id"):
            ready_ids.add(aid)

    for asset in assets:
        aid = str(asset.get("asset_id") or asset.get("name") or "UNKNOWN_ASSET")
        kind = str(asset.get("kind") or "").lower()
        aspect = str(asset.get("aspect") or "").strip()
        prompt = str(asset.get("prompt") or "")
        wave = int(asset.get("wave") or 1)
        ref_ids = [str(r) for r in (asset.get("reference_asset_ids") or [])]

        if aspect and aspect != "16:9":
            errors.append(f"ASSET {aid}: 资产画幅为 {aspect}，默认规范要求统一 16:9 宫格出图")
        if kind == "character" and not CHAR_4GRID_RE.search(prompt):
            errors.append(f"ASSET {aid}: 人物资产提示词缺少 16:9 2×2 四宫格结构描述")
        elif kind == "prop" and not PROP_4GRID_RE.search(prompt):
            errors.append(f"ASSET {aid}: 道具资产提示词缺少 16:9 2×2 四宫格结构描述")
        elif kind == "scene" and not SCENE_5GRID_RE.search(prompt):
            errors.append(f"ASSET {aid}: 场景资产提示词缺少 16:9 五宫格（或九宫格）结构描述")

        if asset.get("preset_id") and (
            CHAR_4GRID_RE.search(prompt)
            or PROP_4GRID_RE.search(prompt)
            or SCENE_5GRID_RE.search(prompt)
        ):
            warnings.append(f"ASSET {aid}: 提示词已自带宫格指令，建议不叠加 preset_id 以防重复冲突")

        for dep in ref_ids:
            if dep == aid:
                errors.append(f"ASSET {aid}: 资产不能自引用自身")
            elif dep in waves_by_id and waves_by_id[dep] >= wave and dep not in ready_ids:
                errors.append(
                    f"ASSET {aid} (Wave {wave}): 引用了同波次或后波次资产 {dep} (Wave {waves_by_id[dep]})，"
                    "必须先等被引用资产在上一波次出图并设为主图"
                )

        tags = [int(n) for n in SEEDANCE_TAG_RE.findall(prompt)]
        for idx in tags:
            if idx < 1 or idx > len(ref_ids):
                errors.append(
                    f"ASSET {aid}: 提示词引用了 @图片{idx}，但 reference_asset_ids 仅 {len(ref_ids)} 项"
                )
        if ref_ids and not tags:
            warnings.append(f"ASSET {aid}: 传入了 {len(ref_ids)} 个 reference_asset_ids，但正文未显式写 @图片1 等槽位锚定")
        if m := AI_CLICHE_IMAGE_RE.search(prompt):
            warnings.append(f"ASSET {aid}: 提示词含塑料感 AI 词「{m.group(0)}」")

    return errors, warnings


def check_package(payload: dict) -> dict:
    model = str(payload.get("model") or payload.get("video_model") or "generic")
    assets = payload.get("assets")
    shots = payload.get("shots")
    if shots is None and "shot_id" in payload:
        shots = [payload]
    if not assets and not shots:
        return {"ok": False, "errors": ["JSON 中缺少非空 assets 或 shots 列表"], "warnings": []}

    all_errors: list[str] = []
    all_warnings: list[str] = []
    checked_assets = 0
    checked_shots = 0
    if isinstance(assets, list) and assets:
        a_errs, a_warns = check_assets(assets)
        all_errors.extend(a_errs)
        all_warnings.extend(a_warns)
        checked_assets = len(assets)
    if isinstance(shots, list) and shots:
        for shot in shots:
            errs, warns = check_shot(shot, model)
            all_errors.extend(errs)
            all_warnings.extend(warns)
        checked_shots = len(shots)
    return {
        "ok": not all_errors,
        "checked_assets": checked_assets,
        "checked_shots": checked_shots,
        "errors": all_errors,
        "warnings": all_warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="校验分镜四层隔离与多模型视频/生图提示词规范")
    parser.add_argument("path", help="分镜与提示词 JSON 文件路径")
    parser.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    args = parser.parse_args()
    payload = json.loads(Path(args.path).read_text(encoding="utf-8"))
    result = check_package(payload)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if result["ok"] else "FAIL"
        print(
            f"[{status}] 资产/分镜提示词校验（资产 {result.get('checked_assets', 0)} 项 · 分镜 {result.get('checked_shots', 0)} 镜）"
        )
        for item in result["errors"]:
            print(f"  [ERROR] {item}")
        for item in result["warnings"]:
            print(f"  [WARN]  {item}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
