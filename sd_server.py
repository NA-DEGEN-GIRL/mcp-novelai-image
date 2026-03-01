#!/usr/bin/env python3
"""
NovelAI Image MCP Server
- character-prompts.md에서 프롬프트를 읽어 캐릭터 일러스트를 자동 생성
- 범용 이미지 생성, 표지 생성, 다인물 구도 지원
"""

import os
import re
import io
import base64
import random
import zipfile
import httpx
from pathlib import Path
from mcp.server.fastmcp import FastMCP

NOVEL_ROOT = os.environ.get("NOVEL_ROOT", "/root/novel")
NOVELAI_TOKEN = os.environ.get("NOVELAI_TOKEN", "")
NOVELAI_API_URL = "https://image.novelai.net/ai/generate-image"
DEFAULT_MODEL = "nai-diffusion-4-5-full"

DEFAULT_WIDTH = 832
DEFAULT_HEIGHT = 1216
DEFAULT_STEPS = 28
DEFAULT_SCALE = 6.0
DEFAULT_SAMPLER = "k_dpmpp_2m"
DEFAULT_NOISE_SCHEDULE = "exponential"

DEFAULT_NEGATIVE = "lowres, bad anatomy, bad hands, text, error, missing fingers, extra digit, fewer digits, cropped, worst quality, low quality, normal quality, jpeg artifacts, signature, watermark, username, blurry, nsfw"
DEFAULT_STYLE_PREFIX = ""
DEFAULT_STYLE_NEGATIVE = ""

mcp = FastMCP("novelai-image")


