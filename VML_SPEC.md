# VML 명세 (Visual Manipulation Language) - 2026-12-17 초안 1

## 1. 원칙
- 한 번 등록한 에셋은 긴 프롬프트 없이 ID로 참조한다. 어떤 작업에서든, 몇 개든 참조할 수 있다.
- 지시는 project -> scene -> shot -> take 순서로 상속되며, 아래 단계는 달라지는 것만 적는다.
- 일관성(얼굴, 복장, 장소, 소품, 동작)은 프롬프트가 아니라 참조 이미지 구조로 보장한다.

## 2. 에셋 레지스트리 (전역, 프로젝트 공통)
- 종류: char(인물) | outfit(복장) | place(장소) | prop(소품) | style(화풍) | motion(동작 참조) | voice(목소리)
- ID: @<종류>:<이름>[@v<n>]  예) @char:minho, @char:minho@v2
- 버전은 바꾸지 않는다(immutable). 고치면 새 버전이 생긴다. 프로젝트는 쓰는 버전을 lock한다.
- 에셋 항목: id, kind, version, views[{role: front|side|back|face|full|detail, file}], canon(정식 설명 한 줄), source(recipe, model, seed, parents), tags
- 승격: 생성 결과(키프레임, 영상의 특정 프레임, last 프레임)를 에셋으로 승격할 수 있다.
- 저장: E:\video\studio_data\assets\<kind>\<name>\v<n>\ (이미지 + asset.json), 목록은 studio.db

## 3. 문서 구조 (예)
project: P01_lab
  use:   { style: "@style:cine_v1", aspect: "9:16", fps: 24 }
  cast:  [ "@char:minho", "@char:jiwoo" ]
scene: S01
  place:  "@place:lab_night"
  outfit: { minho: "@outfit:grey_work" }
shot: S01-02
  chars:  [ minho ]
  props:  [ "@prop:capsule" ]
  start:  "@shot:S01-01.last"
  action: "minho holds his head at the desk"
  camera: "slow push-in"
  seconds: 5
take: { recipe: keyframe_flux3klein, model: auto, seed: 1234 }

## 4. 상속 규칙
- 스칼라 값: 아래 단계가 덮어쓴다.
- 사전(outfit 등): 키 단위로 합친다.
- 목록(cast, props): 기본은 합치기. 명시적으로 "=["...]"로 쓰면 교체한다.
- 해제: null로 쓰면 상속을 끊는다.

## 5. 컴파일 (생성 전에 반드시 결과를 보여 준다)
1. ID를 lock된 버전으로 해석한다. 없는 ID는 오류로 멈춘다(조용히 넘어가지 않는다).
2. 참조 이미지 목록을 만든다. 순서: start(이전 장면) > char 얼굴 > outfit > place > prop > style
3. 이름표 프롬프트를 만든다. 예) "Image 1 is minho (face). Image 2 is minho's outfit. Image 3 is the location." + canon + action + camera
4. 레시피의 max_refs보다 많으면 우선순위대로 담고, 나머지는 시트 합성(여러 장을 한 장으로)으로 넣고 경고를 남긴다.
5. 출력: {recipe, refs[{slot, asset_id, view, file}], prompt, params, warnings} -> 실행기로 넘긴다.

## 6. 모델 선정 기준
- 필수: 참조 이미지 n개 수용, 얼굴/복장/장소 유지. 레시피에 max_refs를 적는다.
- 판정: 같은 에셋과 같은 VML로 후보 레시피를 A/B 생성해서 사람이 고른다(M2).
- 후보(2026-12 조사, 로컬 검증 안 함): FLUX 3 Image Klein(참조 최대 10장), Qwen Image 2.1(기본 2장, 현재 사용), LTX 2.5 + Licon MSR V2 LoRA(최대 5장, 얼굴 유지는 약하다는 보고, StrataDisk는 LoRA 미지원), LTX Director 가이드 키프레임(실측 검증)
- 기본 구조: 캐릭터 시트 -> 다중 참조 키프레임 -> 키프레임을 가이드로 쓴 영상 -> 업스케일