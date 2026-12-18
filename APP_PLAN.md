# StrataStudio 앱 설계 (APP_PLAN.md) - 2026-12-19 개정 10 (프로젝트 > 시나리오 > 회차 > 장르 연쇄 화면, LLM 에셋 추출, 실사 앵커 -> 장르 앵커) / 2026-12-18 개정 9 (웹 화면 먼저, 로드맵 W0) / 개정 8 (레시피 + 에셋 레지스트리 + VML + 실험 모드 + 시트 합성 + UI 전용 운영 목표 + 능력 시험 + 속성 화질 + 전체 설계 ARCHITECTURE.md)

## 0. 세션 규칙 (최우선)
- 새 세션은 이 문서의 0장과 8장(현재 단계)을 읽고 시작한다. 일관성 구조는 VML_SPEC.md, 기술 세부는 SESSION_NEXT.md를 참고한다. 전체 설계(목적, 연쇄 흐름, 엔진, 에이전트, 로드맵)는 ARCHITECTURE.md를 따른다(개정 8).
- 한 세션에는 8장에 적힌 단계 하나만 진행한다. 끝나면 8장을 고쳐서 커밋한다.
- 2장(하지 않는 것)에 있는 일이나 새 방향은 이 문서를 먼저 고친 뒤에만 시작한다.
- 안내는 한 번에 한 단계씩 한다. 실측과 추정을 구분한다. 명령은 PowerShell로 한다.
- 앞 단계의 출력을 확인한 뒤에만 다음 단계로 간다.
- 파일은 UTF-8(BOM 없음)로 쓴다. PowerShell에서 확인할 때는 -Encoding UTF8로 읽는다(프로필에 기본값 등록함).
- 문서 수정 스크립트는 부분 치환 대신 파일 전체를 새로 쓰고, 커밋 전에 변경 여부를 검사한다(2026-12-17 개정 3 커밋 누락 사고).
- 붙여 넣기용 PowerShell 스크립트에서는 if와 else를 같은 줄에 쓴다(줄을 나누면 콘솔이 else를 새 명령으로 읽는다).
- 세션을 끝낼 때 커밋하지 않은 파일, 보류 사항, 다음 할 일은 사용자에게 말로만 전하지 않고 8장에 기록하고 push한다.

## 1. 목적
- 개정 8: 최종 목적과 구조는 ARCHITECTURE.md 1~3장이 우선한다(연쇄 웹앱, headless 엔진, 외부 LLM과 연결 에이전트, 샷 키프레임 세트 생산 라인). 아래 항목 중 ComfyUI를 서버(엔진)로 띄우는 내용은 headless 작업 프로세스로 바뀐다.
- 캐릭터 시트(인물, 복장, 장소, 소품, 화풍) 등록, 키프레임 생성, 동영상 초안, 최종 업스케일을 하나의 화면과 하나의 API로 처리한다.
- ComfyUI는 보이지 않는 엔진으로만 쓴다. 사용자(인간이나 에이전트)는 VML(짧은 지시와 에셋 ID)만 보낸다.
- 외부 LLM에 이미지를 요청하는 것과 같은 방식으로, 요청을 보내면 결과물이 돌아온다. 결과물과 에셋은 CRUD가 가능하다.
- 작업 방식: 작은 크기로 빨리 여러 번 만든다 -> 내용(연결, 얼굴, 복장, 장소, 동작)이 맞는 것을 고른다 -> 고른 것만 그대로 최종 업스케일한다.
- 일관성은 참조 이미지 n개를 받는 모델과 에셋 ID 구조로 보장한다(VML_SPEC.md).
- 생성 방법과 모델은 하드코딩하지 않는다. 결과가 나쁘면 레시피나 모델을 바꿔 다시 생성할 수 있어야 하고, 작업이 멈추면 안 된다.
- 자동 컴파일(참조 선택, 역할 문장)은 초안이다. 개발 기간(실험 모드)에는 사람이 참조 에셋을 고르고(모델 한도까지, Qwen 2.1은 10장) 프롬프트를 고쳐 최적 결과를 찾는다. 결과와 방법은 item에 쌓고, 검증된 방법은 prompt_style 새 버전이나 레시피 기본값으로 박제한다(8-6).
- 운영 목표(개정 6): 개발이 끝나면 사람(웹 화면)과 LLM(HTTP API)이 ComfyUI, PowerShell, 다른 도구 없이 참조 이미지 선택과 프롬프트만으로 최선의 결과를 만들고 검증한다. ComfyUI 실행과 상태, 메모리 확인, 대기열은 앱이 백그라운드에서 맡는다. 개발 중에는 ComfyUI 화면과 PowerShell을 확인용으로 쓴다(8-6).

## 2. 하지 않는 것 (이 문서를 고치기 전까지)
- StrataDisk 엔진(__init__.py, generic.py)과 검증된 워크플로 내부 수정 (개정 8: headless LTX 엔진이 고치지 않고 import하는 것은 허용)
- 2단계 refine, Sparse attention 같은 생성 기술 연구
- 새 Python 패키지 설치. aiohttp(ComfyUI에 포함), sqlite3(표준), Pillow(ComfyUI에 포함, 시트 합성과 이미지 검사용, 개정 5)만 쓴다.
- 앱 코드 안에 모델 파일 이름, 노드 id, 워크플로 내용을 적는 것 (모두 레시피에 둔다)
- 에셋 ID 없이 긴 프롬프트로 인물, 복장, 장소를 묘사해서 일관성을 맞추는 것 (실험 모드의 수동 프롬프트는 허용한다. 일관성은 참조 이미지가 맡고, 프롬프트는 역할과 장면을 지시한다. 참조는 에셋 ID로만 넣는다)

## 3. 구조
- 인간(웹 화면)과 에이전트(HTTP)가 같은 API를 쓴다 -> StrataStudio 앱(포트 8199) -> VML 컴파일러 -> 레시피 실행기 -> ComfyUI API(127.0.0.1:8188, 화면 숨김) -> StrataDisk
- 코드 위치: 저장소의 studio/ 폴더 (ComfyUI는 루트의 __init__.py만 불러오므로 영향 없음). 개정 8: E:\video\projects\strataStudio(GitHub hoonoh57/comfyui의 strataStudio 브랜치)로 옮겼다(로드맵 P0 완료, 2026-12-18). 구조는 ARCHITECTURE.md 7장(headless 엔진)과 11장(명령 계층)으로 바뀐다.
- 데이터 위치: E:\video\studio_data\ (studio.db, assets\, 결과 파일, 업로드 파일)

## 4. 레시피 등록 구조 (생성 방법과 모델 선택)
- 위치: studio/recipes/<kind>/<레시피 이름>/ 에 workflow_api.json + recipe.json
- kind: sheet | keyframe | clip | final
- recipe.json 항목: name, kind, status(verified | experimental), launcher(run_stratadisk.bat | run_stratadisk_hires.bat), max_refs, fields
  - 추가 항목(M3): prompt_style(tags | roles_v1 ..., 자동 프롬프트 방식), max_refs_limit(모델이 받는 최대 참조 수, 실험 모드 상한), outputs(결과를 내는 노드 [{node_id, kind}]), ref_slots(image_ref 칸보다 많은 참조를 연결하는 규칙: 대상 노드와 입력 이름 형식), sheet(시트 합성 규칙 {height, gap, gap_color, resample}, 값은 8-6 실측)
  - presets(개정 7): 화질 단계별 칸 값 {"draft": {...}, "final": {...}}. take.quality(draft | final)로 고르고, take에 직접 쓴 값이 presets보다 우선한다. 값은 8-7 보정에서 정한다. 앱 코드에는 값을 쓰지 않는다.
  - max_refs는 자동 컴파일의 기본 참조 수다. 넘으면 시트로 합성한다. 수동 refs는 max_refs_limit까지 그대로 넣는다.
- fields: 바꿔 넣을 칸 목록. 각 칸은 {key, node_id, input, type, default}
  - type: prompt | negative | seed | width | height | steps | image_ref | video_ref | model | choice | number | text
  - model 칸의 선택지는 실행 시 ComfyUI /object_info에서 가져온다. 새 모델은 파일만 넣으면 선택지에 나타난다.
  - image_ref 칸에는 VML 컴파일 결과의 참조 이미지가 순서대로 들어간다.
- 업로드: 모든 kind에서 "직접 올리기"를 레시피처럼 고를 수 있다(실제 사진을 시트로, 외부 영상을 clip으로).
- 등록 절차: ComfyUI에서 "API 형식으로 내보내기" -> studio/register.py가 칸을 자동으로 찾아 recipe.json 초안 작성 -> 사람이 확인. 앱 코드는 고치지 않는다.

## 5. 데이터 모델
- asset: VML_SPEC.md 2장 (전역 레지스트리, ID @<종류>:<이름>[@v<n>], 버전 불변, 프로젝트가 버전 lock)
- project / scene / shot: VML 문서. 값은 project -> scene -> shot -> take 순서로 상속된다.
- item(생성 결과): id, shot, kind, recipe(또는 upload), compiled(참조 목록, 최종 프롬프트, params), seed, 파일 경로, status(queued | running | done | failed), error, selected, note, 생성 시각
  - compiled에는 refs_source(auto | manual), prompt_source(auto | manual | append), auto_prompt(같은 shot의 자동 프롬프트, 비교용)를 함께 남긴다. note와 selected가 사람의 판정이다. 이것이 노하우 기록이다.
- 다시 생성: 같은 shot의 VML을 다시 컴파일하고, take(레시피, 모델, 시드, refs, prompt)만 바꾼다. 원본 item은 남긴다.
- 실패: status failed와 error를 남기고, 다른 레시피로 바로 다시 생성할 수 있다.
- 승격: item(키프레임, 영상 프레임)을 에셋으로 승격해서 어느 작업에서든 참조한다.

## 6. API (인간 화면과 에이전트 공통)
- 에셋: POST /api/assets (이미지 + kind + name + canon) / GET /api/assets?kind= / GET /api/assets/{id} / POST /api/assets/{id}/versions / DELETE (사용 중이면 거부)
- VML: PUT /api/projects/{id}/vml / POST /api/compile {project, shot, take?} -> 컴파일 결과(생성 없음)
- 생성: POST /api/shots/{id}/takes {recipe?, model?, seed?, refs?, prompt?, prompt_append?} -> item / GET /api/items?shot= / GET /api/items/{id}/file
- 결과: PATCH /api/items/{id} {selected?, note?} / DELETE /api/items/{id} / POST /api/items/{id}/promote {kind, name}
- 레시피: GET /api/recipes?kind= (칸 정보, max_refs, max_refs_limit, prompt_style, 모델 선택지 포함)

