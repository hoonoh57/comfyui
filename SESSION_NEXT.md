\# StrataDisk 세션 이어가기 문서 (2026-12-17 기준)



\## 0. 새 세션에서 할 일 (최우선)

30초 영상의 스텝당 시간이 33초로 비정상적으로 큰 원인이 "VRAM 넘침(공유 GPU 메모리 사용)"인지 확인한다.

\- 절차: 30초 워크플로를 같은 설정으로 다시 실행 → 진행률 3/8쯤에서 작업 관리자 → 성능 → GPU 1(NVIDIA) 캡처

\- 캡처에 보여야 할 값: 사용률(높아야 함), 전용 GPU 메모리, 공유 GPU 메모리

\- 판정:

&#x20; | 샘플링 중 값 | 해석 | 다음 조치 |

&#x20; |---|---|---|

&#x20; | 전용 약 8.0GB 가득 + 공유가 쉴 때(12.1GB)보다 1GB 넘게 증가 | VRAM 넘침 확정 | 어텐션 분할/타일링, 해상도·길이 조정, 상주 VRAM 축소 |

&#x20; | 전용에 여유 + 공유가 12.1GB 근처 그대로 | 순수 계산량(어텐션) 문제 | SageAttention, Sparse attention 적용 |

\- 참고: 쉴 때 공유 12.1GB는 CUDA pinned RAM(gemma 인코더, StrataDisk 상주 블록과 버퍼)이 공유 메모리로 잡힌 것일 수 있다(미검증). 그래서 반드시 샘플링 중 값과 비교한다.



\## 1. 프로젝트 목표와 현재 평가

\- 목표 1 "VRAM 8GB로 불가능한 큰 모델 구동": 절반 성공

&#x20; - LTX 2.5 22B(int8, 20GB)를 트랜스포머 RAM 약 2GB로 구동했다. 1080p급 10초와 640x480 30초를 오류 없이 생성했다.

&#x20; - 아직 RAM 32GB를 넘는 모델은 돌려보지 않았다. 후보: LTX 2.5 bf16(약 44GB 추정). 화질 이득이 큰 대형 모델을 골라야 의미가 있다.

&#x20; - 1080p와 30초가 기존 로더로 정말 불가능한지는 비교하지 않았다.

\- 목표 2 "기존 모델을 더 빨리": 저해상도에서만 성공

&#x20; - 280x320 10초: 스텝당 10.82초 → 4.4\~4.9초, 전체 154.84초 → 89.93초

&#x20; - 고해상도와 긴 영상은 GPU 계산이 병목이라 StrataDisk로는 이득이 없다(디스크 대기 0.01초).

\- 작업 원칙(사용자): 저해상도로 초안을 빠르게 여러 번 만들고, 성공한 설정과 시드를 고정해 둔 뒤 필요할 때 고품질로 재생성한다. 안내는 한 단계씩 한다.



\## 2. 하드웨어 실측 (bench.cu)

\- RTX 4070 Laptop 8GB (SM 8.9), RAM 32GB DDR5

\- 디스크 읽기: C: NVMe 약 4.3GB/s / E: USB 약 1.03GB/s / D: USB 0.04GB/s(사용 불가)

\- PCIe RAM→VRAM: pinned 12.75GB/s, pageable 9.0GB/s

\- 텐서코어: FP16(FP32 누산) 약 46, FP16(FP16 누산) 약 65, FP8 약 85 TFLOPS

\- 연산과 SSD 스트리밍을 동시에 해도 연산 98%가 유지된다.

\- bench.cu 위치: E:\\opus\\projects\\vram-extension



\## 3. 소프트웨어 환경

\- ComfyUI portable: E:\\video\\comfyui (v0.48.0, commit 96489a7)

\- PyTorch 2.14.1+cu130, Python 3.13.14(python\_embeded), CUDA Toolkit 13.5

\- 실행 명령(필수 옵션 포함):

&#x20; `cd E:\\video\\comfyui` → `.\\python\_embeded\\python.exe -s ComfyUI\\main.py --windows-standalone-build --disable-comfy-compiler`

&#x20; (컴파일러를 켜면 "aimdo memory compile error"가 발생한다)

\- 커스텀 노드: ComfyUI-StrataDisk(우리 것), ComfyUI-StrataRing, WhatDreamsCost-ComfyUI(LTX Director), KJNodes, LTXVideo, VideoHelperSuite, rgthree

\- 저장소: https://github.com/hoonoh57/comfyui-stratadisk (\_\_init\_\_.py, generic.py, HANDOFF.md, workflows/, SESSION\_NEXT.md)



\## 4. StrataDisk 노드

