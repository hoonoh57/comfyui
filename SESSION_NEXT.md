# StrataDisk 세션 이어가기 문서 (2026-12-17 기준, SageAttention 측정 반영)

## 0. 새 세션에서 할 일 (최우선)

원인 판정(0-1), C안 1차 분석(9장), 1024x768 슬롯 시험(10장)을 마쳤다. 지금 진행 중인 작업은 11장(RelayVSR x4 업스케일 분할 실행)이다. 11-5부터 이어 간다.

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
- C. (진행 중, 9장 참고) 샘플링 외 시간 분석과, 인코딩 후 gemma(14.6GB)를 RAM에서 내리기: 저해상도 초안에서는 이 부분이 전체 시간의 절반 이상이다. 예상은 스텝당 4.9초 → 약 2.8초(추정, SDPA 시절 값)이며, Sage를 켠 상태로 다시 측정해야 한다.

## 9. C안 1차 분석 결과 (2026-12-17, 장중 자동매매 동시 실행 조건)

### 9-1. 저해상도 실제 조건
- 워크플로 실제 해상도는 256x320이다(280x320 아님). latent 31프레임, 프레임당 80토큰, 가이드 3장, Lq = (31+3)×80 = 2720.
- 일반식: Lq = (latent 프레임 + 가이드 수) × (W/32) × (H/32)
- gemma와 VAE는 `E:\video\ai_models\` (USB, 약 1GB/s)에서 읽는다. 5장의 C: 경로가 아니다.

### 9-2. 실행 시간 분해 (로그 시각 차이로 계산, 256x320, Sage, slots=3)
| 구간 | 1회차 | 2회차(시드만 변경) |
|---|---|---|
| 모델 준비 + 텍스트 인코딩 | 약 41.7초 (인코딩 약 22초) | 약 1.4초 (인코딩 캐시 사용) |
| 샘플링 | 약 44.4초 | 약 37.5초 |
| VAE 디코딩·저장 | 약 13.5초 | 약 12.2초 |
| 전체 | 103.38초 | 51.13초 |

### 9-3. RAM 조사
- `/free`(unload_models, free_memory)와 `--cache-none` 모두 python Private 약 19GB를 풀지 못했다.
- python의 pinned(공유 GPU 메모리) 8.53GB는 거의 StrataDisk 상주 블록과 버퍼다. ComfyUI의 "pinned memory 12953"은 상한이고 실제 점유가 아니다.
- pinned 외 python 메모리 약 10GB의 정체는 아직 확인하지 않았다(gemma staged, 힙 미반환 등 후보).

### 9-4. 스텝 병목 분석
- slots=3에서 상주 블록 0/22/25개 → 스텝 4.75/4.57/4.49초. 상주 수와 거의 관계가 없었다.
- 진단 로그로 나눈 결과: SSD 읽기는 시간이 남는데도 ready_wait가 약 1.08초였다. 원인은 선읽기 범위(2블록)가 좁은 것이었다.
- GPU_WAIT(CPU synchronize 대신 cur.wait_event) 시험: 영상이 노이즈로 깨지고 속도 이득도 없었다. 코드에서 삭제했고 다시 시도하지 않는다.
- VRAM 슬롯 수 시험 (상주 22개, 안정 구간 스텝):

| 슬롯 | 안정 스텝 | wait | 비고 |
|---|---|---|---|
| 3 | 4.55초 | 약 1.86초 | 이전 기본값 |
| 4 | 3.45–3.55초 | 약 0.3초 | 새 기본값(커밋함), 두 번 재현, 영상 정상 |
| 6 | 3.24초 | 0.00초 | step 1이 92초, 전체 184초, 사용 가능 RAM 1.7GB. 채택하지 않음 |

- 슬롯 수는 블록 수(48)의 약수여야 한다(assert). 환경변수는 `STRATADISK_SLOTS`.
- slots=4에서는 SSD가 스텝 시간의 약 74%를 읽고 있다. 따라서 상주 블록 수가 다시 스텝 시간에 영향을 준다. "저해상도에서 ram_cache_gb 0 권장"은 철회한다.

### 9-5. 알려진 문제
- pinned 누수: `host_buf()`가 `_keep`에 계속 쌓기만 한다. 로더가 다시 실행되면(노드 설정 변경, --cache-none) pinned 약 8GB가 추가로 잡힌다. 지금은 로더 설정을 바꾸면 ComfyUI를 다시 켜야 한다.
- 초반 1~2스텝이 실행마다 크게 흔들린다(5초에서 11초). wait는 작으므로 메모리 압박에 따른 페이징으로 추정하지만 확인하지 않았다.
- `step N` 로그는 다음 스텝 시작 때 찍히므로 마지막 스텝 줄은 다음 실행에서 나온다.
- 장중에 자동매매와 함께 돌리면 사용 가능 RAM이 1.7–3.4GB까지 떨어진다. 무거운 측정은 장 마감(15:30) 뒤에 한다.

### 9-6. 다음 순서
1. (완료, 9-7) 640x480 30초 slots=4 확인: 손해 없음. 고해상도는 ram_cache_gb 0 권장
2. gemma와 VAE를 E: USB에서 C: NVMe로 옮기고 1회차 인코딩 시간을 다시 측정 (기준: 약 22초)
3. `_keep` 누수 수정 (StrataDisk 엔진이 사라질 때 pinned 해제)
4. 초반 스텝이 흔들리는 원인 측정 (페이징 카운터)

### 9-7. 640x480 30초 slots=4 확인과 ram_cache_gb 비교 (2026-12-17 12시대, 장중 자동매매 동시 실행)

| 항목 | ram_cache_gb 8 | ram_cache_gb 0 |
|---|---|---|
| 상주 블록 | 12/48 (4.31GB) | 0/48 |
| 안정 스텝 (2~7) | 20.75–20.94초 | 21.00–21.27초 |
| wait / ready_wait | 0.01 / 0.00초 | 0.01 / 0.00초 |
| ssd_read (스텝당) | 3.65–3.76초 (12.94GB) | 4.87–4.88초 (17.25GB) |
| 샘플링 / 전체 | 2:49 / 325.95초 | 2:51 / 321.97초 |
| 샘플링 중 RAM | 25.6GB (81%) | 21.5GB (68%) |
| 인코딩 구간 RAM 피크 | 30.2GB (96%) | 29.2GB (92%) |
| 디코딩 구간 RAM | 31.0GB (98%) | 22.9GB (72%) |

- slots=4는 고해상도에서 손해가 없다 (Sage slots=3 기준 20.88–21.36초/스텝). 기본값 4 확정.
- 고해상도는 GPU 계산 병목이라 48블록을 전부 SSD에서 읽어도(4.9초) 계산(21초) 안에 숨겨진다. ram_cache_gb 0이면 스텝이 약 0.25초(1.2%) 느려지는 대신 RAM 약 4GB가 남는다.
- 권장 규칙: 48블록 전체 읽기 시간(약 4.9초)이 스텝 계산 시간보다 짧으면 ram_cache_gb 0, 길면 8. 256x320(스텝 약 3.5초)은 8, 640x480 이상은 0.
- 피크 RAM 값은 각 1회 측정이고 자동매매 사용량 변동이 섞여 있다. 남은 피크는 인코딩 구간(92%, E: USB 64%, GPU 7%)이므로 9-6의 2번(gemma와 VAE를 C:로 이동)으로 다룬다.
- 로그: E:\video\comfyui\logs\2026-12-17\timing_log_hires4.txt, timing_log_hires_ram0.txt

## 10. 1024x768 20초 시험 (2026-12-17 오후)

### 10-1. 조건
- LTX Director 워크플로, 1024x768, 20초(latent 61프레임), 가이드 6장, 프레임당 768토큰, Lq = (61+6)x768 = 51,456, ram_cache_gb 0, Sage
- 이론 스텝 시간은 약 45초(추정)이고, 첫 스텝 실측 43.96초와 맞았다.

### 10-2. 슬롯 수 비교 (실측)
| 실행 | 슬롯 | 스텝 시간 | 전체 | 비고 |
|---|---|---|---|---|
| 15:56 | 4 | 43.96 / 89.13 / 61.68 / 51.39 / 288.21 / 56.15 / 57.02초 | 916초 (샘플링 753초) | wait 0.01초, 전용 VRAM 7.5-7.6/8.0GB |
| 재시작 후 | 4 | step2 306초, step3 134초 | 중단 | 공유 메모리 4.7GB |
| 16:26 | 2 | 약 38-39초로 균일 | 591.91초 (샘플링 6분 9초) | 첫 스텝 44.45초, wait 6.41초 |
| 이후 3회 | 2 | 44.79-45.28초로 안정 | 598.71초 / 502.45초 | 공유 메모리 3.8GB |

- 판정: 1024x768 이상에서 slots=4를 쓰면 VRAM이 넘쳐 공유 메모리로 전환되고, 스텝 시간이 크게 튄다(추정, sysmem fallback). slots=2는 wait가 생기지만 안정적이다.
- "오래 켜 둔 상태가 원인" 가설은 기각했다. 재시작 직후에도 slots=4는 튀었다.
- slots=2 스텝 시간이 실행마다 38-39초와 44-46초로 달랐는데, 원인은 확인하지 않았다(자동매매 동시 실행 여부 등).
- 슬롯을 줄여도 전용 VRAM은 7.5GB에 가까웠다. VRAM의 주 사용처는 해상도에 비례하는 중간값(활성값)이다. 모델 크기의 벽은 넘었지만 활성값의 벽은 남아 있다.

### 10-3. 실행 규칙 (확정)
- 256x320, 640x480: `E:\video\comfyui\run_stratadisk.bat` (slots=4 기본)
- 1024x768 이상: `E:\video\comfyui\run_stratadisk_hires.bat` (STRATADISK_SLOTS=2)
- 두 bat 모두 `--windows-standalone-build --disable-comfy-compiler --use-sage-attention`, PYTHONIOENCODING=utf-8을 포함한다.
- 로그 폴더: `E:\video\comfyui\logs\2026-12-17\`

### 10-4. VAE 디코딩 (타일)
- 타일 256: 디코딩과 저장에 약 200초(추정), GPU 8%, VRAM 3.9/8.0GB
- 타일 512: 약 130초(추정, 35% 감소), 영상 정상. 타일 512를 채택했다.

### 10-5. 남은 후보 (시험 안 함)
- FFN 분할 실행: KJNodes `LTXV Chunk FeedForward` 노드가 이미 있다(실험적, 출력이 바뀔 수 있음). 1024x768에서 VRAM 피크를 줄여 slots=4를 다시 쓸 수 있는지 시험할 수 있다.

## 11. RelayVSR x4 영상 업스케일 (진행 중)

### 11-1. 설정
- 워크플로 탭: utility_relayvsr_video_x4_upscale
- 모델: `C:\ai_models\diffusion_models\relayvsr_x4_int8_convrot.safetensors`, `C:\ai_models\vae\relayvsr_flash_vae_x4_fp32.safetensors`
- `E:\video\comfyui\ComfyUI\extra_model_paths.yaml` 끝에 `stratadisk_c:` / `base_path: C:/ai_models/` 섹션을 추가해서 모델 찾지 못하는 에러를 해결했다(백업 있음).
- 노드 설정: steps 1, cfg 1.0, euler, simple, 나머지 auto
- StrataDisk가 아니라 ComfyUI 기본 Dynamic VRAM으로 돈다(4919MB Staged, Flash VAE 118MB).
- 연결 순서: 비디오 불러오기 -> 비디오 슬라이스 -> RelayVSR Video Upscaler -> 비디오 저장. 슬라이스를 거치지 않으면 영상 전체가 들어간다.

### 11-2. 영상 전체 실행 (실패, 취소)
- 입력 LTX 2.5 Director_00042-audio.mp4(해상도는 확인 안 함), 슬라이스 미연결
- 9/510블록에 3분 31초, 블록당 7-57초로 흔들렸다. 예상 남은 시간 3시간 15분이어서 취소했다.

### 11-3. 1초 시험 (성공)
- 입력 LTX 2.5 Director_00001-audio.mp4, 928x1376(세로) -> 출력 3712x5504, 24fps
- 본계산 30블록 5.5초(5.42 block/s), Flash 디코딩 24프레임 14초(1.62 frame/s), 전체 44.70초
- 블록당 0.18초로, 영상 전체 실행(23.4초)보다 약 130배 빠르다. 영상 전체를 한 번에 넣으면 메모리가 넘친다(추정). 워크플로 안의 메모도 "OOM이면 입력을 잘라 여러 번에 나눠 돌려라"라고 적혀 있다.
- 계산: 출력 1프레임 float32 약 245MB, 1초(24프레임) 약 5.9GB, 20초(480프레임) 약 117GB로 RAM 32GB를 크게 넘는다.

### 11-4. 예상 (추정)
- 1초 단위로 나누면 1초당 약 20초 + 고정비용, 20초 영상이면 약 10-15분
- 입력을 절반(464x688)으로 줄이면 출력 1856x2752, 계산량은 약 1/4(시험 안 함)
- 3712x5504는 4K의 약 2.5배라 일반 모니터에서는 축소해서 보게 된다.

### 11-5. 다음 순서
1. 슬라이스 지속 시간 2.000으로 실행 -> RelayVSR 100% 줄, Flash decode 줄, Prompt executed 줄, 작업 관리자 메모리 캡처. 기준: 65초 안팎이면 2초 단위 확정, 크게 늘면 1초 단위
2. 분할 크기가 정해지면 시작 시간을 옮겨 가며 전체 구간을 처리하는 방법 결정(수동 반복 또는 분할/이어 붙이기 노드)
3. 필요하면 입력 절반 크기(x2 상당 결과) 방안과 시간과 화질 비교