## 7. 단계와 완료 기준 (개정 4)
- 개정 8: 앞으로의 단계는 ARCHITECTURE.md 14장 로드맵(P0, W0, E1, E2, K1, C1/A1, M3 마무리, W1~W7, 개정 9에서 W0 추가)을 따른다. 아래 표는 M0~M3 기록용이다. M3.5는 M3 마무리와 W1/W2, M4는 E2, M5는 W3, M6은 W1~W5, M7은 C1/A1과 W7로 옮겼다.
| 단계 | 내용 | 완료 기준 |
|---|---|---|
| M0 | 설계 고정 (APP_PLAN 개정 3, VML_SPEC 초안 1) | 두 문서 커밋 |
| M1 | 에셋 레지스트리 + VML 컴파일러 (생성 없음) | 예제 VML이 참조 목록과 이름표 프롬프트로 컴파일됨, 없는 ID는 오류 |
| M2 | 모델 선정 시험: 같은 에셋으로 Qwen 2.1, FLUX 3 Klein 비교. MSR은 StrataDisk LoRA 문제 검토 | 키프레임 기본 레시피 결정, 결과 기록 |
| M3 | 키프레임 생성 연결 (컴파일 -> ComfyUI 실행 -> item 저장 -> 에셋 승격) + 실험 모드(참조 직접 선택 최대 max_refs_limit, 프롬프트 수정) | shot 1개의 키프레임이 VML로 생성됨. 수동 refs와 수동 프롬프트로도 생성되고 compiled에 출처가 기록됨 |
| M3.5 | 능력 시험(8-7): 속성 화질 보정, 시험 목록, 일괄 실행, 접촉 시트, 검증 UI(시험 보기와 판정, 능력표) | 속성 화질로 38개 1차 생성과 판정이 끝나고 능력표(가능, 조정 필요, 불가능)가 8-7에 기록된다 |
| M4 | 영상 생성 연결 (키프레임을 가이드로) | shot 1개의 초안 영상 |
| M5 | 최종 업스케일 (16:9, 9:16, 1K~4K 기본, 사용자 크기 가능) | 고른 clip이 한 번에 최종 파일이 됨 |
| M6 | 웹 화면(에셋 등록, 참조 선택과 순서, 프롬프트 편집과 자동 초안, 생성, 비교, 판정, 재현, 승격) + 백그라운드화(ComfyUI 시작과 상태, 메모리 확인, 대기열과 진행 표시, 실패 이유 표시) | 사람이 브라우저만으로 에셋 등록부터 생성, 판정, 재현, 승격까지 한다. PowerShell과 ComfyUI 화면을 열지 않는다 |
| M7 | LLM(에이전트)용 HTTP API와 문서 | LLM이 문서와 API만으로 이미지 선택, 프롬프트, 생성, 결과 그림과 입력 기록 확인, 판정까지 수행한다 |

## 8. 현재 단계
- M3 진행 중 (2026-12-18). 개정 4로 실험 모드 방향을 정했다(8-6): 자동 컴파일은 초안이고, 사람이 참조 에셋(최대 10장)과 프롬프트를 고쳐 최적을 찾고, 검증된 방법을 박제한다. 개정 5로 Pillow 사용(시트 합성)과 recipe sheet 항목을 추가했다. 개정 6으로 운영 목표(개발 뒤 UI와 API만으로 운영, ComfyUI와 PowerShell은 개발 중 확인용, 백그라운드화)를 1장, 7장(M6, M7), 8-6에 적었다.
- M3에서 끝난 것(코드 시험은 모두 임시 폴더):
  - keyframe_qwen21 레시피 등록(API 내보내기, refine_prompt false 고정, 칸 12개 검사 통과)과 컴파일러 roles_v1 역할 문장. 커밋 2ce0d5e.
  - 실험 모드 컴파일: take.refs(수동, 최대 max_refs_limit 10, 수동 sheet), take.prompt / prompt_file / prompt_append, compiled에 refs_source, prompt_source, auto_prompt. CLI compile에 --take-file, --prompt-file, --prompt-append, --out. recipe에 max_refs_limit 10, ref_slots. test_m1 29개, test_m3 29개 통과(실측). 커밋 7f781a1.
  - 실제 에셋 v2(canon을 8-5 설명으로), @prop:test_kit, 예제 M3_lab(studio/examples/). 수동 refs + prompt_file로 M2 배치(얼굴 + 시트 LEFT 복장 / RIGHT 장소)와 8-5 성공 프롬프트가 그대로 컴파일됨(실측). 커밋 020a35b.
  - 실행기(studio/executor.py): recipe sheet 규칙으로 시트 합성, API 워크플로 조립(fields, ref_slots), ComfyUI 클라이언트(urllib: 업로드, /prompt, /history, /view), item 테이블(studio.db). CLI run(--dry-run DIR), items, item-note. test_exec 16개 통과. 실제 dry run에서 M3_lab 수동 입력 그림 2장이 M2 qwen_ref1.png, qwen_ref2.png와 픽셀까지 같고, 프롬프트는 성공 프롬프트, seed 787881902339618, steps 25(실측). 커밋 563fd67.
  - ComfyUI 연결 확인(생성 없음, 2026-12-18 오전): workflow 노드 class 16개 모두 등록, 업로드 응답 'studio/<이름>' 확인, TextEncodeQwenImage21 images는 COMFY_AUTOGROW_V3, image_1~image_16(실측).
  - 첫 실제 생성(2026-12-18 10:21, 장중 시험, 사용자 결정): item 1, 수동(M2 배치 + 성공 프롬프트), seed 787881902339618, done, 실행기 116.79초(ComfyUI 114.04초), 896x1184(실측). 사용자 판정 5/5 통과: 한 사람, minho 얼굴, 회색 작업복, 실험실 배경, 콜라주/테두리/시트 속 사람 없음. 장비 3개(깨진 웨이퍼, 빨간 시계, FAILURE 모니터)는 시트에 넣지 않고 프롬프트 이름만으로 들어옴. item-note 기록, selected 1. 결과 PNG 안의 워크플로에서 seed, steps 25, 성공 프롬프트 전달을 확인했다(실측). refine(gemma4) 로더는 실행되지 않았다(ComfyUI 로그 실측). 컴파일 -> 실행기 -> ComfyUI -> /history -> item 저장 전체 경로가 처음으로 실제 동작했다.
  - 재현성 시험(item 2): ComfyUI output의 Qwen_image_2.1_00019.png(성공 프롬프트, PNG 안 seed 786837016766766, M2 성공 그림으로 추정)와 같은 seed로 생성. ComfyUI 78.34초. 00019와 평균 차이 3.479, 최대 247, exact False(실측). 입력 그림, 프롬프트, seed가 같으므로 남은 차이는 GPU 계산 비결정성으로 추정. 에셋 ID + VML만으로 M2 결과를 거의 그대로 재현했다. item 1이 M2와 달랐던 원인은 seed였다(8-3).
  - 자동 생성(item 3, 2026-12-18 13:25, 장중): take 없이 VML만으로 얼굴 + 3칸 시트(LEFT 복장, MIDDLE test_kit, RIGHT 장소), roles_v1 자동 프롬프트, seed는 item 1과 같음. ComfyUI 107.93초, 실행기 110.94초(실측). 통과: 한 사람, minho 얼굴, 회색 작업복, 실험실, 콜라주 없음, 같은 사진이 두 칸이어도 옷 중복 없음. item 1보다 약함: 표정이 차분한 정면(긴장한 이마 아님), 흰 안쪽 깃 대신 흰 티셔츠, FAILURE 글자 깨짐, 배경이 장소 그림(따뜻한 노란 조명)과 다른 푸른 유리 실험실(canon 문장 탓, 8-3). 구도는 item 1과 같았다(seed가 구도를 정함, 추정). 판정은 눈 판정, item-note 기록, selected 0.
  - ref_slots 확인(item 4, 2026-12-18 13:36, 장중): 수동 참조 3장(image 1 얼굴, image 2 복장 사진 full, image 3 장소 사진 full), 시트 없음, 프롬프트는 성공 프롬프트의 LEFT/RIGHT part를 image 2 / image 3으로 바꾼 것(E:\video\studio_data\m3\refs3.prompt.txt). dry run에서 실행기가 LoadImage 노드 'studio_ref3'를 추가해 459:474 images.image_3에 연결했고, ComfyUI가 글자 노드 id를 오류 없이 받았다(실측). 결과 배경이 장소 그림(노란 조명, 신호 표시등, 천장, 유리 장비장)과 맞아 image 3이 반영됐다(눈 판정). 한 사람, minho 얼굴, 긴장한 이마, 흰 안쪽 깃과 펜, 장비 3개, FAILURE 글자 또렷, 콜라주 없음. 품질은 item 1과 같거나 조금 나음(눈 판정), selected 1. ComfyUI 134.92초, 실행기 139.43초, 샘플링 4.10s/it(참조 2장 2.9s/it, 실측). ref_slots 동작 확정.
  - 박제 후보: 수동 방식 두 가지(얼굴 + 시트 2장 + 성공 프롬프트 = item 1, 얼굴 + 복장 + 장소 3장 = item 4). 3장 방식은 시트가 필요 없고 배경이 정확하지만 약 20초 더 걸린다.
  - 승격(item -> 에셋): studio/promote.py와 CLI item-promote <item id> @<kind>:<name> [--role full] [--canon] [--tag]. done item의 그림을 새 에셋 v1로 복사하고, source에 item, project, shot, recipe, seed, prompt_id, refs, refs_source, prompt_source를 남긴다. item은 바꾸지 않는다. 같은 이름은 거부한다(8-3). test_promote 26개 통과(실측). 커밋 0a68629. 실제 승격(2026-12-18): item 4 -> @char:minho_lab@v1(full, 태그 m3 promoted, canon은 인물, 복장, 장비, 표정만 적고 조명 색은 적지 않음), source item 4, seed 787881902339618, refs @char:minho@v2 / @outfit:grey_work@v2 / @place:lab_night@v2, 그림 896x1184로 item 4와 픽셀 같음, warnings 0(실측). 실제 DB는 에셋 8개, item 4개.
  - 승격 에셋 재사용(2026-12-18 14:00, item 5): image 1 @char:minho_lab@v1(full), image 2 @char:minho@v2(face), 수동 프롬프트(일어서서 웨이퍼를 들고, medium close-up, low angle), seed 787881902339618(item 4와 같음). exit 0, ComfyUI 95.41초, 실행기 97.8초, 2.83s/it, RAM free 2.2->2.1GB(실측). 승격 경로(item -> 에셋 -> 참조 -> 생성 -> item)는 동작한다. 그러나 결과는 item 4와 같은 구도와 동작(앉아서 머리 감쌈, 시계 11:13:25)이고 동작 변경을 따르지 않았다. 대비와 선명도가 과하고 색이 푸르게 바뀌었다(눈 판정). selected 0.
