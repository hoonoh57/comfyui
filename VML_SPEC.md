# VML 명세 (Visual Manipulation Language) - 2026-12-17 초안 2 (M1 구현 반영)

## 1. 원칙
- 한 번 등록한 에셋은 긴 프롬프트 없이 ID로 참조한다. 어떤 작업에서든, 몇 개든 참조할 수 있다.
- 지시는 project -> scene -> shot -> take 순서로 상속되며, 아래 단계는 달라지는 것만 적는다.
- 일관성(얼굴, 복장, 장소, 소품, 동작)은 프롬프트가 아니라 참조 이미지 구조로 보장한다.
- 구현: studio/registry.py(레지스트리), studio/vml.py(상속과 컴파일), 시험 studio/test_m1.py

## 2. 에셋 레지스트리 (전역, 프로젝트 공통)
- 종류: char(인물) | outfit(복장) | place(장소) | prop(소품) | style(화풍) | motion(동작 참조) | voice(목소리)
- ID: @<종류>:<이름>[@v<n>]  예) @char:minho, @char:minho@v2
- 이름 규칙: [a-z0-9][a-z0-9_-]* (소문자, 숫자, _, -). 어긋나면 등록과 컴파일 모두 오류.
- 버전은 바꾸지 않는다(immutable). 고치면 새 버전이 생긴다. 새 버전은 바꾸지 않은 항목(views, canon, tags)을 이전 버전에서 물려받는다.
- 삭제한 버전 번호는 다시 쓰지 않는다(v2를 지우고 새로 만들면 v3).
- 프로젝트는 쓰는 버전을 lock한다(studio.db의 project_lock).
  - lock은 문서에 나온 모든 에셋 ID에 대해 한다. 이미 lock된 에셋은 다시 lock해도 버전을 올리지 않는다(조용한 업그레이드 금지).
  - 버전을 적은 ID(@char:minho@v2)를 lock하면 그 버전으로 바뀐다.
  - lock된 버전은 삭제할 수 없다(사용 중 오류).
- 에셋 항목: id, kind, version, views[{role: front|side|back|face|full|detail, file}], canon(정식 설명 한 줄), source(recipe, model, seed, parents), tags
- 승격: 생성 결과(키프레임, 영상의 특정 프레임, last 프레임)를 에셋으로 승격할 수 있다(M3).
- 저장: E:\video\studio_data\assets\<kind>\<name>\v<n>\ (이미지 + asset.json), 목록은 studio.db. file은 데이터 폴더 기준 상대 경로.

## 3. 문서 구조
- 표기는 JSON이다(새 패키지를 쓰지 않으므로 YAML 아님). UTF-8, BOM이 있어도 읽는다.
- 최상위: {"vml": 1, "project": {...}, "scenes": [{..., "shots": [{...}]}]}
- 각 단계의 구조 키: id, use, scenes, shots. 그 밖의 키는 지시 값이다.
- 지시 키: cast, chars, outfit, place, props, style, start, action, camera, seconds, aspect, fps, negative, motion, voice, take, note. 모르는 키는 경고하고 무시한다.
- take: {recipe, model, seed, ...}. 컴파일 요청 때 take를 따로 주면 문서 값 위에 덮어쓴다(다시 생성).
- shot id는 문서 전체에서 겹치면 안 된다.
- chars는 cast의 이름(minho)이나 에셋 ID로 적는다. 생략하면 cast 전체를 쓰고 경고한다.
- outfit의 키는 cast 이름이어야 한다.

예 (studio/examples/P01_lab.vml.json 전체):

    {
      "vml": 1,
      "project": {
        "id": "P01_lab",
        "use": {"style": "@style:cine_v1", "aspect": "9:16", "fps": 24},
        "cast": ["@char:minho", "@char:jiwoo"],
        "take": {"recipe": "keyframe_flux3klein", "model": "auto"}
      },
      "scenes": [
        {
          "id": "S01",
          "place": "@place:lab_night",
          "outfit": {"minho": "@outfit:grey_work"},
          "shots": [
            {"id": "S01-01", "chars": ["minho", "jiwoo"],
             "action": "minho and jiwoo enter the dark lab", "camera": "wide static",
             "seconds": 4, "take": {"seed": 1000}},
            {"id": "S01-02", "chars": ["minho"], "props": ["@prop:capsule"],
             "start": "@shot:S01-01.last",
             "action": "minho holds his head at the desk", "camera": "slow push-in",
             "seconds": 5, "take": {"seed": 1234}}
          ]
        }
      ]
    }