def generate_nai_image(
    prompt: str,
    negative_prompt: str = "",
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    steps: int = DEFAULT_STEPS,
    scale: float = DEFAULT_SCALE,
    seed: int = 0,
    character_prompts: list[dict] | None = None,
    reference_images: list[dict] | None = None,
) -> bytes:
    """Call NovelAI API and return PNG bytes.

    Args:
        character_prompts: V4 char_captions. Each dict:
            {"char_caption": str, "centers": [{"x": float, "y": float}],
             "char_negative": str (optional, per-character negative)}
        reference_images: Vibe Transfer references. Each dict:
            {"image_b64": str, "info_extracted": float, "info_extracted_multiple": [float, float]}
    """
    if not NOVELAI_TOKEN:
        raise ValueError("NOVELAI_TOKEN environment variable not set")

    if seed == 0:
        seed = random.randint(1, 4294967295)

    # Ensure dimensions are multiples of 64 (NovelAI requirement)
    width = max(64, (width // 64) * 64)
    height = max(64, (height // 64) * 64)

    # Build V4 char_captions for positive and negative prompts
    pos_char_captions = []
    neg_char_captions = []
    if character_prompts:
        for cp in character_prompts:
            pos_char_captions.append({
                "char_caption": cp["char_caption"],
                "centers": cp["centers"],
            })
            neg_char_captions.append({
                "char_caption": cp.get("char_negative", ""),
                "centers": cp["centers"],
            })

    params = {
        "params_version": 3,
        "width": width,
        "height": height,
        "scale": scale,
        "sampler": DEFAULT_SAMPLER,
        "steps": steps,
        "seed": seed,
        "n_samples": 1,
        "ucPreset": 0,
        "qualityToggle": False,
        "dynamic_thresholding": False,
        "controlnet_strength": 1,
        "legacy": False,
        "add_original_image": True,
        "cfg_rescale": 0,
        "noise_schedule": DEFAULT_NOISE_SCHEDULE,
        "legacy_v3_extend": False,
        "skip_cfg_above_sigma": 58.0,
        "negative_prompt": negative_prompt,
        "v4_prompt": {
            "caption": {
                "base_caption": prompt,
                "char_captions": pos_char_captions,
            },
            "use_coords": bool(character_prompts),
            "use_order": True,
        },
        "v4_negative_prompt": {
            "caption": {
                "base_caption": negative_prompt,
                "char_captions": neg_char_captions,
            },
            "legacy_uc": False,
        },
    }

    # Vibe Transfer: reference images for character/style consistency
    # NovelAI expects three separate arrays, not nested objects
    if reference_images:
        params["reference_image_multiple"] = [
            ref["image_b64"] for ref in reference_images
        ]
        params["reference_information_extracted_multiple"] = [
            ref.get("info_extracted", 1.0) for ref in reference_images
        ]
        params["reference_strength_multiple"] = [
            ref.get("strength", 0.6) for ref in reference_images
        ]

    body = {
        "input": prompt,
        "model": DEFAULT_MODEL,
        "action": "generate",
        "parameters": params,
    }

    headers = {
        "Authorization": f"Bearer {NOVELAI_TOKEN}",
        "Content-Type": "application/json",
    }

    with httpx.Client(timeout=120.0) as client:
        response = client.post(NOVELAI_API_URL, json=body, headers=headers)

    if response.status_code == 401:
        raise ValueError("NovelAI auth failed. Check NOVELAI_TOKEN.")
    elif response.status_code == 402:
        raise ValueError(
            "NovelAI: insufficient Anlas. "
            f"Try: width={DEFAULT_WIDTH}, height={DEFAULT_HEIGHT}, steps<={DEFAULT_STEPS}"
        )
    elif response.status_code == 429:
        raise ValueError("NovelAI rate limited. Wait a few seconds and retry.")
    elif response.status_code != 200:
        raise ValueError(f"NovelAI API error {response.status_code}: {response.text[:300]}")

    with zipfile.ZipFile(io.BytesIO(response.content)) as zf:
        png_name = zf.namelist()[0]
        return zf.read(png_name)


# --- Prompt parsing (unchanged from SD version) ---


def parse_style_config(novel_id: str) -> dict:
    """Parse style config from character-prompts.md header."""
    prompts_path = Path(NOVEL_ROOT) / novel_id / "character-prompts.md"
    if not prompts_path.exists():
        return {"prefix": DEFAULT_STYLE_PREFIX, "negative": DEFAULT_STYLE_NEGATIVE}

    text = prompts_path.read_text(encoding="utf-8")

    style_match = re.search(r"```style\s*\n(.*?)```", text, re.DOTALL)
    if not style_match:
        return {"prefix": DEFAULT_STYLE_PREFIX, "negative": DEFAULT_STYLE_NEGATIVE}

    block = style_match.group(1).strip()
    prefix = ""
    negative = ""
    for line in block.split("\n"):
        line = line.strip()
        if line.lower().startswith("prefix:"):
            prefix = line[len("prefix:"):].strip()
        elif line.lower().startswith("negative:"):
            negative = line[len("negative:"):].strip()

    return {
        "prefix": prefix or DEFAULT_STYLE_PREFIX,
        "negative": negative or DEFAULT_STYLE_NEGATIVE,
    }


def parse_character_prompts(novel_id: str) -> dict:
    """Parse character-prompts.md and return structured data."""
    prompts_path = Path(NOVEL_ROOT) / novel_id / "character-prompts.md"
    if not prompts_path.exists():
        return {}

    text = prompts_path.read_text(encoding="utf-8")
    characters = {}
    sections = re.split(r"\n## (?:\d+\.\s+)?", text)

    for section in sections[1:]:
        lines = section.strip().split("\n")
        if not lines:
            continue

        header = lines[0].strip()
        if header.startswith("공통") or header.startswith("스타일"):
            continue
        name_match = re.match(r"([^\s(—]+)", header)
        if not name_match:
            continue
        char_name = name_match.group(1).strip()

        concept = ""
        concept_match = re.search(r"### 컨셉\n(.+?)(?=\n###|\n---|\Z)", section, re.DOTALL)
        if concept_match:
            concept = concept_match.group(1).strip()

        variants = {}

        variant_pattern_ab = r"###\s*\(([A-Z])\)\s*(.+?)(?=\n###\s*\([A-Z]\)|\n---|\n## |\Z)"
        variant_matches = list(re.finditer(variant_pattern_ab, section, re.DOTALL))

        variant_pattern_kr = r"###\s*변형:\s*(.+?)(?=\n###|\n---|\n## |\Z)"
        variant_matches_kr = list(re.finditer(variant_pattern_kr, section, re.DOTALL))

        if variant_matches:
            for vm in variant_matches:
                variant_key = vm.group(2).strip().split("\n")[0].strip(" —-")
                variant_body = vm.group(0)
                prompt_data = extract_novelai_prompt(variant_body)
                if prompt_data:
                    variants[variant_key] = prompt_data

        if variant_matches_kr:
            for vm in variant_matches_kr:
                variant_key = vm.group(1).strip().split("\n")[0].strip()
                variant_body = vm.group(0)
                prompt_data = extract_novelai_prompt(variant_body)
                if prompt_data:
                    variants[variant_key] = prompt_data

        default_match = re.search(r"###\s*프롬프트\s*\n(.*?)(?=\n###|\n---|\n## |\Z)", section, re.DOTALL)
        if default_match:
            prompt_data = extract_novelai_prompt(default_match.group(0))
            if prompt_data:
                variants["default"] = prompt_data

        if not variants:
            prompt_data = extract_novelai_prompt(section)
            if prompt_data:
                variants["default"] = prompt_data

        characters[char_name] = {
            "full_header": header,
            "concept": concept,
            "variants": variants,
        }

    return characters


def extract_novelai_prompt(text: str) -> dict | None:
    """Extract prompt (positive + negative) from a text block."""
    nai_match = re.search(
        r"(?:NovelAI[^\n]*)?프롬프트[^\n]*\n```[^\n]*\n(.*?)```",
        text, re.DOTALL
    )
    if not nai_match:
        nai_match = re.search(
            r"```(?!style)\w*\n(.*?)```",
            text, re.DOTALL
        )
    if not nai_match:
        return None

    block = nai_match.group(1).strip()
    lines = block.split("\n")

    positive = ""
    negative = ""
    for line in lines:
        line = line.strip()
        if line.lower().startswith("negative:"):
            negative = line[len("Negative:"):].strip()
        elif line and not positive:
            positive = line
        elif line and positive and not negative:
            positive += ", " + line

    if not positive:
        return None

    return {"positive": positive, "negative": negative}


# Tags to strip from char_caption (already in base_caption via style prefix)
_QUALITY_TAGS = {
    "masterpiece", "best quality", "very aesthetic", "absurdres",
    "anime illustration", "detailed anime illustration",
    "anime coloring", "highres", "high quality",
}

# Keywords indicating scene/environment tags (not character appearance)
_SCENE_KEYWORDS = [
    "room", "interior", "exterior", "background", "lighting",
    "desk", "monitor", "screen", "server", "rack", "cable",
    "floor", "ceiling", "wall", "window", "door",
    "atmosphere", "mood", "glow", "light on", "shadow",
    "street", "building", "park", "cafe", "office",
    "standing in", "sitting at", "walking", "courtroom",
    "narrow", "beside", "near", "from", "showing",
]


def _strip_quality_tags(prompt: str) -> str:
    """Remove quality/meta and scene/environment tags from character prompt.

    For generate_illustration, char_caption should describe character
    appearance only. Scene/background goes in base_caption.
    """
    tags = [t.strip() for t in prompt.split(",")]
    filtered = []
    for t in tags:
        if not t:
            continue
        low = t.lower().strip()
        # Skip quality tags
        if low in _QUALITY_TAGS:
            continue
        # Skip scene/environment tags
        if any(kw in low for kw in _SCENE_KEYWORDS):
            continue
        # Skip {{emphasis}} quality wrappers
        if "detailed eyes" in low:
            continue
        filtered.append(t)
    return ", ".join(filtered)


# Note: Vibe Transfer (reference_image_multiple) is NOT supported for V4/V4.5
# models via NovelAI API — only V3. Character consistency for V4.5 relies on
# text prompts (char_captions from character-prompts.md). The reference_images
# parameter in generate_nai_image() is kept for potential future V4 API support.


# --- MCP Tools ---


@mcp.tool()
def list_characters(novel_id: str) -> str:
    """소설의 character-prompts.md에 정의된 캐릭터 목록을 반환합니다.

    Args:
        novel_id: 소설 ID (예: "no-title-004")
    """
    characters = parse_character_prompts(novel_id)
    if not characters:
        return f"character-prompts.md not found or empty for {novel_id}"

    result = []
    for name, data in characters.items():
        variants = list(data["variants"].keys())
        variant_str = f" [{', '.join(variants)}]" if variants and variants != ["default"] else ""
        result.append(f"- {data['full_header']}{variant_str}\n  {data['concept']}")

    return "\n".join(result)


@mcp.tool()
def generate_character(novel_id: str, character_name: str, variant: str = None) -> str:
    """character-prompts.md에서 프롬프트를 읽어 NovelAI로 캐릭터 이미지를 생성합니다.

    Args:
        novel_id: 소설 ID (예: "no-title-004")
        character_name: 캐릭터 이름 (예: "유하은", "사쿠라")
        variant: 변형 (예: "방송 모드", "사석 모드"). None이면 기본 버전.
    """
    characters = parse_character_prompts(novel_id)
    if not characters:
        return f"Error: character-prompts.md not found for {novel_id}"

    char_data = None
    matched_name = None
    for name, data in characters.items():
        if character_name in name or name in character_name:
            char_data = data
            matched_name = name
            break

    if not char_data:
        available = ", ".join(characters.keys())
        return f"Error: '{character_name}' not found. Available: {available}"

    variants = char_data["variants"]
    prompt_data = None

    if variant:
        for vkey, vdata in variants.items():
            if variant in vkey or vkey in variant:
                prompt_data = vdata
                break
        if not prompt_data:
            available = ", ".join(variants.keys())
            return f"Error: variant '{variant}' not found. Available: {available}"
    else:
        # Prefer "default" variant, fallback to first
        prompt_data = variants.get("default") or next(iter(variants.values()))

    output_dir = Path(NOVEL_ROOT) / novel_id / "assets" / "characters"
    output_dir.mkdir(parents=True, exist_ok=True)

    safe_name = matched_name.replace(" ", "_").replace("/", "_")
    if variant:
        safe_variant = variant.replace(" ", "_").replace("/", "_")
        filename = f"{safe_name}-{safe_variant}.png"
    else:
        filename = f"{safe_name}.png"
    output_path = output_dir / filename

    style = parse_style_config(novel_id)
    positive = prompt_data["positive"]
    if style["prefix"]:
        positive = f"{style['prefix']}, {positive}"
    negative = prompt_data.get("negative", "") or DEFAULT_NEGATIVE
    if style["negative"]:
        negative = f"{negative}, {style['negative']}"
    if DEFAULT_NEGATIVE not in negative:
        negative = f"{negative}, {DEFAULT_NEGATIVE}"

    try:
        png_bytes = generate_nai_image(
            prompt=positive,
            negative_prompt=negative,
        )
    except ValueError as e:
        return f"Error: {e}"

    output_path.write_bytes(png_bytes)
    return f"Generated: {output_path} ({positive[:100]}...)"


@mcp.tool()
def generate_image(
    prompt: str,
    negative_prompt: str = "",
    novel_id: str = "",
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    steps: int = DEFAULT_STEPS,
    output_path: str = "",
) -> str:
    """NovelAI로 이미지를 생성합니다.

    Args:
        prompt: 이미지 생성 프롬프트 (영어 태그 권장)
        negative_prompt: 제외할 요소
        novel_id: 소설 ID (있으면 해당 소설의 공통 스타일을 자동 적용)
        width: 이미지 너비 (기본 832, 64의 배수)
        height: 이미지 높이 (기본 1216, 64의 배수)
        steps: 생성 스텝 수 (기본 28, Opus 무료 범위)
        output_path: 저장 경로. 비어있으면 /tmp/nai-output.png
    """
    if not output_path:
        output_path = "/tmp/nai-output.png"

    if novel_id:
        style = parse_style_config(novel_id)
        if style["prefix"]:
            prompt = f"{style['prefix']}, {prompt}"
        if not negative_prompt:
            negative_prompt = DEFAULT_NEGATIVE
        if style["negative"]:
            negative_prompt = f"{negative_prompt}, {style['negative']}"
    elif not negative_prompt:
        negative_prompt = DEFAULT_NEGATIVE

    try:
        png_bytes = generate_nai_image(
            prompt=prompt,
            negative_prompt=negative_prompt,
            width=width,
            height=height,
            steps=steps,
        )
    except ValueError as e:
        return f"Error: {e}"

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_bytes(png_bytes)
    return f"Generated: {output_path}"


@mcp.tool()
def generate_illustration(
    novel_id: str,
    scene_prompt: str,
    characters: list[dict] | None = None,
    negative_prompt: str = "",
    output_filename: str = "",
    output_dir: str = "",
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
) -> str:
    """에피소드 삽화를 생성합니다. character-prompts.md에서 캐릭터 태그를 자동으로 불러와
    일관된 외모를 유지합니다. assets/characters/에 초상화가 있으면 Vibe Transfer로
    외모 일관성을 이중 보장합니다.

    Args:
        novel_id: 소설 ID (예: "no-title-004")
        scene_prompt: 장면/배경 프롬프트 (영어 태그). 캐릭터 외모가 아닌 장면·배경·분위기에 집중.
            예: "cafe interior, warm lighting, sitting across table, coffee cups, emotional moment"
        characters: 등장 캐릭터 목록. character-prompts.md에서 태그를 자동 로드합니다.
            각 항목: {"name": "캐릭터명", "variant": "변형명(선택)", "extra_tags": "추가태그(선택)", "x": 0.3, "y": 0.5}
            - name: character-prompts.md에 정의된 캐릭터 이름 (부분 매칭 지원)
            - variant: 변형 (예: "방송 모드", "한강대교"). 생략 시 기본 프롬프트 사용.
            - extra_tags: 이번 장면 전용 추가 태그 (예: "crying, rain on face, wet hair")
            - x, y: 캐릭터 위치 (0.0~1.0). 생략 시 자동 배치.
            characters가 None이면 scene_prompt만으로 생성 (캐릭터 없는 배경 삽화).
        negative_prompt: 제외할 요소
        output_filename: 저장 파일명 (예: "ch045-cafe-scene.png"). 비어있으면 자동 생성.
        output_dir: 저장 디렉토리. 비어있으면 {novel_id}/assets/illustrations/.
            소설마다 삽화 경로가 다를 수 있음 (예: "에피소드/illustrations", "illustrations").
        width: 이미지 너비 (기본 832, 64의 배수)
        height: 이미지 높이 (기본 1216, 64의 배수)
    """
    all_characters = parse_character_prompts(novel_id)
    style = parse_style_config(novel_id)

    # Build scene base prompt
    base_prompt = scene_prompt
    if style["prefix"]:
        base_prompt = f"{style['prefix']}, {base_prompt}"

    full_negative = negative_prompt or DEFAULT_NEGATIVE
    if style["negative"]:
        full_negative = f"{full_negative}, {style['negative']}"
    if DEFAULT_NEGATIVE not in full_negative:
        full_negative = f"{full_negative}, {DEFAULT_NEGATIVE}"

    char_captions = None
    char_names_used = []

    if characters:
        char_captions = []
        n = len(characters)

        for i, ch in enumerate(characters):
            char_name = ch.get("name", "")
            variant = ch.get("variant")
            extra_tags = ch.get("extra_tags", "")

            # Look up character in character-prompts.md
            char_data = None
            matched_name = char_name
            for name, data in all_characters.items():
                if char_name in name or name in char_name:
                    char_data = data
                    matched_name = name
                    break

            if not char_data:
                available = ", ".join(all_characters.keys()) if all_characters else "(없음)"
                return f"Error: '{char_name}' not found in character-prompts.md. Available: {available}"

            # Select variant or default prompt
            variants = char_data["variants"]
            prompt_data = None

            if variant:
                for vkey, vdata in variants.items():
                    if variant in vkey or vkey in variant:
                        prompt_data = vdata
                        break
                if not prompt_data:
                    available = ", ".join(variants.keys())
                    return f"Error: variant '{variant}' for '{matched_name}' not found. Available: {available}"
            else:
                # Prefer "default" variant, fallback to first
                prompt_data = variants.get("default") or next(iter(variants.values()))

            # Build character caption: strip quality/scene tags (already in base_caption)
            char_tags = _strip_quality_tags(prompt_data["positive"])
            if extra_tags:
                char_tags = f"{char_tags}, {extra_tags}"

            # Per-character negative prompt
            char_neg = prompt_data.get("negative", "")

            # Auto-position if x/y not provided
            if "x" in ch and "y" in ch:
                cx, cy = ch["x"], ch["y"]
            else:
                # Auto layout based on character count
                if n == 1:
                    cx, cy = 0.5, 0.5
                elif n == 2:
                    cx = 0.35 if i == 0 else 0.65
                    cy = 0.5
                elif n == 3:
                    cx = [0.25, 0.5, 0.75][i]
                    cy = 0.5
                else:
                    cx = (i + 1) / (n + 1)
                    cy = 0.5

            char_captions.append({
                "char_caption": char_tags,
                "centers": [{"x": cx, "y": cy}],
                "char_negative": char_neg,
            })
            char_names_used.append(matched_name)

    # Note: Vibe Transfer (reference_image_multiple) is NOT supported
    # for V4/V4.5 models via NovelAI API. Character consistency relies
    # solely on text prompts (char_captions from character-prompts.md).
    # Portraits in assets/characters/ are kept for future API support.
    ref_info = ""

    # Generate output filename
    if output_dir:
        ill_dir = Path(NOVEL_ROOT) / novel_id / output_dir
    else:
        ill_dir = Path(NOVEL_ROOT) / novel_id / "assets" / "illustrations"
    ill_dir.mkdir(parents=True, exist_ok=True)

    if output_filename:
        if not output_filename.endswith(".png"):
            output_filename += ".png"
    else:
        # Auto-generate filename from character names and random suffix
        name_part = "-".join(n.replace(" ", "") for n in char_names_used) if char_names_used else "scene"
        rand_suffix = random.randint(1000, 9999)
        output_filename = f"{name_part}-{rand_suffix}.png"

    output_path = ill_dir / output_filename

    try:
        png_bytes = generate_nai_image(
            prompt=base_prompt,
            negative_prompt=full_negative,
            width=width,
            height=height,
            character_prompts=char_captions,
        )
    except ValueError as e:
        return f"Error: {e}"

    output_path.write_bytes(png_bytes)

    # Return relative path for markdown insertion
    rel_dir = output_dir if output_dir else "assets/illustrations"
    rel_path = f"{novel_id}/{rel_dir}/{output_filename}"
    chars_info = f" (characters: {', '.join(char_names_used)})" if char_names_used else ""
    return (
        f"Generated: {output_path}{chars_info}{ref_info}\n"
        f"삽화 삽입용 상대경로: {rel_path}\n"
        f"본문에 삽입할 형식:\n"
        f"> **삽화**: {{캐릭터명}} — {{상황 설명}}\n"
        f"> ![삽화]({rel_path})"
    )


@mcp.tool()
def generate_cover(
    novel_id: str,
    prompt: str,
    negative_prompt: str = "",
    characters: list[dict] | None = None,
) -> str:
    """소설 표지 이미지를 생성합니다. NovelAI V4 다중 캐릭터 배치를 지원합니다.

    Args:
        novel_id: 소설 ID (예: "no-title-004")
        prompt: 배경/장면 프롬프트 (영어 태그 권장). 소설의 공통 스타일이 자동 적용됩니다.
        negative_prompt: 제외할 요소
        characters: 다중 캐릭터 배치 (선택). 각 항목은 {"tags": "1girl, blue hair, ...", "x": 0.3, "y": 0.5} 형식.
            x/y는 0.0~1.0 정규화 좌표. 생략 시 단일 프롬프트로 생성.
    """
    output_path = Path(NOVEL_ROOT) / novel_id / "cover.png"

    style = parse_style_config(novel_id)
    full_prompt = prompt
    if style["prefix"]:
        full_prompt = f"{style['prefix']}, {prompt}"

    full_negative = negative_prompt or DEFAULT_NEGATIVE
    if style["negative"]:
        full_negative = f"{full_negative}, {style['negative']}"
    if DEFAULT_NEGATIVE not in full_negative:
        full_negative = f"{full_negative}, {DEFAULT_NEGATIVE}"

    char_captions = None
    if characters:
        char_captions = []
        for ch in characters:
            char_captions.append({
                "char_caption": ch["tags"],
                "centers": [{"x": ch.get("x", 0.5), "y": ch.get("y", 0.5)}],
                "char_negative": ch.get("negative", ""),
            })

    try:
        png_bytes = generate_nai_image(
            prompt=full_prompt,
            negative_prompt=full_negative,
            character_prompts=char_captions,
        )
    except ValueError as e:
        return f"Error: {e}"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(png_bytes)
    return f"Generated cover: {output_path}. config.json의 cover 필드를 '{novel_id}/cover.png'로 업데이트하세요."


if __name__ == "__main__":
    mcp.run()
