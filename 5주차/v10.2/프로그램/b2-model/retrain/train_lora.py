"""A100 서버에서 LoRA 재학습. 가상 회의록 검수 기록으로 만든 데이터(build_dataset.py)만 쓴다.

  python train_lora.py --data 데이터.jsonl [시드.jsonl] --base <Qwen3.5-9B HF 폴더> --out runs/r1 [--epochs 2]

- 정답(assistant) 부분에만 손실을 준다. system·user(회의록 원문) 토큰은 학습하지 않는다.
- 끝나면 runs/r1/adapter (PEFT 형식)와 train_report.json(데이터 해시, 설정, 손실)을 남긴다.
- GGUF 변환(llama.cpp):  python convert_lora_to_gguf.py --base <HF 폴더> --outfile runs/r1/adapter.gguf runs/r1/adapter
- 서비스에 붙이기 전에 gate.py 로 현재 모델과 비교해 통과해야 한다(adapters.py use 가 확인한다).
필요: torch, transformers, peft (requirements-retrain.txt). 실제 PNT 자료가 섞인 데이터는 거부한다(meta.origin 확인).

v10.2 보완(12/5):
- --data 여러 개(검수 기록 + 시드 묶음). meta.origin 이 virtual·seed 가 아니면 거부.
- 서비스는 생각 모드를 끄고(--reasoning off) 추론하므로 학습 입력도 enable_thinking=False 로 만든다.
- Qwen3.5 는 층의 3/4 이 선형 주의(Gated DeltaNet, in_proj_qkv·in_proj_z·out_proj)다. 기본(--targets attn-mlp)은
  전체 주의 층의 q/k/v/o 와 모든 층의 MLP 에만 LoRA 를 붙인다(llama.cpp 변환이 확실한 부분). 시각 부분은 제외.
  --targets all-text 는 선형 주의 투영까지 붙인다(GGUF 변환을 먼저 확인할 것).
- --val-frac: 회의록 단위로 떼어 둔 검증 조각의 손실을 학습 전후로 잰다(train_report.json).
- --dry-run: 모델 없이 데이터 검사(형식·origin·숨김·토큰 길이)만 한다. --device cpu, --max-steps 는 작은 모델 시험용.
"""
import argparse
import hashlib
import json
import math
import random
from pathlib import Path


ORIGINS = ('virtual', 'seed')
TARGETS = {
    # 시각 부분(visual/vision)을 빼고 글 모델의 층에만
    'attn-mlp': r'^(?!.*(?:visual|vision)).*\.(?:q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)$',
    'all-text': r'^(?!.*(?:visual|vision)).*\.(?:q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj|in_proj_qkv|in_proj_z|out_proj)$',
}


def load(paths):
    rows = []
    for path in paths:
        for l in Path(path).read_text(encoding='utf-8').splitlines():
            if l.strip():
                rows.append(json.loads(l))
    for r in rows:
        roles = [m['role'] for m in r['messages']]
        if roles != ['system', 'user', 'assistant']:
            raise SystemExit('대화 형식이 아닙니다: ' + str(roles))
        origin = (r.get('meta') or {}).get('origin')
        if origin not in ORIGINS:
            raise SystemExit(f'가상·시드가 아닌 자료가 섞여 있습니다(origin={origin!r}). 학습하지 않습니다.')
    return rows


def chat_prompt(tok, messages):
    """서비스와 같이 생각 모드를 끈 입력. 템플릿이 enable_thinking 을 모르면 그냥 만든다."""
    try:
        return tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
    except TypeError:
        return tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)


def split_val(rows, frac, seed):
    """회의록 단위로 검증 조각을 뗀다(같은 회의록의 조각이 학습·검증에 나뉘지 않게)."""
    if frac <= 0:
        return rows, []
    ids = sorted({r['meta'].get('meeting_id') or str(i) for i, r in enumerate(rows)})
    rng = random.Random(seed)
    val = set(rng.sample(ids, max(1, int(len(ids) * frac))))
    key = lambda i, r: r['meta'].get('meeting_id') or str(i)
    return ([r for i, r in enumerate(rows) if key(i, r) not in val], [r for i, r in enumerate(rows) if key(i, r) in val])


def encode(tok, row, limit):
    prompt = chat_prompt(tok, row['messages'][:2])
    answer = row['messages'][2]['content'] + (tok.eos_token or '')
    p = tok(prompt, add_special_tokens=False)['input_ids']
    a = tok(answer, add_special_tokens=False)['input_ids']
    if len(p) + len(a) > limit:
        return None
    return {'input_ids': p + a, 'labels': [-100] * len(p) + a}


