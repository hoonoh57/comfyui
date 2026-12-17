# StrataDisk 세션 이어가기 문서 (2026-12-17 기준, SageAttention 측정 반영)

## 0. 새 세션에서 할 일 (최우선)

이전 과제 "30초 영상이 느린 원인 판정"은 끝났다(결과는 0-1). 다음 과제는 8장의 A/B/C 중에서 사용자가 고른다. 추천은 C다.

### 0-1. 판정 결과 (2026-12-17 완료)

- VRAM 넘침이 아니다. 30초 영상 샘플링 3/8 지점 실측(SDPA): 사용률 95%, 전용 6.3/8.0GB, 공유 12.1/15.8GB로, 공유 메모리가 쉴 때와 같았다.
- 원인은 순수 계산 병목이다. 디스크 대기(wait)는 0.01초였고, blocks 시간이 스텝 시간과 거의 같았다.
- SageAttention을 적용해 30초 영상의 스텝당 시간이 32초에서 21.2초로 줄었다(1.51배).
- "30초가 20초보다 4.6배 느리다"는 문제는 기준값 오류였다. 예전 20초 기록 7.15초는 조건을 알 수 없어 무효로 처리한다. 같은 조건(Sage)으로 다시 재면 20초 13.5초, 30초 21.2초로 1.57배다. 토큰 비율이 1.45배이므로 이론 범위(1.45–2.10배) 안에 들어간다.
- 스텝 시간 분해(추정, 측정점 2개로 `a·N + b·N²`를 맞춘 값): 30초 영상은 선형층 약 15.9초 + 셀프 어텐션 약 5.4초, 20초 영상은 선형층 약 10.9초 + 어텐션 약 2.6초다. 이제 주 병목은 선형층이다. Sparse attention으로 줄일 수 있는 시간은 30초 영상 기준 최대 약 25%(추정)다.
- 쉴 때 공유 메모리 약 11–12GB는 pinned RAM 고정분으로 본다. 샘플링 중에도 변하지 않았다.

### 0-2. 원래 판정 기준 (기록용)

| 샘플링 중 값 | 해석 | 다음 조치 |
|---|---|---|
| 전용 약 8.0GB 가득 + 공유가 쉴 때보다 1GB 넘게 증가 | VRAM 넘침 확정 | 어텐션 분할/타일링, 해상도·길이 조정, 상주 VRAM 축소 |
| 전용에 여유 + 공유가 쉴 때 근처 그대로 | 순수 계산량 문제 (이번 결과) | SageAttention(적용 완료), Sparse attention |

## 1. 프로젝트 목표와 현재 평가

- 목표 1 "VRAM 8GB로 불가능한 큰 모델 구동": 절반 성공
  - LTX 2.5 22B(int8, 20GB)를 트랜스포머 RAM 약 2GB로 구동했다. 1080p급 10초와 640x480 30초를 오류 없이 생성했다.
  - RAM 32GB를 넘는 모델은 아직 돌려보지 않았다. 후보는 LTX 2.5 bf16(약 44GB 추정)이다. 화질 이득이 큰 대형 모델을 골라야 의미가 있다.
  - 1080p와 30초가 기존 로더로 정말 불가능한지는 비교하지 않았다.
- 목표 2 "기존 모델을 더 빨리": 저해상도에서만 성공
  - 280x320 10초: 스텝당 10.82초 → 4.4–4.9초, 전체 154.84초 → 89.93초 (SDPA 기준)
  - 고해상도와 긴 영상은 GPU 계산이 병목이라 StrataDisk로는 이득이 없다(디스크 대기 0.01초). 이 구간은 SageAttention으로 가속했다.
- 작업 원칙(사용자): 저해상도로 초안을 빠르게 여러 번 만들고, 성공한 설정과 시드를 고정해 둔 뒤 필요할 때 고품질로 재생성한다. 안내는 한 단계씩 한다.

## 2. 하드웨어 실측 (bench.cu)

