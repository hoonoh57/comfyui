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



