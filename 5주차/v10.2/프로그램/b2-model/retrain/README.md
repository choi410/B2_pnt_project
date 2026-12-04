# v10.2 재학습 순환 (목표 5)

가상 회의록 검수 기록만으로 LoRA 어댑터를 만들고, 자동 비교를 통과할 때만 바꾼다. 한 줄로 되돌린다.

| 단계 | 어디서 | 명령 |
|---|---|---|
| 0. 가상 전용 서버 | A100 | 서비스를 `B2_DATA_ORIGIN=virtual` 로 띄운다. 이후 만든 프로젝트는 data_origin=virtual. 실제 PNT 자료는 이 서버에 넣지 않는다. |
| 1. 검수 | 서비스 화면 | 확인·수정·제외·추가가 review_log 에 쌓인다 (work/v3/review_log.py). |
| 2. 데이터 | A100 | `python build_dataset.py --db <workspace.sqlite3> --service <b2-service> --out data/r1.jsonl --report data/r1.json` |
| 3. 학습 | A100 | `python train_lora.py --data data/r1.jsonl --base <Qwen3.5-9B HF 폴더> --out runs/r1 --holdout-hashes ../../b2-service/work/v3/holdout_hashes.txt` |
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