- RTX 4070 Laptop 8GB (SM 8.9), RAM 32GB DDR5
- 디스크 읽기: C: NVMe 약 4.3GB/s / E: USB 약 1.03GB/s / D: USB 0.04GB/s(사용 불가)
- PCIe RAM→VRAM: pinned 12.75GB/s, pageable 9.0GB/s
- 텐서코어: FP16(FP32 누산) 약 46, FP16(FP16 누산) 약 65, FP8 약 85 TFLOPS
- 연산과 SSD 스트리밍을 동시에 해도 연산 98%가 유지된다.
- 어텐션 단독 벤치(`E:\video\comfyui\sage_test.py`, bf16, 32헤드×128):
  - N=18300: SDPA 0.202초, Sage 0.052초(3.86배), cos 0.9992
  - N=27300: SDPA 0.449초, Sage 0.114초(3.95배), cos 0.9992
  - 시퀀스가 길어져도 SDPA가 느린 경로로 바뀌지 않았다(시간 비율 2.22배, 이론 2.25배).
- bench.cu 위치: `E:\opus\projects\vram-extension`

## 3. 소프트웨어 환경

- ComfyUI portable: `E:\video\comfyui` (v0.48.0, commit 96489a7)
- PyTorch 2.14.1+cu130, Python 3.13.14(python_embeded), CUDA Toolkit 13.5
- SageAttention 2.2.0+cu130torch2.10.0andhigher.post6, Triton 3.8.0.post29 (flash_attn 없음)
- 실행 명령(필수 옵션 포함):

  ```powershell
  cd E:\video\comfyui
  .\python_embeded\python.exe -s ComfyUI\main.py --windows-standalone-build --disable-comfy-compiler --use-sage-attention
  ```

  - 컴파일러를 켜면 "aimdo memory compile error"가 발생한다.
  - 시작 로그에 `Using sage attention`이 나오는지 확인한다.
  - 워크플로에서 KJNodes Patch Sage Attention 같은 노드를 함께 쓰지 않는다.
- 커스텀 노드: ComfyUI-StrataDisk(우리 것), ComfyUI-StrataRing, WhatDreamsCost-ComfyUI(LTX Director), KJNodes, LTXVideo, VideoHelperSuite, rgthree
- 저장소: https://github.com/hoonoh57/comfyui-stratadisk (`__init__.py`, `generic.py`, `HANDOFF.md`, `workflows/`, `SESSION_NEXT.md`)

## 4. StrataDisk 노드

- 원리: safetensors를 블록 단위로 재배열한 .strm 파일(4KB 정렬, 실행 순서)을 만들고, 매 스텝 SSD → pinned RAM → VRAM으로 블록을 미리 읽어 스트리밍한다. RAM 여유에 맞춰 일부 블록은 RAM에 상주시킨다(RAM 여유 6GB 유지).
- 노드 1: StrataDisk LTX Loader(`__init__.py`). LTX 전용이며 `C:\ai_models\ltx25_stream.strm`을 쓴다.
- 노드 2: StrataDisk Universal Loader(`generic.py`)
  - 블록 자동 탐색: 같은 이름의 번호 블록이 8개 이상이고 합계가 2GB 이상인 것을 찾는다.
  - 캐시: `C:\ai_models\strata_cache\<모델명>.strm`(+.json). 원본이 수정되면 다시 만들고, 텐서 24개를 원본과 바이트 단위로 비교해 검증한다.
  - LTX 2.5에서 검증 완료(첫 실행 캐시 생성 136초). Flux 2 Klein은 블록 탐색만 확인했고 이미지는 검증하지 않았다.
- 해결한 버그 이력: 비동기 선읽기 노이즈(오프로드 스트림 동기화 문제, dma_done 이벤트 synchronize로 해결), inference_mode 스레드 오류, 시작 시 pinned RAM 선점으로 인한 OOM(첫 스텝까지 확보를 늦춰 해결)
- 미지원: LoRA, gemma/VAE 스트리밍
- 로그 정상 기준: calls 48, stale 0, wait가 0에 가까움
- 주의: 로그의 `step N` 카운터는 실행이 바뀌어도 초기화되지 않고 누적된다. 이전 실행의 마지막 step 줄이 다음 실행의 0/8 줄 뒤에 늦게 찍힐 수 있다.
- 토큰 수: `Lq = (latent 프레임 + 가이드 이미지 수) × 300` (640x480 기준, 프레임당 20×15)
  - 실측 예: 20초 영상은 (61+6)×300 = 20100, 30초 영상은 (91+6)×300 = 29100

## 5. 모델 위치

