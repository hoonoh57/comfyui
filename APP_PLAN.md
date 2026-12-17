# StrataStudio 앱 설계 (APP_PLAN.md) - 2026-12-17 개정 3 (레시피 + 에셋 레지스트리 + VML)

## 0. 세션 규칙 (최우선)
- 새 세션은 이 문서의 0장과 8장(현재 단계)을 읽고 시작한다. 일관성 구조는 VML_SPEC.md, 기술 세부는 SESSION_NEXT.md를 참고한다.
- 한 세션에는 8장에 적힌 단계 하나만 진행한다. 끝나면 8장을 고쳐서 커밋한다.
- 2장(하지 않는 것)에 있는 일이나 새 방향은 이 문서를 먼저 고친 뒤에만 시작한다.
- 안내는 한 번에 한 단계씩 한다. 실측과 추정을 구분한다. 명령은 PowerShell로 한다.
- 앞 단계의 출력을 확인한 뒤에만 다음 단계로 간다.
- 파일은 UTF-8(BOM 없음)로 쓴다. PowerShell에서 확인할 때는 -Encoding UTF8로 읽는다(프로필에 기본값 등록함).
- 문서 수정 스크립트는 부분 치환 대신 파일 전체를 새로 쓰고, 커밋 전에 변경 여부를 검사한다(2026-12-17 개정 3 커밋 누락 사고).
- 붙여 넣기용 PowerShell 스크립트에서는 if와 else를 같은 줄에 쓴다(줄을 나누면 콘솔이 else를 새 명령으로 읽는다).
- 세션을 끝낼 때 커밋하지 않은 파일, 보류 사항, 다음 할 일은 사용자에게 말로만 전하지 않고 8장에 기록하고 push한다.

## 1. 목적
- 캐릭터 시트(인물, 복장, 장소, 소품, 화풍) 등록, 키프레임 생성, 동영상 초안, 최종 업스케일을 하나의 화면과 하나의 API로 처리한다.
- ComfyUI는 보이지 않는 엔진으로만 쓴다. 사용자(인간이나 에이전트)는 VML(짧은 지시와 에셋 ID)만 보낸다.
- 외부 LLM에 이미지를 요청하는 것과 같은 방식으로, 요청을 보내면 결과물이 돌아온다. 결과물과 에셋은 CRUD가 가능하다.
- 작업 방식: 작은 크기로 빨리 여러 번 만든다 -> 내용(연결, 얼굴, 복장, 장소, 동작)이 맞는 것을 고른다 -> 고른 것만 그대로 최종 업스케일한다.
- 일관성은 참조 이미지 n개를 받는 모델과 에셋 ID 구조로 보장한다(VML_SPEC.md).
- 생성 방법과 모델은 하드코딩하지 않는다. 결과가 나쁘면 레시피나 모델을 바꿔 다시 생성할 수 있어야 하고, 작업이 멈추면 안 된다.

## 2. 하지 않는 것 (이 문서를 고치기 전까지)
- StrataDisk 엔진(__init__.py, generic.py)과 검증된 워크플로 내부 수정
- 2단계 refine, Sparse attention 같은 생성 기술 연구
- 새 Python 패키지 설치. aiohttp(ComfyUI에 포함), sqlite3(표준)만 쓴다.
- 앱 코드 안에 모델 파일 이름, 노드 id, 워크플로 내용을 적는 것 (모두 레시피에 둔다)
- 에셋 ID 없이 긴 프롬프트로 인물, 복장, 장소를 묘사해서 일관성을 맞추는 것

## 3. 구조
- 인간(웹 화면)과 에이전트(HTTP)가 같은 API를 쓴다 -> StrataStudio 앱(포트 8199) -> VML 컴파일러 -> 레시피 실행기 -> ComfyUI API(127.0.0.1:8188, 화면 숨김) -> StrataDisk
- 코드 위치: 저장소의 studio/ 폴더 (ComfyUI는 루트의 __init__.py만 불러오므로 영향 없음)
- 데이터 위치: E:\video\studio_data\ (studio.db, assets\, 결과 파일, 업로드 파일)