- M3 남은 순서(개정 7): (1) 속성 화질 보정 완료(참조 축소 c5dad15, item 6~10, draft 값 8-7) (2) 완료(presets, take.quality, batch, board, capability_v1, 전체 dry run, 아래 기록) (2.5) 개정 8 전체 설계(아래, 이후는 ARCHITECTURE.md 14장) (3) 검증 UI 최소판(시험 보기, 판정 저장, 능력표) (4) 1차 일괄 생성(속성 화질) (5) 판정과 능력표 기록, 조정 필요 재시험, 판정이 어려운 항목은 final 표본 확인 (6) VML_SPEC 5장, 6장 반영. 끝나면 M3과 M3.5 완료, 박제 결정, 그다음 M6 나머지와 M4. item 5의 동작 변경 시험(가, 나, 다)은 시험 I로 옮겼다. 생성 상자는 RAM 여유 1.0GB 미만이면 멈춘다(8-3).
- 스토리보드 시험(2026-12-18, 사용자 요청, 8장 순서 (2)보다 먼저 진행): 프롤로그 9장면 시나리오(10년 뒤 저격, 빗속 아스팔트, 우산 여인, 연구소에서 깨어남, 시계 11:13:25, 웨이퍼 파손, 이태호 상무 해임 통보와 퇴장)를 draft 화질(768x448, resolution 512, steps 12, 참조 축소 800)로 생성(item 태그 story1:S1~S9)하고 그림, 장면 설명, 대사를 한 장 storyboard.png로 묶었다. 파일: E:\video\studio_data\story1\ (story.json 장면 정의, story_run.py dry|run|sheet, storyboard.png). story_run.py는 저장소 밖이다(커밋 안 함) -> 8장 (2) 일괄 실행과 접촉 시트 코드에 흡수한다. 사용자 평가 "엄청납니다". 판정은 8-7 능력 기록 1차.
- 8장 (2) 완료(2026-12-18, 코드 시험은 모두 임시 폴더):
  - presets와 quality: keyframe_qwen21 recipe에 presets draft(custom_size true, 512x672, resolution 512, steps 12, ref_max_side 800)와 final(custom_size false, resolution 1024, steps 25). take.quality가 preset을 params 바탕으로 깔고 take에 쓴 값이 이긴다. quality가 없으면 preset을 쓰지 않는다(이전과 같음). 없는 이름이나 presets 없는 레시피는 오류. compiled에 quality, preset, fields(워크플로에 실제로 들어간 칸 값)를 남기고 생성 때 item.compiled에도 저장한다. test_quality 13개 통과(실측). 커밋 284040d.
  - 일괄 실행과 보드: studio/batch.py, CLI batch FILE [--status | --dry-run DIR] [--only A1,B2] [--group A] [--min-ram 1.0], board FILE [--out] [--by-group] [--cell WxH] [--cols]. 목록 형식은 batch.py 첫 주석(id, project, shot, recipe, common, vars 또는 chars, entries/tests/shots, 항목별 refs, seed 또는 seeds, prompt 또는 prompt_file, prompt_append, take, group, title, heading, desc, goal, script). item에 params.batch = '<목록 id>:<항목 id>'를 남긴다. 건너뛰기는 태그, project, shot, seed, quality가 모두 같은 done item이 있을 때다. story_run.py item의 params.story도 같은 태그로 인정한다. 생성은 ComfyUI ram_free가 --min-ram 미만이거나 연결 실패, 실패 장면이 나오면 멈추고 ok false, exit 1. board는 항목에 desc/goal/script가 있으면 스토리보드, 없으면 접촉 시트(분류별은 --by-group). test_batch 27개 통과(실측). 커밋 2efe174.
  - story_run.py 대체 확인(실측): batch story1\story.json --status 9/9 done(item 11~19), --dry-run의 workflow_api.json 9개가 story_run.py의 dry_S1~S9와 JSON이 같음, 다시 실행하면 9개 모두 skip(ComfyUI 호출 없음), board 결과 storyboard_batch.png 2396x2276(storyboard.png와 같은 크기). story_run.py는 더 쓰지 않는다. story.json에 quality를 넣지 않는다(넣으면 기존 item과 quality가 달라 다시 생성한다).
  - 주의: 건너뛰기 비교에 프롬프트와 refs는 들어 있지 않다. 프롬프트만 고치고 seed가 같으면 건너뛴다. 고친 장면은 새 항목 id(예 S6b)나 다른 seed(seeds 추가)로 만든다. 판정 비교에는 새 항목 id가 낫다(추정).
  - 시험 목록 studio/tests/capability_v1.json(커밋 a9a54d5): 38개, 분류 A2 B6 C5 D3 E4 F3 G3 H3 I3 J3 K2 L1(8-7과 같음). common = quality draft, refs 얼굴/복장/장소 3장, seed 787881902339618(item 4). A2 프롬프트는 vars 조각으로 다시 조립했고 refs3.prompt.txt와 글자까지 같다(실측). 각 시험은 A2에서 한 가지만 바꾼다. J3는 take refs null로 자동 컴파일. C2, L1은 final_check(final 표본도 본다). 목록을 만든 스크립트는 임시(저장소에 없음).
  - 전체 dry run(E:\video\studio_data\cap_v1\dry, 실측): 38개 OK, exit 0, 모두 512x672, resolution 512, steps 12. G1, J2에서 실행기가 studio_ref3, studio_ref4를 추가했다(참조 4장 dry 첫 확인, 생성은 미시험). J3는 refs_source/prompt_source auto, 경고 '4 refs exceed max_refs 2'(자동 시트, 정상). draft ref_max_side 800 때문에 A1 시트는 800x323, J3 3칸 시트는 800x253으로 줄어든다 -> 시트 방식은 draft에서 불리하므로 판정 때 감안한다. status 0/38.
- 사용자 요청 대기(2026-12-18 이 세션에서 받음, 0장 규칙으로 진행하지 않음): story1 S6~S9 프롬프트 수정, 판정 확정용 seed 1개 더, 잘 나온 이태호를 @char:taeho로 승격해 일관성 시험. 다음 세션 시작 때 8장 순서 (3) 앞에 넣을지 정하고 순서에 적는다. 방법: story.json에서 S6~S9를 고친 새 항목(S6b 등) 또는 seeds 추가 -> cli.py batch, 승격은 cli.py item-promote <item id> @char:taeho --role face(또는 full).
- 개정 8(2026-12-18 사용자 지시): 전체 설계를 ARCHITECTURE.md로 정했다. 목적은 프로젝트/시나리오/회차 CRUD -> 장르 -> 스토리보드 -> 일괄 생성 -> 편집 -> 완성의 연쇄 웹앱이다. ComfyUI 서버 없이 headless 엔진을 쓴다(사용자의 Ideogram headless 시험이 근거). 외부 LLM 사람 매개 의뢰와 연결 에이전트(MCP/API/CLI)를 지원한다. 생산 단위는 샷 키프레임 세트(start new, mid/end는 start를 원본으로 한 edit = 사용자 확정)다. 사용자 확정: 파생 에셋 parent, 에이전트 권한 기본값 초안 쓰기, LTX 20초 영상 3분 이내(사용자 실측, 해상도 미기록). 이후 순서는 ARCHITECTURE.md 14장 로드맵이다. 위 (3)~(6)은 로드맵 M3 마무리와 W1, W2로 옮겼다.
- 로드맵 P0 저장소 이전 완료(2026-12-18): StrataStudio를 ComfyUI custom_nodes에서 E:\video\projects\strataStudio(GitHub hoonoh57/comfyui 브랜치 strataStudio)로 옮겼다. 완료 기준(새 위치에서 시험 7개 통과) 충족.
  - 결과(2026-12-18, 실측): (가) d5c73d8을 git clone --no-hardlinks로 복사, origin을 remove/add로 https://github.com/hoonoh57/comfyui.git 으로 바꾸고 main을 strataStudio로 이름 변경(옛 추적 브랜치와 upstream 없음). (나) studio에 상대 import와 generic import가 없음을 다시 확인하고 __init__.py, generic.py 삭제, 커밋 e545615. (다) studio 안에 custom_nodes/ComfyUI-StrataDisk 경로 없음, 시험 7개 exit 0(test_m1 29, test_m3 29, test_exec 16, test_promote 26, test_refsize 9, test_quality 13, test_batch 27), story1 batch --status 9/9(S1~S9 = item 11~19), capability_v1 dry run(E:\video\studio_data\cap_v1\dry_p0) exit 0, bad 0, 경고 J3(자동 시트, 정상), workflow_api.json 38개, 시험 뒤 git status 빈 상태. (라) 사용자가 Public 공개를 받아들임, 모든 커밋 토큰 검사 0건, git push -u origin strataStudio, HEAD = origin/strataStudio = e545615, 원격 HEAD가 strataStudio와 같은 해시(기본 브랜치로 추정, GitHub 화면 미확인). (마) 옛 저장소에서 studio/, APP_PLAN.md, ARCHITECTURE.md, VML_SPEC.md 삭제, MOVED.md 추가, 커밋 240c4fc, comfyui-stratadisk main에 push, 남은 studio/__pycache__ 삭제. 옛 저장소 맨 위 __pycache__는 ComfyUI가 노드를 불러올 때 생기는 무시 대상. (바) 이 기록.
  - 조사(b8b21d9 기준, 실측): 맨 위 __init__.py(StrataDisk LTX Loader)와 generic.py는 studio를 import하지 않는다. studio 밖의 .py/.bat/.json에 'studio'가 없다. 레시피 workflow 노드 16종에 StrataDisk 노드가 없다. studio는 파일 위치 기준 경로만 쓰고, recipe launcher는 이름 정보뿐이다. 새 폴더는 비어 있었다. studio 0.2MB.
  - 방법: (가) 기존 저장소를 git clone해 기록을 유지하고, 바로 origin을 https://github.com/hoonoh57/comfyui.git 으로 바꾼다(그대로 두면 comfyui-stratadisk로 push될 위험). 로컬 브랜치 이름을 strataStudio로 바꾼다 (나) 새 저장소에서 __init__.py, generic.py를 지우고 커밋한다. studio/, APP_PLAN.md, ARCHITECTURE.md, VML_SPEC.md, SESSION_NEXT.md, HANDOFF.md, workflows/는 남긴다 (다) 새 위치에서 시험 7개, story1 batch --status 9/9, capability_v1 dry run 38개를 확인한다 (라) 사용자가 공개 범위(Public)를 확인한 뒤 git push -u origin strataStudio (마) 원래 저장소에서 studio/, APP_PLAN.md, ARCHITECTURE.md, VML_SPEC.md를 지우고 MOVED.md를 넣어 커밋, push한다. StrataDisk 노드는 그대로 두고 staged_ltx25가 import한다 (바) 8-1과 8-2의 저장소 경로와 첫 확인(HEAD와 origin/strataStudio 해시 비교)을 고친다.
  - GitHub(사용자 결정): 브랜치 방식. 저장소 hoonoh57/comfyui(Public, 빈 저장소) 하나에 프로젝트마다 브랜치를 두고, StrataStudio는 strataStudio 브랜치. 빈 저장소에 처음 push한 브랜치가 기본 브랜치가 된다(추정).
