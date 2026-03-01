# mcp-novelai-image

Claude Code에서 [NovelAI](https://novelai.net) Image API를 호출하여 캐릭터 일러스트, 에피소드 삽화, 표지를 자동 생성하는 MCP 서버.

소설 프로젝트의 `character-prompts.md`에서 캐릭터 외모 태그를 자동으로 불러와 **일관된 외모**를 유지한다.

## 주요 기능

- **캐릭터 일관성**: `character-prompts.md`에서 Danbooru 태그를 파싱하여 V4 `char_captions`로 전달
- **다인물 구도**: NovelAI V4의 좌표 기반 캐릭터 배치 지원 (최대 6인)
- **자동 배치**: 캐릭터 수에 따라 x/y 좌표 자동 계산
- **소설별 공통 스타일**: `character-prompts.md`의 `style` 블록으로 프롬프트 프리픽스/네거티브 자동 적용
- **변형(variant) 지원**: 동일 캐릭터의 다양한 외모 (의상 변경, 변장, 시간 경과 등)

## 요구사항

- Python 3.10+
- [NovelAI](https://novelai.net) 구독 (Opus 권장 — 기본 해상도/스텝에서 무료 생성)

## 설치

```bash
git clone https://github.com/NA-DEGEN-GIRL/mcp-novelai-image.git
cd mcp-novelai-image
pip install -r requirements.txt
```

## Claude Code 연동

`.mcp.json` (프로젝트 루트 또는 `~/.claude/`):

```json
{
  "mcpServers": {
    "novelai-image": {
      "command": "python3",
      "args": ["/path/to/mcp-novelai-image/sd_server.py"],
      "env": {
        "NOVEL_ROOT": "/path/to/your/novel/project",
        "NOVELAI_TOKEN": "your-novelai-token-here"
      }
    }
  }
}
```

### 환경 변수

| 변수 | 필수 | 설명 |
|------|------|------|
| `NOVELAI_TOKEN` | O | NovelAI API 토큰 ([설정 페이지](https://novelai.net/settings)에서 발급) |
| `NOVEL_ROOT` | X | 소설 프로젝트 루트 경로 (기본: `/root/novel`) |

## 제공 Tool

### `list_characters(novel_id)`

`character-prompts.md`에 정의된 캐릭터 목록과 변형(variant)을 반환한다.

### `generate_character(novel_id, character_name, variant?)`

캐릭터 초상화를 생성한다. `character-prompts.md`에서 프롬프트를 읽어 `assets/characters/`에 저장.

- `variant`: 변형명 (예: `"방송 모드"`, `"전투복"`). 생략 시 기본 프롬프트.

### `generate_image(prompt, ...)`

범용 이미지 생성. `novel_id`를 지정하면 해당 소설의 공통 스타일이 자동 적용된다.

| 파라미터 | 기본값 | 설명 |
|----------|--------|------|
| `prompt` | (필수) | Danbooru 태그 기반 프롬프트 |
| `negative_prompt` | 자동 | 제외할 요소 |
| `novel_id` | `""` | 소설 ID (공통 스타일 적용) |
| `width` | 832 | 너비 (64의 배수) |
| `height` | 1216 | 높이 (64의 배수) |
| `steps` | 28 | 생성 스텝 (Opus 무료 범위) |
| `output_path` | `/tmp/nai-output.png` | 저장 경로 |

### `generate_illustration(novel_id, scene_prompt, characters?, ...)`

에피소드 삽화 생성. `character-prompts.md`에서 캐릭터 태그를 **자동 로드**하여 V4 char_captions로 전달한다.

```python
generate_illustration(
    novel_id="my-novel",
    scene_prompt="cafe interior, warm lighting, coffee cups, emotional moment",
    characters=[
        {"name": "캐릭터A", "x": 0.35, "y": 0.5},
        {"name": "캐릭터B", "variant": "사복", "extra_tags": "crying", "x": 0.65, "y": 0.5}
    ],
    output_filename="ch045-cafe-scene.png"
)
```

| 파라미터 | 설명 |
|----------|------|
| `scene_prompt` | 장면/배경 태그 (캐릭터 외모 태그는 넣지 않는다) |
| `characters` | 등장 캐릭터 배열. `name`으로 자동 매칭. `x`/`y` 생략 시 자동 배치 |
| `output_filename` | 파일명. 생략 시 자동 생성 |
| `output_dir` | 저장 디렉토리. 기본: `assets/illustrations/` |

### `generate_cover(novel_id, prompt, characters?)`

소설 표지 생성. `cover.png`로 저장된다.

```python
generate_cover(
    novel_id="my-novel",
    prompt="dramatic lighting, mountain landscape, cinematic",
    characters=[
        {"tags": "1boy, black hair, long hair, sharp eyes, black robes", "x": 0.5, "y": 0.4}
    ]
)
```

## `character-prompts.md` 형식

소설 루트에 이 파일을 생성하여 캐릭터별 이미지 프롬프트를 관리한다.

```markdown
## 공통 스타일

\```style
prefix: masterpiece, best quality, amazing quality, anime illustration
negative: lowres, bad anatomy
\```

## 1. 캐릭터명 — 나이

### 컨셉
짧은 외형 설명

### 프롬프트
\```
1boy, black hair, long hair, sharp eyes, serious expression, black robes, sword
Negative: extra arms, extra legs
\```

### 변형: 전투복
\```
1boy, black hair, long hair, sharp eyes, battle armor, torn cape, blood splatter
Negative: extra arms, extra legs
\```
```

### 스타일 블록

`style` 코드 블록으로 소설 전체에 적용할 프롬프트 프리픽스와 네거티브를 정의한다:

```
\```style
prefix: masterpiece, best quality, amazing quality
negative: nsfw, gore
\```
```

### 변형(Variant) 지원

동일 캐릭터의 다양한 외형을 정의할 수 있다:

- `### 변형: {이름}` 형식 (한국어)
- `### (A) {이름}` 형식 (알파벳 키)

## 기본 설정

| 항목 | 값 |
|------|-----|
| 모델 | `nai-diffusion-4-5-full` |
| 해상도 | 832 x 1216 (세로형) |
| 스텝 | 28 (Opus 무료 범위) |
| 스케일 | 6.0 |
| 샘플러 | `k_dpmpp_2m` |
| 노이즈 스케줄 | `exponential` |

## 관련 프로젝트

- [claude-novel-templates](https://github.com/NA-DEGEN-GIRL/claude-novel-templates) — AI 웹소설 집필 템플릿
- [mcp-novel-calc](https://github.com/NA-DEGEN-GIRL/mcp-novel-calc) — 날짜/단위/화폐 계산 MCP 서버
- [mcp-novel-hanja](https://github.com/NA-DEGEN-GIRL/mcp-novel-hanja) — 한자 검색/검증 MCP 서버

## 라이선스

MIT License