## 4. 레시피 등록 구조 (생성 방법과 모델 선택)
- 위치: studio/recipes/<kind>/<레시피 이름>/ 에 workflow_api.json + recipe.json
- kind: sheet | keyframe | clip | final
- recipe.json 항목: name, kind, status(verified | experimental), launcher(run_stratadisk.bat | run_stratadisk_hires.bat), max_refs, fields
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
- 다시 생성: 같은 shot의 VML을 다시 컴파일하고, take(레시피, 모델, 시드)만 바꾼다. 원본 item은 남긴다.
- 실패: status failed와 error를 남기고, 다른 레시피로 바로 다시 생성할 수 있다.
- 승격: item(키프레임, 영상 프레임)을 에셋으로 승격해서 어느 작업에서든 참조한다.

## 6. API (인간 화면과 에이전트 공통)
- 에셋: POST /api/assets (이미지 + kind + name + canon) / GET /api/assets?kind= / GET /api/assets/{id} / POST /api/assets/{id}/versions / DELETE (사용 중이면 거부)
- VML: PUT /api/projects/{id}/vml / POST /api/compile {project, shot, take?} -> 컴파일 결과(생성 없음)
- 생성: POST /api/shots/{id}/takes {recipe?, model?, seed?} -> item / GET /api/items?shot= / GET /api/items/{id}/file
- 결과: PATCH /api/items/{id} {selected?, note?} / DELETE /api/items/{id} / POST /api/items/{id}/promote {kind, name}
- 레시피: GET /api/recipes?kind= (칸 정보, max_refs, 모델 선택지 포함)

## 7. 단계와 완료 기준 (개정 3)
| 단계 | 내용 | 완료 기준 |
|---|---|---|
| M0 | 설계 고정 (APP_PLAN 개정 3, VML_SPEC 초안 1) | 두 문서 커밋 |
| M1 | 에셋 레지스트리 + VML 컴파일러 (생성 없음) | 예제 VML이 참조 목록과 이름표 프롬프트로 컴파일됨, 없는 ID는 오류 |
| M2 | 모델 선정 시험: 같은 에셋으로 Qwen 2.1, FLUX 3 Klein 비교. MSR은 StrataDisk LoRA 문제 검토 | 키프레임 기본 레시피 결정, 결과 기록 |
| M3 | 키프레임 생성 연결 (컴파일 -> ComfyUI 실행 -> item 저장 -> 에셋 승격) | shot 1개의 키프레임이 VML로 생성됨 |
| M4 | 영상 생성 연결 (키프레임을 가이드로) | shot 1개의 초안 영상 |
| M5 | 최종 업스케일 (16:9, 9:16, 1K~4K 기본, 사용자 크기 가능) | 고른 clip이 한 번에 최종 파일이 됨 |
| M6 | 웹 화면 CRUD (에셋, VML, 결과) | 브라우저에서 전부 됨 |
| M7 | 에이전트용 API 문서 | 에이전트가 문서만 보고 전체 과정 수행 |

## 8. 현재 단계
- M1 완료 (코드 커밋 65beb1b, push 완료). studio/registry.py(에셋 레지스트리, sqlite3), studio/vml.py(상속과 컴파일러), studio/recipes.py(recipe.json 읽기), studio/cli.py, 예제 studio/examples/P01_lab.vml.json. 자체 시험 studio/test_m1.py 29개 통과(실측). 예제 S01-02가 참조 6개(start > char > outfit > place > prop > style, lock된 v1)와 이름표 프롬프트로 컴파일되고, 없는 ID(@prop:nothing)는 오류로 멈춘다.
- 다음은 M2: 모델 선정 시험(같은 에셋으로 Qwen 2.1, FLUX 3 Klein 비교). 무거운 생성이므로 장 마감(15:30) 뒤에 한다. 시작 전에 8-4의 결정을 VML_SPEC 초안 2로 반영해서 커밋한다.
- CLI: E:\video\comfyui\python_embeded\python.exe studio\cli.py -h (데이터 폴더 기본값 E:\video\studio_data, --data나 STUDIO_DATA로 변경). 시험: python studio\test_m1.py (임시 폴더만 씀)