- W0 진행(2026-12-18, 실측): 1부 에셋 화면 f21a010(studio/web, aiohttp 127.0.0.1:8199, 사용자 화면 확인: 에셋 5개가 사진과 설명으로 보임). 2부 결과 화면 6cff9f9: [에셋][결과] 탭, item 격자(프로젝트/샷 거르기, 선택한 것만, seed, 시간, 참조, 프롬프트), 선택과 판정 메모 저장(PATCH /api/items/<id>). 실행: E:\video\comfyui\python_embeded\python.exe studio\web\server.py 뒤 http://127.0.0.1:8199. 시험: studio\web\test_web.py(임시 폴더). 3부 생성 화면 3992af6: [생성] 탭(프로젝트, 샷, 레시피, 화질, seed, 장수 1~8), 참조 칸 편집(위아래 순서, 한 칸에 둘 이상이면 시트), 프롬프트 편집(비우면 자동), 자동 초안 불러오기, 확인(컴파일), 생성(백그라운드 한 작업씩, ComfyUI 서버 방식, 꺼져 있으면 503), 결과 카드의 '이 조건으로 생성 탭에'. API: /api/projects, /api/recipes, /api/compile, /api/run, /api/job, /api/comfy. 시험: studio\web\test_web_gen.py(가짜 ComfyUI). 칸별 view 지정은 아직 없다(기본 선호 view). 알려진 문제: story1 item 11~19가 모두 shot S01-01로 저장되어 샷 거르기로 구분되지 않는다(스토리보드 단계에서 정리). 사용자 화면 시험(2026-12-18, 실측): M2_lab S01-01 draft 4장 생성 성공(item 20~23). 그러나 seed 칸을 비웠는데 4장 모두 seed 1234(프로젝트 take seed로 추정)이라 같은 그림이었고, 뒤 3장은 ComfyUI 캐시로 약 1초였다. 수정 ca49f11: seed 칸을 비우면 장마다 다른 무작위 seed, 넣으면 그 값부터 1씩 증가. seed 수정 확인(사용자 화면, 실측): 빈 seed로 4장(item 28~31) 모두 다른 seed와 다른 그림. item 28은 한 장 안에 사람 둘(콜라주)로 나옴, 품질 문제로 기록만. 4부 e309727: 결과 카드 '에셋으로 승격'(종류, 이름, view, canon -> POST /api/items/<id>/promote, studio/promote.py 그대로), [스토리보드] 탭(목록 파일: 데이터 폴더 *.json, */*.json, 저장소 studio/tests/*.json 중 batch 목록 형식만, 묶음 거르기, 완료 수, 장면 설명/목표/대사, 미생성 칸, '이 조건으로 생성 탭에'). API: /api/boards, /api/board?key=. 시험: studio\web\test_web_board.py. W0 완료(2026-12-18, 사용자 화면 실측): 생성(item 20~23, 28~33), 선택과 메모, 스토리보드 story1 완료 9/9, 승격 item 18 -> @char:taeho@v1(canon 'Korean man in his 50s, grey hair, dark suit', view full). 승격 첫 누름에 등록됐으나 메시지가 보이지 않아 다시 누르니 already exists가 나왔다(원인 미확인). 수정 e37cdf7: 누르는 동안 버튼 잠금과 '등록 중', 성공은 초록 '등록됨', 중복은 한국어 안내, 빈 이름은 화면에서 막음. W0 보강 7011253(사용자 지시 'A, B 둘 다, 선택 가능'): @char:taeho@v1 그림(item 18)에 이태호와 민호 두 사람이 있어 인물 참조로 부적합(추정: 얼굴 섞임, 두 사람 생성). A = 결과 카드 승격에 범위(그림 전체/잘라내기, 화면에서 끌어서 지정, 미리보기)와 등록 방식(새 에셋/기존 에셋의 새 버전) 선택, studio/promote.py promote_ex(crop 비율 [x0,y0,x1,y1], 최소 32px, source에 crop과 crop_px 기록, 새 버전에서 canon 비우면 이전 유지). B = 에셋 탭 char 카드 '단독 인물 그림 생성': 그 에셋을 image 1, 단독 정면 상반신 프롬프트, 4장, seed 무작위로 생성 탭에 채움. 시험 studio\web\test_web_crop.py. 결과(사용자 화면, 실측): #18에서 이태호만 잘라 @char:taeho@v2 등록. 사용자 결정(2026-12-18): 등록 방식 선택은 복잡하다, 같은 이름이 있으면 대체가 직관적. 수정 64195f5: 등록 방식 선택 삭제, 같은 이름이 있으면 확인 창 뒤 대체(내부는 새 버전: 에셋 탭과 버전 없는 참조는 최신 버전을 쓰므로 대체와 같고, 이전 그림은 '모든 버전'에 기록으로 남음 = 3장 버전 규칙 유지). 필요하면 B(단독 인물 생성)로 정면 그림을 만들어 같은 이름으로 대체. 사용자 확인: 대체 성공(에셋 탭 @char:taeho@v3). B 오류(사용자 화면): '단독 인물 그림 생성' 뒤 생성하면 0/4, 오류 'take has no recipe'로 보임. 원인(추정): 레시피 칸이 '(프로젝트 설정 레시피)'인데 M2_lab 프로젝트 take에 레시피가 없음. '이 조건으로 생성 탭에'는 item의 레시피를 채워서 문제가 없었다. 수정 3b5da13: 단독 생성이 레시피(keyframe_qwen21 우선)와 화질 draft를 채움, 레시피가 하나뿐이면 레시피 칸 기본값, 서버는 레시피가 없으면 생성 시작 전에 400. 다음: 로드맵 E1(headless Qwen + Ideogram 앵커). 사용자 요청 중 @char:taeho 승격은 끝남, S6~S9 수정과 seed 추가는 화면으로 처리.
- E1 진행(2026-12-19, 실측): ComfyUI가 생성 중 RAM을 다 써서 죽었다(오류 10054, 작업 관리자 32GB 가득, VAE encode 중). 재시작 뒤 단독 인물 4장 성공(item 35~38). E1-1 시험(PromptExecutor를 서버 없이 같은 프로세스에서, comfy_inproc.py, 이 커밋에서 삭제): 업데이트된 ComfyUI는 cache_args(lru, ram, ram_inactive)를 요구했다. 1장 81초(load 19.1 + run 62.2), 피크 RSS 22.49GB, 남은 RAM 최소 0.6GB(1.0GB 기준 미달). E1-2 staged_qwen21(studio/engine/staged_qwen21.py, E:\gemini\projects\freeram\test_wuxia_steps.py 방식): 앱이 만든 workflow_api.json에서 모델, 문장, 참조, seed, 스텝, 크기를 읽어 1단계 텍스트 인코더+VAE로 인코딩 후 인코더 해제, 2단계 UNET 1회로 모든 장 샘플링 후 해제, 3단계 VAE 디코드와 저장. 서버도 PromptExecutor도 쓰지 않는다. 결과(cap_v1 A1 draft 4장): 총 79.3초, 장당 19.8초(초기화 18.9, 1단계 22.6, 2단계 35.1 = 15.8/5.9/5.9/5.9, 3단계 2.8), 단계별 남은 RAM 최소 11.26/3.12/11.22GB, 피크 RSS 19.38GB, 끝나면 메모리 반환. 같은 문장과 참조(sha256)는 한 번만 인코딩. 앱 연결 1892074: server.py --engine headless(기본) | comfy. headless는 장마다 dry run으로 workflow_api.json을 만들고 item을 running으로 등록한 뒤 엔진 자식 프로세스 한 번으로 N장(작업 폴더 E:\video\studio_data\engine_jobs, out\engine.log, out\report.json). 레시피별 엔진은 ENGINES(keyframe_qwen21만, 없으면 400). ComfyUI가 켜져 있으면 409. 시험 studio\web\test_web_headless.py(가짜 엔진). 화면 실제 생성(사용자, 실측): ComfyUI 없이 단독 인물 4장(item 39~42, taeho@v4, draft 12스텝, seed 4개 다름, 1단계 18.3초, 샘플 18.0/4.9/5.5/5.4초, 남은 RAM 최소 2.25GB). 그러나 4장이 거의 같았다(1번 대비 평균 화소 차이 3.1~5.5/255, 참조 대비 5.19): 참조가 이미 깨끗한 정면 상반신이고 문장도 같아서 Qwen 2.1이 참조를 거의 그대로 다시 그림(엔진 정상). 사용자 결정(2026-12-19): seed만 달라서는 고를 의미가 없다, 장마다 다른 장면을 프롬프트에 넣어 고르게 한다, 에셋 사진은 가장 중요하니 24스텝. 수정 2f23225: 생성 탭 '장마다 다른 변형'(한 줄에 하나, i번째 장에 i번째 줄을 프롬프트 뒤에 붙임, 모자라면 반복, /api/run variants, server.vary), 단독 인물 생성은 공통 문장 + 변형 8개(정면, 미소, 좌우 3/4, 허리 위, 얼굴 클로즈업, 전신, 옆모습, 배경과 조명도 다름), keyframe_qwen21 preset asset(768x1008, resolution 768, 24스텝, ref_max_side 1024, 미실측, 단독 생성 기본). 남은 E1: asset 화질 시간과 메모리 실측, staged_ideogram, engine_jobs 정리 규칙.
- 개정 10(2026-12-19 사용자 결정, 문서만, 코드 변경 없음): (가) 연쇄 단계 전체를 화면에 그대로 반영한다. 코드와 파일에 박혀 있던 프로젝트(M2_lab, M3_lab, story1), 단독 인물 문장, 레시피 선택을 화면 데이터로 옮긴다. 순서: 프로젝트 CRUD -> 시나리오 CRUD -> 회차 CRUD(본문 붙여넣기 또는 txt) -> 장르 선택 -> LLM 에셋 추출(초안 -> 사람 승인 -> 등록) -> 실사 앵커 -> 장르 앵커 -> 캐릭터 시트 -> 스토리보드와 장면 생성 -> 결과, 판정, 승격. 화면 맨 위에 경로(프로젝트 > 시나리오 > 회차 > 장르)를 보인다(ARCHITECTURE.md 초안 3의 3장, 12장). (나) 장르는 프로젝트에서 여러 개를 정해 두고 회차마다 하나를 골라 쓴다. (다) 앵커 4원칙(ARCHITECTURE.md 5-1): 완전히 다른 인물 중 선택, 장르별 화풍, 앵커 먼저 -> 캐릭터 시트, 이후 연속 이미지. 실사 앵커가 먼저이고, 장르 앵커는 실사 앵커의 파생(parent)이며, 생성 때 현재 장르 앵커를 자동 선택한다(없으면 실사 앵커 + 표시). (라) 에셋 이름은 프로젝트 범위다(시험용 @char:taeho와 1화 이태호 상무가 섞이지 않게). 기존 전역 에셋 이전 방법은 W1에서 정한다(VML_SPEC 2장 수정 필요). (마) 시험 원고: 사용자가 준 제1화 '수율 0.4%의 유령'(01화_수율_0.4퍼센트의_유령.txt, 저장소 밖, 사용자 PC 위치 미기록). (바) 로드맵: E1(Qwen, 끝남) -> W1 -> W2 -> E1a -> E1a-2 -> E1b -> K1 -> E2(ARCHITECTURE.md 14장). E1의 남은 일(asset 화질 실측, staged_ideogram, engine_jobs 정리 규칙)은 E1a로 옮긴다.
- 다음 할 일(개정 10): 로드맵 W1 - 프로젝트, 시나리오, 회차 CRUD와 장르(프로젝트에 목록, 회차에서 선택), 맨 위 경로 표시, 프로젝트 범위 에셋. 기존 M2_lab, M3_lab, story1과 item은 샘플 프로젝트로 연결하고 지우지 않는다. 완료 기준: 브라우저에서 1화를 프로젝트 > 시나리오 > 회차로 등록하고 장르를 고름, 기존 시험 통과. (개정 9의 다음 할 일 W0은 2026-12-18 완료.)
- 지금까지 커밋: M1 코드 65beb1b, VML_SPEC 초안 2 53464f4, M2 준비 6045939, M2 결과 5fc250c, M3 1부 2ce0d5e, 개정 4 84b23e6, M3 2부(실험 모드 컴파일) 7f781a1, M3 예제 020a35b, 개정 5 c90ae91, M3 3부(실행기) 563fd67, 중간 기록 59ab8dc, 첫 생성 기록 742ef1f, 자동 비교 기록 8a53f82, ref_slots 확인 기록 2e0bf9f, M3 4부(승격) 0a68629, 세션 마감 기록 e5c4151, 개정 6 운영 목표 2b7d987, item 5 기록 b93799e, 개정 7 83739b8, 참조 축소 c5dad15, 보정 기록 16bbcdd, 스토리보드 시험 기록 659ee11, M3 5부(presets) 284040d, M3 6부(batch, board) 2efe174, 시험 목록 a9a54d5, 8장 (2) 완료 기록 b8b21d9, 개정 8 전체 설계 ARCHITECTURE.md d5c73d8, P0 이전(노드 파일 삭제) e545615, 옛 저장소 정리 240c4fc(comfyui-stratadisk), P0 기록 6197a72, 개정 9 웹 화면 먼저 23a27cb, W0 1부 에셋 화면 f21a010, W0 2부 결과 화면 6cff9f9, W0 3부 생성 화면 3992af6, 빈 seed 무작위 수정 ca49f11, W0 4부 승격과 스토리보드 e309727, W0 완료 기록과 승격 메시지 수정 e37cdf7, W0 보강 자르기 승격과 단독 인물 생성 7011253, 승격 같은 이름 대체 64195f5, 단독 생성 레시피 오류 수정 3b5da13, E1 headless 생성 연결 1892074, 장마다 변형과 asset 화질 2f23225, 개정 10 연쇄 화면과 앵커 규칙(이 커밋, push함).
- CLI: E:\video\comfyui\python_embeded\python.exe studio\cli.py -h (데이터 폴더 기본값 E:\video\studio_data, --data나 STUDIO_DATA로 변경). 시험: python studio\test_m1.py, test_m3.py, test_exec.py, test_promote.py, test_refsize.py, test_quality.py, test_batch.py (임시 폴더만 씀). 일괄: studio\cli.py batch studio\tests\capability_v1.json --status | --dry-run DIR | (생성), board ... --by-group
- 수동 컴파일 예: studio\cli.py compile M3_lab S01-01 --take-file studio\examples\M3_lab_take_m2.json --prompt-file studio\examples\M3_lab_S01-01.prompt.txt --out E:\video\studio_data\m3\compiled_manual.json
- 생성 예: studio\cli.py run M3_lab S01-01 --take-file studio\examples\M3_lab_take_m2.json --prompt-file studio\examples\M3_lab_S01-01.prompt.txt (결과 E:\video\studio_data\items\M3_lab\S01-01\<item id>.png, 목록 studio\cli.py items --shot S01-01, 판정 studio\cli.py item-note <id> --note "..." --selected 1). M2 성공 seed로 만들려면 --take-file E:\video\studio_data\m3\take_m2_seed19.json(저장소 밖, seed 786837016766766). 자동 방식은 studio\cli.py run M3_lab S01-01. 참조 3장 방식은 --take-file E:\video\studio_data\m3\take_refs3.json --prompt-file E:\video\studio_data\m3\refs3.prompt.txt(저장소 밖).
- 승격 예: studio\cli.py item-promote 4 @char:minho_lab --role full --tag m3 --canon "..." (새 이름만 받는다. 잘못 만들었으면 asset-delete로 지운다. 프로젝트가 lock한 에셋은 지워지지 않는다)