## 4. 상속 규칙
- 순서: project -> scene -> shot -> take(요청). 각 단계에서 use 안의 값은 그 단계에 직접 적은 값과 같은 수준으로 본다(같은 키가 둘 다 있으면 직접 적은 값).
- 스칼라 값: 아래 단계가 덮어쓴다.
- 사전(outfit, take 등): 키 단위로 합친다.
- 목록(cast, props): 기본은 합치기(중복 제외). {"=": [...]}로 쓰면 교체한다.
- 해제: null로 쓰면 상속을 끊는다.

## 5. 컴파일 (생성 전에 반드시 결과를 보여 준다)
1. ID를 해석한다. 우선순위: ID에 적은 버전 > 프로젝트 lock > 최신 버전(경고: lock 안 됨). 적은 버전이 lock과 다르면 경고한다. 없는 ID, 종류가 틀린 ID(place에 @char), cast에 없는 이름은 오류로 멈춘다(조용히 넘어가지 않는다). 오류는 한 번에 모두 모아서 보여 준다.
2. 참조 이미지 목록을 만든다. 순서: start(이전 장면) > char 얼굴 > outfit > place > prop > style
   - view 선택: char는 face > front > full, outfit은 full > front > detail, place와 style은 full > front, prop은 detail > front > full. 없으면 첫 view.
   - start에는 @shot:<shot id>.last|first(예약 참조) 또는 에셋 ID를 쓴다. 예약 참조는 컴파일 때 그 shot이 문서에 있는지만 검사하고(자기 자신은 오류), file은 비워 두고 경고한다. 실제 프레임은 실행 때 채운다(M3/M4).
   - motion, voice는 이미지 슬롯에 넣지 않고 aux로 따로 출력한다.
3. 이름표 프롬프트를 만든다. "Image 1 is ... Image n is ..." + 각 에셋의 canon("minho: ...", "Location: ...") + action + "Camera: ..."
   예) "Image 1 is the starting frame (last frame of shot S01-01). Image 2 is minho (face). Image 3 is minho's outfit. Image 4 is the location. ... minho holds his head at the desk. Camera: slow push-in."
4. max_refs는 레시피의 recipe.json에서 읽는다(요청에서 직접 줄 수도 있다). 참조가 더 많으면 앞의 max_refs-1개는 그대로 담고, 나머지는 마지막 슬롯 하나의 시트 합성(여러 장을 한 장으로)으로 넣고 경고한다. 컴파일러는 시트 계획(sheet 목록)만 출력하고, 실제 합성은 실행기가 한다(M3).
5. 레시피가 아직 등록되지 않았으면 경고만 하고 max_refs 제한 없이 컴파일한다. take에 recipe가 없어도 경고만 한다.
6. 출력: {project, shot, recipe, refs[{slot, asset_id, view, file, sheet?}], prompt, params, warnings, aux?} -> 실행기로 넘긴다.
   - params: take의 recipe 외 값 + aspect, fps, seconds, negative + max_refs(정해졌을 때)
   - 오류 출력: {errors[], warnings[]}

## 6. 모델 선정 기준
- 필수: 참조 이미지 n개 수용, 얼굴/복장/장소 유지. 레시피에 max_refs를 적는다.
- 판정: 같은 에셋과 같은 VML로 후보 레시피를 A/B 생성해서 사람이 고른다(M2).
- 후보(2026-12 조사, 로컬 검증 안 함): FLUX 3 Image Klein(참조 최대 10장), Qwen Image 2.1(기본 2장, 현재 사용), LTX 2.5 + Licon MSR V2 LoRA(최대 5장, 얼굴 유지는 약하다는 보고, StrataDisk는 LoRA 미지원), LTX Director 가이드 키프레임(실측 검증)
- 기본 구조: 캐릭터 시트 -> 다중 참조 키프레임 -> 키프레임을 가이드로 쓴 영상 -> 업스케일