\- 원리: safetensors를 블록 단위로 재배열한 .strm 파일(4KB 정렬, 실행 순서)을 만들고, 매 스텝 SSD → pinned RAM → VRAM으로 블록을 선읽기해 스트리밍한다. RAM 여유에 맞춰 일부 블록은 RAM에 상주시킨다(RAM 6GB 여유 유지).

\- 노드 1: StrataDisk LTX Loader(\_\_init\_\_.py), LTX 전용, C:\\ai\_models\\ltx25\_stream.strm 사용

\- 노드 2: StrataDisk Universal Loader(generic.py)

&#x20; - 블록 자동 탐색(같은 이름의 번호 블록 8개 이상, 합계 2GB 이상)

&#x20; - 캐시: C:\\ai\_models\\strata\_cache\\<모델명>.strm(+.json). 원본 수정 시 재생성하고, 텐서 24개를 원본과 바이트 비교로 검증한다.

&#x20; - LTX 2.5에서 검증 완료(첫 실행 캐시 생성 136초). Flux 2 Klein은 블록 탐색만 확인했고 이미지는 검증하지 않았다.

\- 해결한 버그 이력: 비동기 선읽기 노이즈(오프로드 스트림 동기화 문제, dma\_done 이벤트 synchronize로 해결), inference\_mode 스레드 오류, 시작 시 pinned RAM 선점으로 인한 OOM(첫 스텝까지 확보를 늦춰 해결)

\- 미지원: LoRA, gemma/VAE 스트리밍

\- 로그 정상 기준: calls 48, stale 0, wait가 0에 가까움



\## 5. 모델 위치

\- LTX 2.5: C:\\ai\_models\\diffusion\_models\\ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors(20.03GB), text\_encoders\\gemma4-12b-with-proj-ltx-2.5-comfy-int8-convrot(14.32GB), vae\\ltx-2.5-video-vae-bf16 / audio-vae-bf16

\- 그 외 모델: E:\\video\\ai\_models\\(diffusion\_models, text\_encoders, vae, loras ...)

\- 키프레임(Qwen Image 2.1): E:\\video\\ai\_models\\ 아래 qwen\_image\_2.1\_int8\_convrot(6.76GB), qwen3vl\_8b\_int8\_convrot(8.71GB), qwen\_image\_2.1\_vae\_bf16(0.63GB)



\## 6. 측정 기록 (LTX 2.5, LTX Director 워크플로, 8스텝)

| 조건 | 스텝당 | 전체 | 비고 |

|---|---|---|---|

| 280x320 10초, 기존 KJ 로더 | 10.82초 | 154.84초 | RAM 97% |

| 280x320 10초, StrataDisk | 4.4\~4.9초 | 89.93초 | |

| 1080 상자 10초 | 약 23초 | 313.6초 | 계산 병목 |

| 640x480 20초 | 7.15초 | 샘플링 57초 | VAE 시간 크기 4096에서 멈춤 → 64로 변경 |

| 640x480 30초 | 약 32\~35초 | 430.17초 | 샘플링 4분27초, wait 0.01, ssd blocks 26(9.34GB), RAM 85%(여유 4.7GB), 스텝 21부터 발열로 추정되는 감속 |

\- 30초가 20초 대비 스텝당 4.6배 느리다. 이론상 어텐션은 약 2.25배만 늘어야 한다 → 원인 확인이 0번 과제다.

\- 쉴 때 GPU 상태: 전용 4.3/8.0GB, 공유 12.1/15.8GB, 사용률 3%

\- 30초 영상 관찰: 가이드 이미지가 약 20초에서 끝나서 20\~30초 구간은 가이드가 없다. 16.5\~20초 이미지(ComfyUI\_00004)가 애니메이션풍이라 화풍이 섞였다 → Qwen 실사 키프레임으로 교체 권장.



\## 7. 키프레임 생성기 (Qwen Image 2.1)

\- 워크플로: workflows/anchor\_faceswap\_qwen21.json

\- 설정: refine\_prompt false, 25스텝, resolution 1024, seed fixed, 장당 약 70\~75초

\- 핵심 프롬프트 패턴: "The \[man/woman] in <image2> and the \[man/woman] in <image1> are the same person. Keep face, hairstyle and identity exactly the same ..." 뒤에 장소와 행동을 지시한다. image\_1 = 편집 대상 장면, image\_2 = 인물 참조

\- 라이선스: 연구·평가용. 상업용으로는 FLUX 3 Image Klein이 대안이다.



\## 8. 이후 선택지

\- A. 원인 확정 후 고해상도·긴 영상 계산 가속(SageAttention, Sparse attention)

\- B. RAM 32GB를 넘는 모델을 StrataDisk로 구동해 목표 1을 증명

\- C. 인코딩 후 gemma(14.6GB)를 RAM에서 내려 저해상도 초안 가속(스텝당 4.9초 → 약 2.8초 추정)