### 8-1. 세션 시작 절차
1. 저장소 폴더(E:\video\projects\strataStudio, 브랜치 strataStudio)에서 `git fetch origin`, `git status --short`, `git rev-parse --short HEAD`, `git rev-parse --short origin/strataStudio`를 실행한다(해시 비교, 8-3).
2. 결과가 8-2 기록과 같은지 확인한다. 다르면 다음 단계를 시작하기 전에 차이의 원인부터 확인한다.
3. 문서는 GitHub raw 주소가 아니라 로컬 파일(또는 커밋 해시가 들어간 주소)로 읽는다. raw main 주소는 옛 내용을 줄 수 있다(2026-12-17 M1 세션에서 옛 APP_PLAN을 읽고 덮어쓸 뻔한 사고, 추정 원인: 캐시).

### 8-2. 커밋하지 않은 로컬 상태
- 기록 시각: 2026-12-19 개정 10(문서만), 기준: 2f23225 다음의 커밋(새 저장소 E:\video\projects\strataStudio, 브랜치 strataStudio). 이 커밋 뒤에 push했다. 첫 확인은 HEAD와 origin/strataStudio 해시 비교로 한다(8-3).
- git status --short 결과: 비어 있음(새 저장소, 2026-12-18 P0 실측).
- 옛 저장소(E:\video\comfyui\ComfyUI\custom_nodes\ComfyUI-StrataDisk, origin hoonoh57/comfyui-stratadisk main 240c4fc): StrataDisk 노드(__init__.py, generic.py), workflows/, SESSION_NEXT.md, HANDOFF.md, MOVED.md가 남았다. git status는 .bak 두 줄(SESSION_NEXT.md.bak_20261217_191235, SESSION_NEXT.md.bak_20261217_193922)이고, 문서 수정 스크립트가 만든 백업이라 커밋 대상이 아니며 지워도 된다.
- 저장소 밖 결과(2026-12-18 8장 (2)): E:\video\studio_data\story1\dry_batch\(새 dry run), storyboard_batch.png(board 결과), E:\video\studio_data\cap_v1\dry\(capability_v1 dry run 38개). story1의 story_run.py, dry_S1~S9, take_S*.json, prompt_S*.txt는 옛 방식 파일이라 지워도 된다(storyboard.png는 비교용으로 둔다).
- upscale_size.py 없음, __init__.py에 upscale_size 등록 없음. 처리 결정은 M5에서 한다.
- keyframe_qwen21/workflow_api.json은 저장소의 workflows/anchor_faceswap_qwen21.json이 아니라, M2에서 고친 화면 버전(이미지 로드 3개 중 2개 연결, 성공 프롬프트 포함)을 API 형식으로 내보낸 것이다(2026-12-18, 원본 C:\Users\haoru\Downloads\keyframe_qwen21_api.json, 8831 bytes). 화면 버전 자체는 저장하지 않았다.
- 저장소 밖 데이터:
  - E:\video\studio_data 에셋: v1 3개(@char:minho@v1, @outfit:grey_work@v1, @place:lab_night@v1, 태그 m2, canon 짧음), v2 3개(같은 그림, canon을 8-5 설명으로 자세히, 2026-12-18), @prop:test_kit@v1(복장 v2와 같은 사진, canon은 장비만, 태그 m3). 승격 에셋 @char:minho_lab@v1(item 4 그림 full, 태그 m3 promoted, 2026-12-18). 어느 프로젝트에도 lock하지 않았다.
  - E:\video\studio_data 프로젝트: M2_lab(v1 3개 lock), M3_lab(v2 3개 + @prop:test_kit@v1 lock). studio.db item 4건: item 1(수동 첫 생성, selected, 판정 노트), item 2(재현성 시험, seed 786837016766766, 노트), item 3(자동 3칸 시트, 노트, selected 0), item 4(수동 참조 3장, ref_slots 확인, 노트, selected 1). 결과 그림 E:\video\studio_data\items\M3_lab\S01-01\1.png ~ 4.png. 컴파일 결과 E:\video\studio_data\m3\compiled_auto.json, compiled_manual.json. dry run 결과 E:\video\studio_data\m3\dry_manual\, dry_refs3\(입력 그림, workflow_api.json, compiled.json). take 파일 E:\video\studio_data\m3\take_m2_seed19.json, take_refs3.json, 프롬프트 refs3.prompt.txt.
  - E:\video\comfyui\ComfyUI\input\studio\: studio_ping.png(업로드 시험용 8x8 그림, 지워도 된다)와 실행기가 생성 때 올린 참조 그림(sha 이름).
  - E:\video\comfyui\ComfyUI\output\Qwen_image_2.1_00019.png: M2 성공 그림으로 추정(성공 프롬프트, seed 786837016766766, PNG 안 워크플로 실측). 재현 비교 기준이므로 지우지 않는다. 같은 폴더의 00011, 00013, 00014, 00018은 다른 프롬프트로 만든 M2 시험 그림이다.
  - E:\video\comfyui\ComfyUI\input\m2\: qwen_ref1.png(얼굴), qwen_ref2.png(시트 2534x1024, 왼쪽 복장, 오른쪽 장소, 합성 규칙은 8-6 실측), flux_ref1~3.png, 프롬프트와 compiled json. 만든 스크립트 m2_prep.py는 저장소에 없다(임시).
  - E:\video\ai_models: FLUX 3 Klein 파일 4개(flux3-image-klein-int8-convrot, qwen3vl_4b_int8_convrot, qwen3.5_9b_flux3_prompt_upsampler_w4a8, flux2-vae). Hugging Face 라이선스 동의 후 토큰으로 받음.
  - E:\video\comfyui\ComfyUI\user\default\workflows\flux3_klein_int8_mi2i.json (공식 다중 참조 워크플로, LoadImage 4칸).
