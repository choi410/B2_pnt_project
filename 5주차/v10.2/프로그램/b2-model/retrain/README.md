# v10.2 재학습 순환 (목표 5)

가상 회의록 검수 기록만으로 LoRA 어댑터를 만들고, 자동 비교를 통과할 때만 바꾼다. 한 줄로 되돌린다.

| 단계 | 어디서 | 명령 |
|---|---|---|
| 0. 가상 전용 서버 | A100 | 서비스를 `B2_DATA_ORIGIN=virtual` 로 띄운다. 이후 만든 프로젝트는 data_origin=virtual. 실제 PNT 자료는 이 서버에 넣지 않는다. |
| 1. 검수 | 서비스 화면 | 확인·수정·제외·추가가 review_log 에 쌓인다 (work/v3/review_log.py). |
| 1b. 시드 데이터 | 어디서나 | `python seed/make_seed.py --out data/seed_v1.json` → `python seed/seed_dataset.py --seed data/seed_v1.json --service ../../b2-service --out data/seed_v1.jsonl --report data/seed_v1.json.report` → `python seed/check_overlap.py --seed data/seed_v1.json --eval <평가묶음>/easy <평가묶음>/hard/어려운묶음_v1.json ...` (겹치면 종료 코드 1) |
| 2. 데이터 | A100 | `python build_dataset.py --db <workspace.sqlite3> --service <b2-service> --out data/r1.jsonl --report data/r1.json` |
| 3. 학습 | A100 | `python train_lora.py --data data/r1.jsonl data/seed_v1.jsonl --base <Qwen3.5-9B HF 폴더> --out runs/r1 --holdout-hashes ../../b2-service/work/v3/holdout_hashes.txt` |
| 4. 변환 | A100 | `python <llama.cpp>/convert_lora_to_gguf.py --base <HF 폴더> --outfile runs/r1/r1.gguf runs/r1/adapter` |
| 5. 측정 | GPU PC | 평가묶음 `eval_v102.py ... --lora runs/r1/r1.gguf` 로 easy·hard → `score_v102.py --match best` |
| 6. 자동 비교 | 어디서나 | `python gate.py --current 현재_지표.json --candidate r1_지표.json --out runs/r1/gate.json` |
| 7. 등록·교체 | 서비스 PC | `python adapters.py add runs/r1/r1.gguf --id r1 --data data/r1.json --gate runs/r1/gate.json` → `python adapters.py use r1` |
| 되돌리기 | 서비스 PC | `python adapters.py use base` (서비스 재시작) |

지키는 것
- build_dataset.py 는 data_origin=virtual 인 프로젝트, 숨김 평가 30건이 아닌 파일, 검수가 끝난(검토 전 0건) 회의록만 쓴다.
- train_lora.py 는 숨김 평가 해시가 섞이면 학습하지 않는다.
- adapters.py use 는 gate.json 의 passed=true 가 아니면 거부한다(합의 오탐 0, 재현율·정밀도 비악화, 실패 문서 비증가, 처리 시간 +10초 이내).
- 어댑터를 쓰면 launch.py 가 8798 에 어댑터 엔진을 따로 띄운다(원래 엔진 8793 과 섞이지 않음). 분석 캐시 키에 어댑터 이름이 들어가 옛 결과를 재사용하지 않는다.
- 서비스 실행 중 외부 AI API 호출 없음. 학습·추론 모두 로컬.

## 12/5 보완: 첫 어댑터(r0)를 검수 기록 없이 시작하기

검수된 가상 회의록 기록이 아직 0건이라 2단계 데이터가 비어 있다. 그래서 학습 전용 **시드 묶음**을 만들었다.

- `seed/make_seed.py`: 가상 회사 16곳 × 장비 7종의 회의록을 틀로 조합해 만든다(기본 240건, 정답 359개: 요청 133·합의 154·보류 45·철회 27,
  변경 아닌 안건 292개, 변경 없는 회의록 53건). 약점(돌려 말한 합의, 유지·시험 숫자·일정, '…로 부탁드립니다'는 요청)을 많이 넣었다.
  원문에 없는 이전 값은 정답에 적지 않는다(테스트로 확인: 정답 숫자는 모두 근거 줄에 있음).
