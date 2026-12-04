"""A100 서버에서 LoRA 재학습. 가상 회의록 검수 기록으로 만든 데이터(build_dataset.py)만 쓴다.

  python train_lora.py --data 데이터.jsonl --base <Qwen3.5-9B HF 폴더> --out runs/r1 [--epochs 2]

- 정답(assistant) 부분에만 손실을 준다. system·user(회의록 원문) 토큰은 학습하지 않는다.
- 끝나면 runs/r1/adapter (PEFT 형식)와 train_report.json(데이터 해시, 설정, 손실)을 남긴다.
- GGUF 변환(llama.cpp):  python convert_lora_to_gguf.py --base <HF 폴더> --outfile runs/r1/adapter.gguf runs/r1/adapter
- 서비스에 붙이기 전에 gate.py 로 현재 모델과 비교해 통과해야 한다(adapters.py use 가 확인한다).
필요: torch, transformers, peft (requirements-retrain.txt). 실제 PNT 자료가 섞인 데이터는 거부한다(meta 확인).
"""
import argparse
import hashlib
import json
import math
import random
from pathlib import Path


def load(path):
    rows = [json.loads(l) for l in Path(path).read_text(encoding='utf-8').splitlines() if l.strip()]
    for r in rows:
        roles = [m['role'] for m in r['messages']]
        if roles != ['system', 'user', 'assistant']:
            raise SystemExit('대화 형식이 아닙니다: ' + str(roles))
    return rows


def encode(tok, row, limit):
    prompt = tok.apply_chat_template(row['messages'][:2], tokenize=False, add_generation_prompt=True)
    answer = row['messages'][2]['content'] + (tok.eos_token or '')
    p = tok(prompt, add_special_tokens=False)['input_ids']
    a = tok(answer, add_special_tokens=False)['input_ids']
    if len(p) + len(a) > limit:
        return None
    return {'input_ids': p + a, 'labels': [-100] * len(p) + a}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', required=True)
    ap.add_argument('--base', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--epochs', type=float, default=2)
    ap.add_argument('--lr', type=float, default=1e-4)
    ap.add_argument('--rank', type=int, default=16)
    ap.add_argument('--alpha', type=int, default=32)
    ap.add_argument('--max-tokens', type=int, default=12000)
    ap.add_argument('--accum', type=int, default=8)
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--holdout-hashes', help='숨김 평가 해시 목록(있으면 한 번 더 걸러 거부)')
    a = ap.parse_args()

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from peft import LoraConfig, get_peft_model

    random.seed(a.seed); torch.manual_seed(a.seed)
    rows = load(a.data)
    if a.holdout_hashes:
        bad = {x.strip().lower() for x in Path(a.holdout_hashes).read_text(encoding='utf-8').split() if len(x.strip()) == 64}
        hit = [r['meta'].get('file_sha256') for r in rows if (r['meta'].get('file_sha256') or '').lower() in bad]
        if hit:
            raise SystemExit(f'숨김 평가 회의록이 섞여 있습니다: {len(hit)}건. 학습하지 않습니다.')
    tok = AutoTokenizer.from_pretrained(a.base)
    data = [x for x in (encode(tok, r, a.max_tokens) for r in rows) if x]
    model = AutoModelForCausalLM.from_pretrained(a.base, torch_dtype=torch.bfloat16, device_map='cuda')
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=a.alpha, lora_dropout=0.05, task_type='CAUSAL_LM',
                                             target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']))
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=a.lr, weight_decay=0.0)
    steps = math.ceil(len(data) * a.epochs / a.accum)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / max(1, steps // 10)) * max(0.0, 1 - s / max(1, steps)))
    model.train()
    losses, seen, step = [], 0, 0
    order = []
    while len(order) < len(data) * a.epochs:
        order.extend(random.sample(range(len(data)), len(data)))
    order = order[:int(len(data) * a.epochs)]
    for i, k in enumerate(order, 1):
        x = data[k]
        ids = torch.tensor([x['input_ids']], device='cuda')
        labels = torch.tensor([x['labels']], device='cuda')
        loss = model(input_ids=ids, labels=labels).loss / a.accum
        loss.backward()
        losses.append(float(loss) * a.accum)
        if i % a.accum == 0 or i == len(order):
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); sched.step(); opt.zero_grad(); step += 1
            print(f'step {step}/{steps} loss {sum(losses[-a.accum:]) / len(losses[-a.accum:]):.4f}', flush=True)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(out / 'adapter')
    report = {'data': str(a.data), 'data_sha256': hashlib.sha256(Path(a.data).read_bytes()).hexdigest(),
              'examples': len(rows), 'used': len(data), 'skipped_too_long': len(rows) - len(data),
              'base': a.base, 'epochs': a.epochs, 'lr': a.lr, 'rank': a.rank, 'alpha': a.alpha, 'accum': a.accum,
              'seed': a.seed, 'steps': step, 'loss_first': losses[:a.accum], 'loss_last': losses[-a.accum:]}
    (out / 'train_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('examples', 'used', 'steps')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