- Write-Utf8 함수는 PowerShell 창마다 다시 정의해야 한다(창을 바꾸면 "인식되지 않습니다" 오류). 2026-12-18 창에서는 "written:"을 출력하는 정의가 쓰였다(프로필 정의로 추정). 새 창에서 $repo 없이 상자를 실행해 전부 실패한 일이 있었다(2026-12-18, 변경 없음). 상자 맨 위에서 $repo를 정의한다.

### 8-3. 보류 사항
- upscale_size.py 채택 여부 -> M5에서 결정
- FLUX 3 Klein 레시피 등록(대체 레시피) -> M3 중 시간이 나면, 아니면 다음 세션
- VML_SPEC 6장에 M2 결과 반영(Qwen 2.1, FLUX 3 Klein만 로컬 검증, 나머지 후보는 미검증)과 5장에 실험 모드 반영 -> M3 끝
- 같은 그림을 쓰는 에셋(복장과 장비)을 자동으로 한 칸에 합치는 기능은 적용하지 않았다. 자동 컴파일은 같은 사진을 시트 두 칸(LEFT, MIDDLE)에 넣지만, 생성 결과에서 옷이 두 번 나오거나 콜라주가 되지 않았다(item 3, 실측). 합치기 기능은 당장 필요 없다.
- canon 문장이 그림과 어긋나면 자동 프롬프트는 그림보다 문장을 따른다. @place:lab_night@v2 canon은 'cool blue light'인데 실제 그림은 따뜻한 노란 조명, 신호등 표시등, 천장 에어컨, 유리 칸막이와 로봇 팔이 있는 방이다(사용자가 그림 확인). item 3(자동) 배경은 푸른 유리 실험실, item 1(수동, 시트)과 item 4(수동, 장소 그림 따로)는 색을 글로 적지 않고 '같은 방, 같은 구조, 같은 색'만 지시해서 노란 조명과 천장 구조가 그림과 맞았다(눈 판정). 노하우: 장소는 색을 글로 적기보다 '그림과 같은 방, 같은 색'으로 지시한다. -> canon을 그림에 맞게 고친 v3를 만들지, roles_v1(또는 roles_v2)이 장소 색을 canon에서 옮기지 않게 할지 정한다.
- start가 있고 max_refs=2이면 자동 컴파일에서 얼굴이 시트로 밀려난다 -> M4에서 처리(실험 모드에서는 수동 refs로 피할 수 있음)
- anchor_faceswap_qwen21의 refine_prompt=true는 쓰지 않는다. 원래 확장 모델(Qwen 3.5)이 없어서 gemma4-12b(LTX용 텍스트 인코더, 14.6GB)가 잡혀 있었고, 4096토큰 생성에 40분 넘게 걸렸다(499/4096에서 중단, 실측). 레시피에서 false로 고정했다(2ce0d5e).
- Qwen 참조 3장은 느리다: M2 134.65초(샘플링 102초), item 4 134.92초(샘플링 1분 42초, 4.10s/it, 실측). 참조 2장(2.9s/it)보다 샘플링이 약 1.4배 느리다. 큰 그림(2752x1536)을 줄이면 나아지는지 미확인. 실험 모드에서 4장 이상 쓸 때 시간을 실측해서 기록한다.
- ref_slots: 확인됨(item 4, 실측). 입력 이름 규칙 images.image_{n}, 실행기가 추가한 LoadImage 노드(글자 id 'studio_ref3')를 ComfyUI가 받았고, 3번째 참조가 결과에 반영됐다. 4장 이상은 아직 시험하지 않았다. 엔진 한도는 16칸이지만 max_refs_limit은 10으로 둔다(사용자 결정 10장, 늘릴지는 실험 뒤).
- TextEncodeQwenImage21의 resolution(기본 1024): 참조 그림은 각각 약 resolution x resolution 픽셀로 줄어든다(tooltip, 실측). 시트(2534x1024)도 줄어든 크기로 들어간다. M2와 같은 조건이다.
- RAM: 2026-12-18 장중, ComfyUI가 모델을 올린 뒤 대기할 때 system_stats ram_free 1.3~2.9GB(오전 1.3~1.5, 오후 2.1~2.9, 실측). ram_free와 Windows 사용 가능 값은 같았다(13:25 둘 다 2.9GB, 실측). ComfyUI 프로세스 전용 메모리 12.1GB, 작업 집합 8.1GB(실측). ComfyUI를 끄면 사용 가능 11.8GB(작업 관리자 실측). 742ef1f에 적은 '대부분 캐시일 수 있다'는 틀렸다(캐시됨 10.5GB 화면은 ComfyUI를 끈 뒤로 추정). 6GB 기준은 ComfyUI가 떠 있으면 통과할 수 없어 ram_free 1.0GB로 낮췄다(추정값). 생성 뒤 ram_free 2.1~2.7GB(실측). 장중 1장 생성 4번 모두 에러 없음. 생성 중 장중 앱 체감 영향은 기록하지 못했다.
- seed: workflow_api.json(레시피 기본값)의 787881902339618은 M2 성공 그림의 seed가 아니었다. 성공 그림으로 보이는 00019의 PNG 안 seed는 786837016766766이다(실측). 원인은 ComfyUI 화면 seed 칸의 "생성 후 무작위" 설정으로 내보내기 때 다음 seed가 들어간 것으로 추정. 레시피 기본 seed는 바꾸지 않았다(take에서 지정). 바꿀지는 박제 때 정한다.
- 샘플링 속도: 참조 2장 item 1~3 모두 25스텝 약 1분 12~13초(2.88~2.92s/it, 실측)였다. 8-5의 M2 시트 방식 샘플링 24초(KVCacheModel)보다 약 3배 느리다. 생성 중 작업 관리자: 전용 GPU 메모리 6.1~6.2/8.0GB, 공유 GPU 메모리 6.7~7.0GB, RAM 사용 94%(item 3, 4, 실측). 모델이 VRAM에 다 들어가지 못하고 시스템 RAM으로 넘친 것이 원인 후보(추정). 확인: 장 마감 뒤 RAM 여유가 클 때 같은 생성으로 s/it 비교. 전체 시간은 모델이 남아 있으면 78.34초(item 2), 다시 불러오면 107.93~114.04초(item 1, 3, 실측).
- M2 마지막 네 번 실행의 시간은 확인하지 못했다(콘솔의 같은 55.74초 줄을 다시 붙임). 참조 2장이라 약 55초로 추정.
- MSR(StrataDisk LoRA 문제) 검토는 하지 않았다.
- 샘플링 속도 원인 후보(2026-12-18 보정 로그, 실측): "Requested to load KVCacheModel"(3242MB)이 나온 생성은 샘플링이 빠르고(cal1, 2, 4: 2.46~2.63 it/s, 약 0.4 s/it), 나오지 않은 생성은 느렸다(cal3 resolution 0: 1.21 s/it, cal5 resolution 1024: 3.32 s/it, item 1~5 resolution 1024: 2.83~4.10 s/it). 참조 토큰이 크면 KV 캐시를 쓰지 않는 것으로 보인다(추정, 조건 미확인). 8-5 M2 시트 방식 24초도 KVCacheModel이었다. final도 resolution을 낮추면(예 768) 빨라질 수 있다 -> final 값을 정할 때 시험한다. 같은 참조, 프롬프트, resolution이면 ComfyUI가 텍스트 인코딩 결과를 재사용한다(cal2 8.15초) -> 시간 비교 때 주의.
- 완성 장면(키프레임)을 image 1로 넣으면 Qwen 2.1은 그 그림을 편집 원본처럼 다뤄 구도와 동작을 유지했다(item 5, 같은 seed, 1회 관찰). 동작을 바꾸는 방법은 8장 (1)에서 하나씩 시험한다(추정). 생성 그림을 다시 참조로 넣자 대비, 선명도가 커지고 색이 푸르게 바뀌었다(1회 관찰). 승격 에셋을 연쇄로 쓰면 누적될 수 있다(추정).
- git log --oneline 출력을 변수로 받으면 (HEAD -> main, origin/main) 표시가 빠진다(decorate=auto, 2026-12-18 생성 상자가 이 때문에 멈춤, 추정). 첫 확인은 git rev-parse --short HEAD와 origin/strataStudio의 해시를 비교한다(P0 이후 새 저장소).
- M6 순서: 사용자 지시(2026-12-18)로 검증 UI를 M4보다 먼저 만든다(M3.5, 8-7). 나머지 M6 화면은 M3.5 결과를 본 뒤 정한다.
- 승격은 새 이름(v1)만 받는다. 기존 에셋에 버전으로 넣으면 views가 통째로 바뀌어(예: char 얼굴이 키프레임으로) 그 에셋을 쓰는 자동 컴파일이 달라지므로 막았다(0a68629). 기존 에셋에 버전 추가가 필요해지면 그때 정한다. 키프레임용 kind는 없어서 승격 에셋의 kind는 사람이 고른다(2026-12-18은 @char:minho_lab, full).
- PowerShell에서 cli.py 출력을 파이프로 & $py -c 에 넘기자 입력이 비어 JSON 오류가 났다(2026-12-18, 원인 미확인). 확인 스크립트는 here-string을 $py - 로 넘기거나 임시 파일로 저장해 실행한다.