- LTX 2.5: `C:\ai_models\diffusion_models\ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors`(20.03GB), `text_encoders\gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot`(14.32GB), `vae\ltx-2.5-video-vae-bf16` / `audio-vae-bf16`
- 그 외 모델: `E:\video\ai_models\` (diffusion_models, text_encoders, vae, loras ...)
- 키프레임(Qwen Image 2.1): `E:\video\ai_models\` 아래 qwen_image_2.1_int8_convrot(6.76GB), qwen3vl_8b_int8_convrot(8.71GB), qwen_image_2.1_vae_bf16(0.63GB)

## 6. 측정 기록 (LTX 2.5, LTX Director 워크플로, 8스텝)

| 조건 | 어텐션 | 스텝당 | 샘플링 | 전체 | 비고 |
|---|---|---|---|---|---|
| 280x320 10초, 기존 KJ 로더 | SDPA | 10.82초 | | 154.84초 | RAM 97% |
| 280x320 10초, StrataDisk | SDPA | 4.4–4.9초 | | 89.93초 | |
| 1080 상자 10초 | SDPA | 약 23초 | | 313.6초 | 계산 병목 |
| 640x480 20초 (예전 기록) | SDPA | 7.15초 | 57초 | | 무효(조건 불명). VAE 시간 크기 4096에서 멈춰 64로 변경 |
| 640x480 20초 (재측정) | Sage | 13.24–13.45초 | 108초 | 244.24초 | Lq 20100, ssd blocks 28(10.06GB) |
| 640x480 30초 (1차) | SDPA | 약 32–35초 | 4분27초 | 430.17초 | wait 0.01, ssd blocks 26(9.34GB), RAM 85%(여유 4.7GB) |
| 640x480 30초 (2차) | SDPA | 31.97–32.56초 | 4분16초 | 374.62초 | 3/8 지점: GPU 95%, 전용 6.3GB, 공유 12.1GB |
| 640x480 30초 (3차) | Sage | 20.88–21.36초 | 2분50초 | 359.14초 | Lq 29100, RAM 상주 20/48, ssd 28(10.06GB), GPU 91–94%, 전용 5.5GB, 최고 76°C에서도 감속 없음 |

- 예전 메모 "스텝 21부터 발열로 추정되는 감속"은 누적 step 카운터를 잘못 읽은 것이다. 실제로는 8스텝 내내 시간이 일정했다.
- 샘플링 외 시간(계산값): 20초 영상 약 136초, 30초 영상 약 189초. 텍스트 인코더(14.6GB) 로드·인코딩과 VAE 디코딩이 포함된다. 항목별 시간은 아직 재지 않았다.
- 쉴 때 GPU 상태: 전용 4.2–4.3/8.0GB, 공유 11.2–12.1/15.8GB, 사용률 3–8%
- 30초 영상 관찰: 가이드 이미지가 약 20초 지점에서 끝나서 20–30초 구간에는 가이드가 없다. 16.5–20초 이미지(ComfyUI_00004)가 애니메이션풍이라 화풍이 섞였다. Qwen 실사 키프레임으로 바꾸는 것을 권장한다. Sage 적용 결과물에서는 깨짐이 보이지 않았다(0:11 프레임 확인).

## 7. 키프레임 생성기 (Qwen Image 2.1)

- 워크플로: `workflows/anchor_faceswap_qwen21.json`
- 설정: refine_prompt false, 25스텝, resolution 1024, seed fixed, 장당 약 70–75초
- 핵심 프롬프트 패턴: `The [man/woman] in <image2> and the [man/woman] in <image1> are the same person. Keep face, hairstyle and identity exactly the same ...` 뒤에 장소와 행동을 지시한다. image_1 = 편집 대상 장면, image_2 = 인물 참조
- 라이선스: 연구·평가용이다. 상업용으로는 FLUX 3 Image Klein이 대안이다.

## 8. 이후 선택지

- A. Sparse attention: 30초 영상 기준 최대 약 25% 단축(추정)이고 난이도가 높다. SageAttention은 적용을 마쳤다.
- B. RAM 32GB를 넘는 모델을 StrataDisk로 구동해 목표 1을 증명
- C. (추천) 샘플링 외 시간 분석과, 인코딩 후 gemma(14.6GB)를 RAM에서 내리기: 저해상도 초안에서는 이 부분이 전체 시간의 절반 이상이다. 예상은 스텝당 4.9초 → 약 2.8초(추정, SDPA 시절 값)이며, Sage를 켠 상태로 다시 측정해야 한다.