### 8-1. 세션 시작 절차
1. 저장소 폴더(E:\video\comfyui\ComfyUI\custom_nodes\ComfyUI-StrataDisk)에서 `git status --short`와 `git log -1 --oneline`을 실행한다.
2. 결과가 8-2 기록과 같은지 확인한다. 다르면 M2를 시작하기 전에 차이의 원인부터 확인한다.
3. 문서는 GitHub raw 주소가 아니라 로컬 파일(또는 커밋 해시가 들어간 주소)로 읽는다. raw main 주소는 옛 내용을 줄 수 있다(2026-12-17 M1 세션에서 옛 APP_PLAN을 읽고 덮어쓸 뻔한 사고, 추정 원인: 캐시).

### 8-2. 커밋하지 않은 로컬 상태
- 기록 시각: 2026-12-17 M1 세션 종료, 기준: M1 코드 커밋 65beb1b 다음의 APP_PLAN 커밋
- git status --short 결과:
  - `?? SESSION_NEXT.md.bak_20261217_191235`
  - `?? SESSION_NEXT.md.bak_20261217_193922`
- upscale_size.py 없음 (스크립트 실행 안 함).
- __init__.py에 upscale_size 등록 없음.
- 처리 결정은 M5에서 한다. 채택하면 실행 검증 후 커밋하고, 버리면 `git checkout -- __init__.py; Remove-Item upscale_size.py`
- *.bak_* 파일은 문서 수정 스크립트가 만든 백업이다. 커밋 대상이 아니며 지워도 된다.
- Write-Utf8 함수는 PowerShell 창마다 다시 정의해야 한다(창을 바꾸면 "인식되지 않습니다" 오류).

### 8-3. 보류 사항
- upscale_size.py 채택 여부 -> M5에서 결정 (8-2 참고)
- 워크플로 API 내보내기 -> M2/M3에서 레시피를 등록할 때 진행
- VML_SPEC 6장의 모델 후보는 조사만 했고 로컬 검증은 하지 않았다 -> M2
- 8-4의 결정을 VML_SPEC 초안 2에 반영 -> M2 시작 전

### 8-4. M1에서 정한 것 (VML_SPEC에 아직 반영 안 함)
- VML은 JSON으로 적는다(YAML 패키지를 쓰지 않으므로). use 안의 값은 그 단계에 직접 적은 값과 같다. 목록 교체는 {"=": [...]}, null은 상속을 끊는다.
- @shot:<id>.last|first는 예약 참조다. 컴파일 때는 그 shot이 문서에 있는지만 검사하고, 파일은 M3/M4 실행 때 채운다.
- max_refs를 넘으면 컴파일러는 시트 계획(마지막 슬롯의 sheet 목록)과 경고만 출력하고, 실제 합성은 실행기(M3)가 한다.
- 등록 안 된 레시피는 경고만 하고 max_refs 제한 없이 컴파일한다.
- lock은 studio.db의 project_lock에 둔다. 다시 lock해도 버전을 올리지 않는다. 버전 없이 쓰고 lock도 없으면 최신을 쓰고 경고한다. lock된 버전은 삭제할 수 없고, 삭제한 버전 번호는 다시 쓰지 않는다.
- 에셋 이름 규칙: [a-z0-9][a-z0-9_-]*

## 9. 기존 자산과 실측 (상세는 SESSION_NEXT.md)
- 이미지: workflows/anchor_faceswap_qwen21.json (Qwen Image 2.1, 참조 2장), 장당 약 70-75초 (HANDOFF.md)
- clip: LTX Director 워크플로(가이드 키프레임), 256x320 초안 1회차 103초, 시드만 바꾼 2회차 51초 (SESSION_NEXT 9-2)
- final: utility_relayvsr_video_x4_upscale, 영상 1초당 약 25초, 첫 실행 약 114초 추가 (11-6, 928x1376 입력)
- 실행: run_stratadisk.bat(저·중해상도), run_stratadisk_hires.bat(1024x768 이상), --disable-comfy-compiler --use-sage-attention
- 장중(15:30 전)에는 자동매매 때문에 RAM 여유가 1.7-3.4GB까지 떨어진다. 무거운 생성은 장 마감 후에 한다.