### 8-4. M1에서 정한 것 (VML_SPEC 초안 2에 반영함, 53464f4)
- VML은 JSON으로 적는다(YAML 패키지를 쓰지 않으므로). use 안의 값은 그 단계에 직접 적은 값과 같다. 목록 교체는 {"=": [...]}, null은 상속을 끊는다.
- @shot:<id>.last|first는 예약 참조다. 컴파일 때는 그 shot이 문서에 있는지만 검사하고, 파일은 M3/M4 실행 때 채운다.
- max_refs를 넘으면 컴파일러는 시트 계획(마지막 슬롯의 sheet 목록)과 경고만 출력하고, 실제 합성은 실행기(M3)가 한다.
- 등록 안 된 레시피는 경고만 하고 max_refs 제한 없이 컴파일한다.
- lock은 studio.db의 project_lock에 둔다. 다시 lock해도 버전을 올리지 않는다. 버전 없이 쓰고 lock도 없으면 최신을 쓰고 경고한다. lock된 버전은 삭제할 수 없고, 삭제한 버전 번호는 다시 쓰지 않는다.
- 에셋 이름 규칙: [a-z0-9][a-z0-9_-]*

### 8-5. M2 결과 (2026-12-17, 같은 에셋, M2_lab S01-01: minho, 회색 작업복, 실험실, 머리 감싸고 좌절)
| 방식 | 전체 시간 | 샘플링 | 결과 |
|---|---|---|---|
| FLUX 3 Klein, 참조 3장, 1248x1680, 16스텝 | 201.56초 | 49초 | 얼굴, 복장, 동작 유지. 확장 모델이 자세한 문장을 자동으로 씀. 배경은 그림 2와 3이 섞임, 소품이 새어 들어옴 |
| Qwen 2.1, 참조 2장(얼굴 + 작업복 여성 그림), 짧은 프롬프트 | 49.83~67.30초 | 24초 | 두 사람, 얼굴이 빨갛게 됨(역할 문장 없음) |
| Qwen 2.1, 참조 2장, "One man only"와 역할 문장 | 53.82~53.89초 | 24초 | 한 사람, 옷과 배경 따름. 장갑, 시계, 모니터가 새어 들어옴 |
| Qwen 2.1, 참조 3장(칸마다 한 장) | 134.65초 | 102초 | 깨끗하지만 배경이 약하고 느림 |
| Qwen 2.1, 참조 2장(얼굴 + 시트), 짧은 역할 문장 | 55.74초 | 24초 | 세 칸 콜라주, 세 사람 |
| 시트 + 콜라주 금지 | 미확인 | - | 한 장, 한 사람. 옷과 배경이 밋밋함 |
| 시트 + 자세한 설명 | 미확인 | - | 옷과 배경이 살아남. 장비가 사라짐("no wafer" 금지 문장 때문) |
| 시트 + 장비 이름 지정 | 미확인 | - | 장비 들어옴. 배경을 왼쪽 그림에서 가져옴 |
| 시트 + 칸별 역할(최종) | 미확인(약 55초 추정) | - | 성공(사용자 판정 perfect): 얼굴 minho, 작업복, 책상 위 깨진 웨이퍼/빨간 시계/FAILURE 모니터, 배경은 시트 오른쪽 실험실 |
- 기본 레시피 결정: keyframe_qwen21, 참조 2장(얼굴 + 시트). FLUX보다 약 3.6배 빠르고, 역할 문장이 있으면 품질이 충분하다. 시트 방식이면 KVCacheModel을 써서 샘플링 24초(실측).
- Qwen은 역할 문장이 결과를 정한다. 필요한 문장: (1) 한 장짜리 사진, image 1의 사람 한 명, 콜라주와 칸 나눔 금지 (2) 시트는 참고용, 모양을 따라 하지 말고 시트 속 사람을 그리지 말 것 (3) 칸마다 가져올 것만 이름을 대어 나열 (4) 배경은 한 칸에서만 가져오고 다른 칸 배경은 쓰지 말 것 (5) 끝에 "Only one person in the entire image." 다시 적기.
- 금지 문장은 넓게 먹는다("not the objects she holds", "no wafer"가 장비까지 지움). 금지는 좁게, 필요한 것은 이름으로 적는다. 장갑 같은 몸 일부는 새어 들어오므로 "Bare hands, no gloves"를 따로 적는다.
- 자세한 canon이 있어야 옷과 배경이 산다. "grey work jacket" 한 줄로는 부족하다.
- 장소 그림에 사람이 있어도 "take only the room, not the man in it"으로 막힌다. 장소 에셋에 사람이 있어도 된다.
- 설계 반영(M3): 컴파일러가 refs, 시트 칸 위치(LEFT/RIGHT), 에셋 canon으로 위 역할 문장을 자동 작성하고 compiled에 남긴다. 장면에 필요한 물건은 복장 그림에서 빌리지 않고 별도 prop 에셋으로 둔다. 이 문장은 에셋 ID에서 만들어지므로 2장의 금지 항목(ID 없이 긴 프롬프트)과 충돌하지 않는다.
- 성공 프롬프트(최종, image 1 = qwen_ref1.png, image 2 = qwen_ref2.png): A single photograph showing exactly one person: the man from image 1, an East Asian man in his 30s. Not a collage, no split panels, no borders. Keep his exact facial identity from image 1: warm light skin, dark brown eyes, straight brows, defined jawline, short neat black hair. Image 2 is a reference sheet with two parts; do not reproduce its layout and do not draw any person from image 2. From the LEFT part of image 2 take only two things: the grey work jacket (structured seams, dark zipper trim, white inner collar, pen in the chest pocket) and the test equipment on the desk (an iridescent silicon wafer cracked into fractured pieces, a compact device with a red digital clock display, a small diagnostic monitor showing a red FAILURE message). Do not use the background of the left part. The background behind him must be copied from the RIGHT part of image 2: the same laboratory room that stands behind the man in the right part, with the same layout, depth, ceiling lights, equipment and colors. Take only the room from the right part, not the man in it and not the glowing wafer he holds. He sits alone at a metal desk in that room, with the equipment from the left part on the desk in front of him. Both hands press against the sides of his head, fingers in his hair, elbows on the desk, tense furrowed brow, face fully visible and near-frontal. Bare hands, no gloves. Medium shot, eye level, the desk and equipment clearly visible in the lower part of the frame. Only one person in the entire image.

### 8-6. 실험 모드 결정 (2026-12-18, 사용자 지시, 개정 4)
- 자동으로 고른 참조와 자동 문장만으로는 최상 결과가 나오지 않는다. 개발 기간에는 사람이 에셋을 골라 넣고 프롬프트를 고치며 최적을 찾는다. Qwen 2.1 워크플로는 참조 10장(image_1~image_10)까지 받으므로 필요하면 쓴다.
- 한 사진에서 필요한 것만 이름으로 설명하면 그것만 가져온다(M2 실측). 그래서 장비만 따로 잘라 낸 그림은 필요 없다. 장비 prop 에셋은 복장과 같은 사진을 쓰고 canon만 장비로 적어도 된다.
- 형식(7f781a1에서 구현): take.refs = ["@char:minho", {"asset": "@place:lab_night", "view": "full"}, {"sheet": ["@outfit:grey_work", "@place:lab_night"]}]. 목록 순서가 image 번호다. 수동 sheet의 칸 위치는 적은 순서대로 LEFT/RIGHT(3칸이면 MIDDLE). take.refs는 목록 합치기를 하지 않고 가장 아래 단계 값이 이긴다. take.prompt는 프롬프트 전체 교체, take.prompt_file은 파일에서 읽기, take.prompt_append는 덧붙이기.
- 수량: recipe.max_refs는 자동 컴파일 기본(keyframe_qwen21은 2), recipe.max_refs_limit는 모델 최대(keyframe_qwen21은 10). 수동 refs는 limit까지 넣고 자동 시트 합성을 하지 않는다. 넘으면 오류.
- 10칸 연결: 내보낸 workflow_api.json에는 LoadImage 2개(470, 475)만 연결되어 있다. 칸 추가는 recipe의 ref_slots(대상 노드 459:474, 입력 이름 images.image_{n})에 따라 실행기가 LoadImage를 추가해 연결한다. 3장에서 동작 확인(item 4, 2026-12-18, 실측). 4장 이상은 미시험.
- 노하우 기록과 박제: item.compiled에 refs_source, prompt_source, auto_prompt, 최종 prompt를 남기고 사용자가 note와 selected로 판정한다. 반복해서 좋은 방법은 prompt_style 새 버전(roles_v2 ...)이나 레시피 기본값으로 박제하고 8장에 기록한다.
- 시트 합성 규칙(M2 qwen_ref2.png 실측, 2026-12-18, 평균 오차 0.00): 각 그림을 비율 유지로 높이 1024에 맞춤(LANCZOS), 칸 사이 흰색(255,255,255) 16px, 바깥 여백 없음, 순서는 sheet 목록 순서. recipe의 sheet 항목 {"height": 1024, "gap": 16, "gap_color": [255, 255, 255], "resample": "lanczos"}에 둔다. 에셋 그림은 RGBA라 sha는 M2 파일과 달랐지만 픽셀은 같았다(얼굴, 복장, 실측). 합성 전에 RGB로 바꾼다.
- Pillow는 ComfyUI python(python_embeded)에 들어 있고 위 검사에서 동작했다(실측). 개정 5에서 2장 허용 목록에 넣었다.
- 운영 목표(2026-12-18 사용자 지시, 개정 6): 개발 뒤에는 사람과 LLM이 ComfyUI, PowerShell, 다른 도구 없이 UI(사람)와 HTTP API(LLM)만으로 이미지 선택과 프롬프트로 최선의 결과를 만들고 검증한다. 개발 중에는 ComfyUI 화면과 PowerShell을 확인용으로 쓴다. M1~M5에서 만드는 CLI와 확인 상자는 개발용이고, 같은 기능을 M6 화면과 M7 API가 부른다.
- 백그라운드화 대상(개발 뒤 사람이 하지 않는 일): ComfyUI 시작, 상태 확인, 재시작(launcher는 레시피 값), RAM과 VRAM 확인(기준은 8-3), 생성 대기열과 진행 표시, 그림 업로드와 시트 합성, 결과 저장, 실패 이유 표시. 프로젝트와 VML을 등록하지 않고 바로 생성하는 빠른 작업도 된다(내부에서 임시 shot으로 처리, 방식은 M6에서 정한다).
- 검증 수단(UI와 API 공통): 생성 전에 실제로 보낼 그림과 최종 프롬프트를 보여 준다, 결과를 입력 그림과 나란히 본다, 같은 seed로 한 가지만 바꾼 결과를 비교한다, 판정(selected, note)을 저장한다, 기록된 입력으로 재현한다. 자동 품질 점수(얼굴 닮음 등)는 새 패키지가 필요해 보류한다.

