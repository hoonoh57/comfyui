\# ComfyUI-StrataDisk 인수인계 문서



\## 목적

LTX 2.5 22B(int8, 20GB) 트랜스포머를 RAM에 통째로 올리지 않고

SSD에서 블록 단위로 읽어 GPU에 공급하는 모델 로더 노드.

VRAM 8GB / RAM 32GB 노트북에서 대형 영상 모델을 돌리는 것이 목표.

계산 방식은 바꾸지 않음. 가중치 바이트가 원본과 같으므로 품질도 같음.



\## 검증된 환경 (이 조합에서만 동작 확인됨)

\- GPU: RTX 4070 Laptop 8GB (SM 8.9), RAM 32GB

\- ComfyUI: E:\\video\\comfyui (portable), commit 96489a7

\- PyTorch 2.14.1+cu130, Python 3.13 (python\_embeded), CUDA Toolkit 13.5

\- ComfyUI를 업데이트한 뒤에는 반드시 "검증 절차"를 다시 할 것



\## 파일

\- 원본 모델: C:\\ai\_models\\diffusion\_models\\ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors

&#x20; (20.03GB, 텐서 7229개, I8 19.12GB)

\- 스트리밍 파일: C:\\ai\_models\\ltx25\_stream.strm (+ 목차 json)

&#x20; - repack\_ltx.py로 생성 (약 151초). 블록별로 모으고 실행 순서대로 4KB 정렬

&#x20; - 65 units: 상주 부분 0.80GB + 블록 64개 (메인 48개 각 약 370MB, 커넥터 16개 각 약 48MB)

&#x20; - 원본 모델이 바뀌면 반드시 다시 생성할 것

\- 텍스트 인코더: gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot (14.32GB), LTX 2.5 전용

\- 워크플로: LTX 2.5 Director 2.0.original.json (WhatDreamsCost LTX Director 노드 사용)

\- 보조 도구 (현재 E:\\opus\\projects\\vram-extension, tools\\로 옮길 예정):

&#x20; bench.cu, inspect\_ltx.py, repack\_ltx.py, stream\_test.py, stream\_hybrid.py,

&#x20; skeleton\_test.py, bind\_test.py, prof\_test.py



\## 동작 순서

1\. 뼈대 로드: 큰 가중치(약 19GB)는 meta 텐서로 두고 작은 가중치(약 0.9GB)만 실제로 읽음. RSS 약 1.8GB

2\. 첫 샘플링 스텝에서 남은 RAM을 확인해 상주 블록 수를 정함 (약 6GB 여유를 남김)

3\. 나머지 블록: Windows 직접 읽기(캐시 우회, 4스레드) → pinned RAM → 별도 CUDA 스트림 → VRAM 슬롯 3개(링)

4\. 계산 중에 다음 블록을 미리 읽음

5\. av\_model.py의 블록 루프(약 942행)에서 블록마다 int8 텐서 28개를 슬롯에 연결 (TensorWiseINT8Layout)

6\. dma\_done 이벤트를 기다린 뒤에만 계산 시작



\## 실측 (10초, 24fps, 8스텝)

| 조건 | 스텝당 | 전체 |

|---|---|---|

| 기존 KJ 로더 280x320 | 10.82s | 154.84s |

| StrataDisk 동기 280x320 | 8.17s | 140.00s |

| StrataDisk 비동기 280x320 | 약 4.9s (디스크 대기 2.5\~2.9s) | 89.93s |

| StrataDisk 비동기, 1920x1080 상자 (세로 이미지라 실제 해상도는 확인 필요) | 23.4s (대기 0.01s) | 313.62s |

\- 디스크 속도: C NVMe 4.39GB/s (계산과 동시에 읽을 때 3.78), E 1.03, D(T5, USB2 의심) 0.04

\- 하이브리드 단독 테스트: RAM 12GB 상주 시 2.84s/스텝



\## 정상 동작 판정 (로그)

\- `calls 48`, `stale 0`, `ssd blocks` 47\~50 (RAM 상주가 0일 때), 영상이 노이즈가 아니어야 함

\- ssd 읽은 양이 절반(약 9.4GB)이면 타이밍 버그가 다시 생긴 것



\## 해결한 문제와 원인 (같은 실수를 반복하지 말 것)

1\. StrataRing OOM: VRAM 문제가 아님. RAM이 97%까지 차서 pinned slab을 할당하지 못함

2\. ComfyUI 기본 로더가 노드보다 먼저 20GB 전체를 RAM에 올림 → meta 뼈대 로더로 해결

3\. 백그라운드 스레드가 inference\_mode 밖에서 실행돼 슬롯 수정이 차단됨 → worker도 inference\_mode로 실행

4\. 인코더 단계 OOM: 로딩할 때 pinned RAM을 미리 잡아서 생김 → 첫 샘플링 스텝까지 할당을 미룸

5\. 비동기 노이즈 영상: 데이터가 도착하기 전에 계산이 시작됨

&#x20;  (ComfyUI의 async offload 2 streams 경로). 계산 스트림만 기다리던 것을 dma\_done 이벤트 동기화로 수정

&#x20;  - Comfy 모델 컴파일러는 원인이 아니었음 (--disable-comfy-compiler로 확인)



\## 알려진 한계