def mean_loss(model, data, device):
    import torch
    if not data:
        return None
    was = model.training
    model.eval()
    total = 0.0
    with torch.no_grad():
        for x in data:
            ids = torch.tensor([x['input_ids']], device=device)
            labels = torch.tensor([x['labels']], device=device)
            total += float(model(input_ids=ids, labels=labels).loss)
    model.train(was)
    return round(total / len(data), 4)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', required=True, nargs='+', help='JSONL 여러 개 가능(build_dataset·seed_dataset 결과)')
    ap.add_argument('--base', help='Qwen3.5-9B HF 폴더(--dry-run 에서는 토크나이저만 쓰며 없어도 됨)')
    ap.add_argument('--out', required=True)
    ap.add_argument('--epochs', type=float, default=2)
    ap.add_argument('--lr', type=float, default=1e-4)
    ap.add_argument('--rank', type=int, default=16)
    ap.add_argument('--alpha', type=int, default=32)
    ap.add_argument('--targets', choices=sorted(TARGETS), default='attn-mlp')
    ap.add_argument('--max-tokens', type=int, default=12000)
    ap.add_argument('--accum', type=int, default=8)
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--val-frac', type=float, default=0.1)
    ap.add_argument('--device', default='cuda')
    ap.add_argument('--dtype', choices=('bfloat16', 'float32'), default='bfloat16')
    ap.add_argument('--max-steps', type=int, default=0, help='0이면 epochs 대로. 작은 모델 시험용')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--holdout-hashes', help='숨김 평가 해시 목록(있으면 한 번 더 걸러 거부)')
    a = ap.parse_args(argv)

    rows = load(a.data)
    if a.holdout_hashes:
        bad = {x.strip().lower() for x in Path(a.holdout_hashes).read_text(encoding='utf-8').split() if len(x.strip()) == 64}
        hit = [r['meta'].get('file_sha256') for r in rows if (r['meta'].get('file_sha256') or '').lower() in bad]
        if hit:
            raise SystemExit(f'숨김 평가 회의록이 섞여 있습니다: {len(hit)}건. 학습하지 않습니다.')
    train_rows, val_rows = split_val(rows, a.val_frac, a.seed)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    origins = {}
    for r in rows:
        origins[r['meta']['origin']] = origins.get(r['meta']['origin'], 0) + 1
    report = {'data': [str(p) for p in a.data],
              'data_sha256': [hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in a.data],
              'examples': len(rows), 'origins': origins, 'train_examples': len(train_rows), 'val_examples': len(val_rows),
              'empty_answers': sum(1 for r in rows if not json.loads(r['messages'][2]['content']).get('changes')),
              'base': a.base, 'targets': a.targets, 'epochs': a.epochs, 'lr': a.lr, 'rank': a.rank, 'alpha': a.alpha,
              'accum': a.accum, 'seed': a.seed}
    if a.dry_run and not a.base:
        report['dry_run'] = True
        (out / 'train_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))
        return report

    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    random.seed(a.seed); torch.manual_seed(a.seed)
    tok = AutoTokenizer.from_pretrained(a.base)
    enc = lambda rs: [x for x in (encode(tok, r, a.max_tokens) for r in rs) if x]
    data, val = enc(train_rows), enc(val_rows)
    lengths = sorted(len(x['input_ids']) for x in data + val)
    report.update(used=len(data), val_used=len(val), skipped_too_long=len(rows) - len(data) - len(val),
                  tokens_max=lengths[-1] if lengths else 0, tokens_median=lengths[len(lengths) // 2] if lengths else 0)
    if a.dry_run:
        report['dry_run'] = True
        (out / 'train_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
        print(json.dumps(report, ensure_ascii=False))
        return report
    if not data:
        raise SystemExit('학습할 예가 없습니다.')

    from peft import LoraConfig, get_peft_model
    dtype = getattr(torch, a.dtype)
    model = AutoModelForCausalLM.from_pretrained(a.base, dtype=dtype, device_map=a.device)
    model.gradient_checkpointing_enable()
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=a.alpha, lora_dropout=0.05, task_type='CAUSAL_LM',
                                             target_modules=TARGETS[a.targets]))
    report['lora_modules'] = sorted({n.rsplit('.', 1)[-1] for n, m in model.named_modules() if hasattr(m, 'lora_A')})
    report['trainable_params'] = sum(p.numel() for p in model.parameters() if p.requires_grad)
    report['val_loss_before'] = mean_loss(model, val, a.device)
    opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=a.lr, weight_decay=0.0)
    order = []
    while len(order) < len(data) * a.epochs:
        order.extend(random.sample(range(len(data)), len(data)))
    order = order[:int(len(data) * a.epochs)]
    if a.max_steps:
        order = order[:a.max_steps * a.accum]
    steps = math.ceil(len(order) / a.accum)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / max(1, steps // 10)) * max(0.0, 1 - s / max(1, steps)))
    model.train()
    losses, step = [], 0
    for i, k in enumerate(order, 1):
        x = data[k]
        ids = torch.tensor([x['input_ids']], device=a.device)
        labels = torch.tensor([x['labels']], device=a.device)
        loss = model(input_ids=ids, labels=labels).loss / a.accum
        loss.backward()
        losses.append(loss.item() * a.accum)
        if i % a.accum == 0 or i == len(order):
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step(); sched.step(); opt.zero_grad(); step += 1
            print(f'step {step}/{steps} loss {sum(losses[-a.accum:]) / len(losses[-a.accum:]):.4f}', flush=True)
    model.save_pretrained(out / 'adapter')
    report.update(steps=step, loss_first=losses[:a.accum], loss_last=losses[-a.accum:],
                  val_loss_after=mean_loss(model, val, a.device))
    (out / 'train_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: report.get(k) for k in ('examples', 'used', 'steps', 'val_loss_before', 'val_loss_after')}, ensure_ascii=False))
    return report


if __name__ == '__main__':
    main()