### 8-7. 능력 시험 계획 (2026-12-18 사용자 지시, 개정 7)
- 목적: Qwen 2.1(keyframe_qwen21)이 공통 에셋과 프롬프트(필요하면 추가 이미지)만으로 무엇을 할 수 있는지, 미리 정한 시험을 차례로 돌려 가능, 조정 필요, 불가능으로 나눈다. 한 장씩 사용자에게 묻지 않는다.
- 공통 에셋: @char:minho@v2(face), @outfit:grey_work@v2(full), @place:lab_night@v2(full), @prop:test_kit@v1, @char:minho_lab@v1(승격). 기준 구성은 item 4 방식(image 1 얼굴, image 2 복장, image 3 장소)과 item 4 프롬프트이고, 시험마다 한 가지만 바꾼다.
- 시험 분류(v1, 38개): A 기준 재현 2(시트 방식, 참조 3장), B 동작 6(서서 웨이퍼 들기, 걷기, 타이핑, 쭈그려 줍기, 뒤돌아 창가, 전화), C 카메라 5(얼굴 클로즈업, 전신 와이드, 옆모습, 하이앵글, 어깨 너머), D 표정 3(웃음, 분노, 눈물), E 장소 4(같은 방 낮, 같은 방 다른 구석, 프롬프트만 옥상 밤, 프롬프트만 회사 복도), F 의상 3(프롬프트만 흰 가운, 방진복, 정장), G 소품 3(소품 그림을 4번째 참조, 프롬프트만 노트북, 현미경에 웨이퍼 올리기), H 인원 3(프롬프트만 여성 동료 추가, 두 사람 대화, 배경 군중), I 연속성 3(승격 그림 image 2 + 얼굴 image 1, 편집 지시형 문장, 다른 seed), J 참조 구성 3(얼굴만 + 프롬프트, 참조 4장, 자동 컴파일 roles_v1), K 화풍 2(애니메이션, 연필 스케치), L 글자 1(모니터 지정 문구).
- 추가 이미지: 두 번째 인물, 장소, 의상이 필요하면 프롬프트만으로 만든 결과 중 좋은 것을 승격해서 쓴다(사용자에게 사진을 요구하지 않는 것이 기본).
- 화질 단계(사용자 지시 2026-12-18): 모든 시험은 속성(draft) 화질로 하고 최종(final) 화질과 따로 둔다. 값은 recipe.json presets에 둔다(4장). final = 지금 값(출력은 image 1 크기, 참조 resolution 1024, steps 25). draft 후보 = 출력 약 512x672(custom_size true), 참조 resolution 512, steps 12~16(추정, 보정에서 정함). 일괄 실행은 모델을 한 번만 불러온다. 한계: 크기가 다르면 같은 seed라도 다른 그림이 나온다(추정) -> 속성에서 고르는 것은 그림이 아니라 구성(참조, 프롬프트)이고, 최종은 그 구성으로 final 재생성 후 고르거나 M5 업스케일로 한다. 저해상도에서 판정이 어려운 항목(L 글자, C 전신의 작은 얼굴)은 final 표본으로 확인한다.
- 보정(draft 값 정하기): 기준 구성(item 4)과 같은 seed로 설정 3~4개(출력 크기, 참조 resolution, steps 조합)를 생성해 시간과 공통 5항목을 비교한다. 5항목을 통과하는 가장 빠른 설정을 draft로 정한다. 목표 1장 40초 이하, 38개 약 25분 이내(목표, 미측정).
- 보정 결과(2026-12-18, item 6~10, 출력 512x672, item 4 구성과 seed, ComfyUI 시간 실측): cal1 res512 st25 27.83초, cal2 res512 st12 8.15초(텍스트 인코딩 재사용, 공정 비교 아님), cal3 축소800 res0 st12 31.44초, cal4 축소800 res512 st12 20.83초, cal5 res1024 st12 68.05초(item 4 final 134.92초). 다섯 장 모두 공통 5항목 통과(접촉 시트 눈 판정, 세부는 미판정). draft 값 = 출력 512x672(custom_size true), resolution 512, steps 12, ref_max_side 800(cal4, 약 21초, final의 약 1/6). 38개 약 15분(추정). steps 25도 샘플링 약 10초라 필요하면 쓴다. 같은 seed면 크기가 달라도 구도, 동작, 소품 배치가 item 4와 거의 같았다(1회 관찰) -> 위 화질 단계 항목의 "다른 그림이 나온다"는 추정은 틀렸다. draft에서 고른 구성과 seed를 final로 다시 만들면 비슷한 그림이 나올 가능성이 높다(추정, final 표본으로 확인).
- 능력 기록 1차(story1, 장면마다 seed 1개, 축소 캡처 눈 판정, 2026-12-18): O = 프롬프트만으로 10년 뒤 모습과 코트, 빗속 네온 밤거리(S1, S2), 우산 여인 + 전경의 흐린 얼굴인 2인 시점 구도(S3), 연구소에서 깨어남(S4), 얼굴 없는 인서트의 지정 숫자 11:13:25(S5), 참조 없는 새 인물 이태호(안경, 회색 머리, 네이비 정장)가 S7~S9에서 비슷하게 유지됨, 2인 투샷(S7, S8). △ = 웨이퍼 파손 순간은 표현했으나 같은 장면의 시계 숫자가 깨짐(S6), 화난 표정과 일어나는 동작이 약함(S7), 손가락질 대신 물건을 든 것처럼 보임(S8). X = 뒤돌아 문 밖으로 나가는 뒷모습과 민호 어깨 너머 구도(S9, 두 사람 모두 정면). seed 1개라 가능 확정은 아니다(판정 규칙상 seed 2개). 조정 후보: 등 돌림은 seen from behind 같은 문장을 앞에 둔다, 이태호는 좋은 장면을 @char:taeho로 승격해 참조로 쓴다.
- 판정: 공통 5항목(지정 인원, 같은 얼굴, 의상 지정대로, 장소 지정대로, 콜라주 없음) + 시험별 목표 1~2항목. 1차는 seed 1개, 통과한 시험만 seed 1개 더. 가능 = 두 seed 모두 전 항목 통과, 조정 필요 = 한 seed만 통과하거나 목표 일부만, 불가능 = 두 seed 모두 목표 실패 또는 얼굴이 무너짐. 조정 필요는 문장이나 참조 구성을 바꿔 한 번 더 시험한다.
- 실행: 시험 목록은 studio/tests/capability_v1.json(데이터), 일괄 실행은 cli.py batch, 분류별 접촉 시트(시험 id가 붙은 격자 그림)를 만든다. RAM 여유 1.0GB 미만이면 멈추고, 다시 실행하면 끝난 시험은 건너뛴다. 각 item의 compiled에 quality와 실제 칸 값을 남긴다.
- 검증 UI(M3.5, M6의 첫 부분): 앱(포트 8199, aiohttp)에서 시험별로 참조 그림, 최종 프롬프트, 결과를 나란히 보고 O/△/X와 메모를 저장한다. 결과는 능력표(분류 x 판정)로 보이고 8-7에 기록한다. 1차 판정은 접촉 시트를 보고 assistant가 하고, 사용자는 UI에서 고친다.

## 9. 기존 자산과 실측 (상세는 SESSION_NEXT.md)
- 이미지: workflows/anchor_faceswap_qwen21.json (Qwen Image 2.1, 참조 2장), 장당 약 70-75초 (HANDOFF.md)
- clip: LTX Director 워크플로(가이드 키프레임), 256x320 초안 1회차 103초, 시드만 바꾼 2회차 51초 (SESSION_NEXT 9-2)
- final: utility_relayvsr_video_x4_upscale, 영상 1초당 약 25초, 첫 실행 약 114초 추가 (11-6, 928x1376 입력)
- 실행: run_stratadisk.bat(저·중해상도), run_stratadisk_hires.bat(1024x768 이상), --disable-comfy-compiler --use-sage-attention
- 장중(15:30 전)에는 자동매매 때문에 RAM 여유가 1.7-3.4GB까지 떨어진다. 2026-12-18 사용자 결정: 장중에도 생성 시험은 1장씩 해도 된다(item 1, 2를 장중에 생성, 에러 없음, 실측). 여러 장, 영상, 업스케일 같은 무거운 작업은 장 마감 후에 한다.