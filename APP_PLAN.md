# StrataStudio 앱 설계 (APP_PLAN.md) - 2026-12-17 확정

## 0. 세션 규칙 (최우선)
- 새 세션은 이 문서의 0장과 7장(현재 단계)만 읽고 시작한다. 기술 세부는 SESSION_NEXT.md를 참고한다.
- 한 세션에는 7장에 적힌 단계 하나만 진행한다. 끝나면 7장을 고쳐서 커밋한다.
- 2장(하지 않는 것)에 있는 일이나 새 방향은 이 문서를 먼저 고친 뒤에만 시작한다.
- 안내는 한 번에 한 단계씩 한다. 실측과 추정을 구분한다. 명령은 PowerShell로 한다.

## 1. 목적
- 앵커 이미지 생성과 수정, 키프레임 생성, 동영상 초안, 최종 업스케일을 하나의 화면과 하나의 API로 처리한다.
- ComfyUI는 보이지 않는 엔진으로만 쓴다. 사용자(인간이나 에이전트)는 프롬프트만 보낸다.
- 외부 LLM에 이미지를 요청하는 것과 같은 방식으로, 요청을 보내면 결과물이 돌아온다. 결과물은 CRUD가 가능하다.
- 작업 방식: 작은 크기로 빨리 여러 번 만든다 -> 내용(연결, 얼굴, 복장, 장소, 동작)이 맞는 것을 고른다 -> 고른 것만 그대로 최종 업스케일한다.

## 2. 하지 않는 것 (이 문서를 고치기 전까지)
- StrataDisk 엔진(__init__.py, generic.py)과 검증된 워크플로 내부 수정
- 2단계 refine, Sparse attention, 새 모델 시험
- 새 Python 패키지 설치. aiohttp(ComfyUI에 포함), sqlite3(표준)만 쓴다.

## 3. 구조
- 인간(웹 화면)과 에이전트(HTTP)가 같은 API를 쓴다 -> StrataStudio 앱(포트 8199) -> ComfyUI API(127.0.0.1:8188, 화면 숨김) -> StrataDisk
- 코드 위치: 저장소의 studio/ 폴더 (ComfyUI는 루트의 __init__.py만 불러오므로 영향 없음)
- 데이터 위치: E:\video\studio_data\ (studio.db와 결과 파일)
- 템플릿: studio/templates/*.json (ComfyUI "API 형식으로 내보내기") + studio/templates/map.json (바꿔 넣을 노드 id와 입력 이름)

## 4. 데이터 모델 (연결을 구조로 보장)
- project: 이름, 고정 설정(인물, 복장, 장소, 화풍). 모든 생성 요청 앞에 자동으로 붙는다.
- item: id, project, kind(anchor | keyframe | clip | final), parent_ids, prompt, seed, 설정, 파일 경로, status(queued | running | done | failed), selected, note, 생성 시각
- 규칙: keyframe은 anchor를, clip은 selected keyframe을, final은 selected clip을 부모로 가져야 한다. 다시 생성할 때는 부모와 고정 설정을 그대로 물려받는다.

## 5. API (인간 화면과 에이전트 공통)
- POST /api/items {project, kind, prompt, parent_ids, seed?, size?} -> {id, status}
- GET /api/items?project=&kind= / GET /api/items/{id} / GET /api/items/{id}/file
- PATCH /api/items/{id} {selected?, note?} / DELETE /api/items/{id}
- POST /api/items/{id}/regenerate {prompt?, seed?} -> 새 item (원본은 남긴다)
- POST /api/projects / GET /api/projects / PATCH /api/projects/{id}

## 6. 단계와 완료 기준
| 단계 | 내용 | 완료 기준 |
|---|---|---|
| M0 | 이 문서 + 워크플로 4개(anchor, keyframe, clip, upscale)를 API 형식으로 저장 | studio/templates에 4개 + map.json |
| M1 | 앱 최소판: 프롬프트로 anchor 1장 생성 | PowerShell 요청 1번으로 이미지 파일이 나옴 |
| M2 | CRUD + 웹 화면(목록, 보기, 삭제, 다시 생성, 고르기) | 브라우저에서 전부 됨 |
| M3 | keyframe, clip 연결 | anchor -> keyframe -> clip이 화면에서 이어짐 |
| M4 | 최종 업스케일: 16:9, 9:16, 1K~4K 표준 크기 기본, 필요시 사용자 크기 | 고른 clip이 한 번에 최종 파일이 됨 |
| M5 | 에이전트용 API 문서 정리 | 에이전트가 문서만 보고 전체 과정 수행 |

## 7. 현재 단계
- M0 진행 중: 설계 문서 커밋 완료. 다음은 워크플로 4개를 API 형식으로 내보내기.
- 보류: upscale_size.py(크기 맞춤 노드 초안, 커밋 안 함, 실행 검증 안 함) -> M4에서 쓸지 결정

## 8. 기존 자산과 실측 (상세는 SESSION_NEXT.md)
- anchor/keyframe: workflows/anchor_faceswap_qwen21.json, 장당 약 70-75초 (7장)
- clip: LTX Director 워크플로, 256x320 초안 1회차 103초, 시드만 바꾼 2회차 51초 (9-2)
- final: utility_relayvsr_video_x4_upscale, 영상 1초당 약 25초, 첫 실행 약 114초 추가 (11-6, 928x1376 입력)
- 실행: run_stratadisk.bat(저·중해상도), run_stratadisk_hires.bat(1024x768 이상), --disable-comfy-compiler --use-sage-attention
- 장중(15:30 전)에는 자동매매 때문에 RAM 여유가 1.7-3.4GB까지 떨어진다. 무거운 생성은 장 마감 후에 한다.