- `seed/seed_dataset.py`: 회사 양식 Excel 을 만들고 **서비스 등록과 같은 경로**(service.parse_file → server.lines → 조각 → fast_ai.joint_messages)로
  입력을 만든다. 출력 형식은 build_dataset.py 와 같고 meta.origin='seed'.
- `seed/check_overlap.py`: 평가 묶음·숨김 v1·v2 와의 겹침을 숫자로만 본다. 시드 v1(seed 11) 결과: 회사명 겹침 0, 같은 문장 0
  (모든 묶음), 비슷한 문장(5글자 조각 60% 이상)은 헛짚음 개발 묶음과 2개, 나머지 0.
- 한계: 틀 문장 약 45종이라 문장이 단조롭다(발언 1,302개 중 서로 다른 것 약 730개). r0 는 "형식·상태 규칙을 익히는 출발점"으로 보고,
  검수 기록이 쌓이면 `--data 검수.jsonl 시드.jsonl` 로 섞어 r1 을 만든다. 시드만으로 만든 r0 도 gate 를 통과해야 쓴다.

train_lora.py 보완
- `--data` 여러 개. meta.origin 이 virtual·seed 가 아니면 거부(설명에만 있던 검사를 실제로 넣음). build_dataset.py 는 origin='virtual' 을 적는다.
- 학습 입력을 `enable_thinking=False` 로 만든다(서비스 엔진이 `--reasoning off` 라 생각 모드 꺼진 입력과 맞춤).
- Qwen3.5 는 층의 3/4 이 선형 주의(in_proj_qkv·in_proj_z·out_proj)다. 기본 `--targets attn-mlp` 는 전체 주의 층 q/k/v/o + 모든 층 MLP,
  시각 부분 제외. `all-text` 는 선형 주의 투영까지(먼저 GGUF 변환이 되는지 확인할 것).
- `--val-frac 0.1`: 회의록 단위 검증 조각의 손실을 학습 전후로 train_report.json 에 남긴다. `--dry-run`, `--device`, `--dtype`, `--max-steps` 추가.

확인한 것(클라우드, GPU 없음)
- 테스트 6개 통과(기존 3 + 시드 데이터 검사, origin 거부·dry-run, 작은 Qwen3.5 구조 모델 학습).
- 무작위 초기화한 작은 Qwen3.5 구조 모델(층 4개: 선형 주의 3 + 전체 주의 1)로 시드 240건을 CPU 에서 30 단계 학습:
  LoRA 가 q/k/v/o·gate/up/down 에 붙고, 정답 부분만 손실, 검증 손실 7.37 → 6.53, 어댑터 저장까지 실제로 돌았다.

아직 못 한 것
- 9B 실제 학습: A100 접속과 Qwen3.5-9B HF 가중치가 없어 돌리지 않았다(이 환경에서 Hugging Face 접속 차단).
- `convert_lora_to_gguf.py` 로 GGUF 변환 시험: 이 환경에서 실행 권한이 막혀 확인하지 못했다. A100 에서 4단계를 처음 할 때 확인한다.

A100 에서 r0 순서
1. `python seed/make_seed.py --out data/seed_v1.json` 와 `python seed/seed_dataset.py ... --out data/seed_v1.jsonl`
2. `python train_lora.py --data data/seed_v1.jsonl --base <HF 폴더> --out runs/r0 --dry-run` (토큰 길이·origin 확인)
3. `python train_lora.py --data data/seed_v1.jsonl --base <HF 폴더> --out runs/r0 --holdout-hashes ../../b2-service/work/v3/holdout_hashes.txt`
4. GGUF 변환 → 5090 에서 easy·hard·견고성·헛짚음 측정(`eval_v102.py --lora`) → `gate.py --sets easy,hard` (견고성·헛짚음은 같은 방법으로 따로)
5. 통과하면 `adapters.py add ... --id r0` → `use r0`. 숨김 v2 는 마지막에 한 번만.