\- LTX 2.5 전용, 경로가 하드코딩되어 있음

\- 스트리밍 블록에는 LoRA가 적용되지 않음

\- 인코딩이 끝난 gemma(약 14.6GB)가 RAM에 남아 있음 → 저해상도에서 상주 블록이 0이 됨

\- .strm과 원본이 같은 파일인지 검사하지 않음



\## 다음 작업 후보

1\. 인코딩 결과 재사용, 인코딩 직후 gemma 내리기 (저해상도 약 2.8s/스텝 목표, 추정)

2\. 경로와 상주량을 노드 입력으로 빼기, .strm 머리에 원본 해시 기록

3\. selftest.py: 블록 하나를 기본 로더와 StrataDisk로 각각 계산해 결과 비교

4\. 실제 가로 1920x1088 소요 시간 측정



---

## 범용 로더 (generic.py, StrataDisk Universal Loader)
- 노드 이름: "StrataDisk Universal Loader (SSD stream)". 기존 LTX 전용 노드는 그대로 남겨 둠
- model_name은 diffusion_models 목록에서 선택. 경로 하드코딩 없음
- 블록 자동 탐색: 같은 접두어에 번호가 붙은 블록이 8개 이상이고 합계 2GB 이상인 목록
- .strm 캐시 자동 생성: C:\ai_models\strata_cache\<모델명>.strm (+ .json)
  - 원본 크기와 수정 시각이 바뀌면 다시 만듦. 만든 뒤 텐서 24개를 원본과 바이트 비교
- 실측 (LTX 2.5, 280x320, 10초):
  - 첫 실행: 캐시 생성 136초 (17.2GB, verify OK)
  - 4.4초/스텝, 디스크 대기 1.4초, calls 48, stale 0
- Flux 2 Klein 4B fp8: 블록 탐색(single_blocks x20)과 캐시 생성까지만 확인. 이미지 결과는 미검증
- 주의: 드롭다운 기본값이 목록 맨 위 모델이라, 실행 전에 반드시 모델을 확인할 것

## 키프레임(앵커 이미지) 생성기: Qwen Image 2.1
- 워크플로: workflows/anchor_faceswap_qwen21.json
  (ComfyUI 템플릿 "Qwen Image 2.1: 이미지 편집" 기반)
- 모델 (E:\video\ai_models):
  - diffusion_models/qwen_image_2.1_int8_convrot.safetensors (6.76GB)
  - text_encoders/qwen3vl_8b_int8_convrot.safetensors (8.71GB)
  - vae/qwen_image_2.1_vae_bf16.safetensors (0.63GB)
  - 출처: huggingface.co/Comfy-Org/Qwen-Image-2.1
- 라이선스: 연구·평가용. 상업적으로 쓰려면 별도 라이선스 필요
  (상업용 대안: FLUX 3 Image Klein)
- 선택 근거: Artificial Analysis 오픈 웨이트 리더보드 (2026-12 기준)
  T2I 3위 Elo 1045, 편집 3위. 기존 Flux 2 Klein 4B는 T2I Elo 835.
  MiniMax H3-Image와 HunyuanImage 3.0은 라이선스가 한국에서 유효하지 않음

### 실행 설정
- ComfyUI 실행: --disable-comfy-compiler 필수
  (켜 두면 프롬프트를 바꾼 두 번째 실행에서 "aimdo memory compile error" 발생)
- refine_prompt false, steps 25, resolution 1024, seed fixed
- 맨 아래 PE 모델 칸은 refine_prompt가 false면 쓰이지 않음 (아무 파일이나 지정해도 됨)
- 속도: 25스텝 1.24초/스텝, 한 장 약 70~75초 (출력 약 832x1248)

### 사용법 (검증된 세 가지)
| 목적 | image_1 | image_2 | 프롬프트 핵심 |
|---|---|---|---|
| 얼굴만 교체 | 기준 장면 + 마스크 편집기 Paint Pen으로 얼굴에 빨간 표시 | 인물 사진 | "In <image1>, replace the face and hair in the red area with the face and hairstyle of the man in <image2>. Do not add any new person ... No red marks in the result." |
| 같은 장소에서 동작 변경 | 이전 결과 | 인물 사진 | "The woman in <image2> and the woman in <image1> are the same person. Keep her face, hairstyle and identity exactly the same ... New action: ..." |
| 장소와 동작 변경 | 이전 결과 | 인물 사진 | 위와 같은 첫 문장 + "New scene: ..." |

- man/woman을 인물에 맞게 바꿀 것. 성별 단어를 틀리면 인물이 바뀌지 않음
- 이 방식으로 남자 장면이 여자로 바뀌면서 동작 변경까지 한 번에 됨

### 실패 사례와 원인
- 같은 사람 사진 두 장을 넣고 "the man from <image2>"라고 쓰면 두 사람이 나옴
- 인물 사진을 image_1에 두면 사진 두 장이 좌우로 붙어서 나옴 (image_1이 편집 대상이기 때문)
- 상반신 인물 사진을 참조로 넣고 얼굴 교체를 지시하면 사람이 추가됨 → 빨간 표시로 해결
- StrataDisk 연결은 아직 안 함. 이 모델은 VRAM에 거의 들어가서 효과가 작음

