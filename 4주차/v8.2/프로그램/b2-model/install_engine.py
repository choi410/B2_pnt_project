"""llama.cpp 엔진과 GGUF 모델 내려받기. AI설치.cmd가 모델을 받은 뒤 자동으로 실행하고, 엔진설치.cmd로 따로 실행할 수도 있다.

GPU 메모리를 보고 알아서 고른다.
  28GB 이상(RTX 5090 등)  : 4B 엔진 + 브리핑 전용 Qwen3.6-27B(Q4_K_M, 18GB)
  그보다 작음(8GB 노트북 등): 4B 엔진만. 브리핑은 4B로 대신 돈다.
  NVIDIA GPU 없음          : 아무것도 받지 않고 끝낸다.
옵션: --quant Q5_K_M(27B를 더 큰 양자화로), --brief(메모리와 상관없이 27B 받기), --skip-brief

받는 것
  b2-model\\llama-cpp\\        llama.cpp 최신 Windows CUDA 13 빌드(llama-server.exe)와 CUDA 런타임 DLL
  b2-model\\models\\gguf\\      Qwen3-4B-Instruct-2507-Q8_0.gguf (기존 기능용, launch.py 기본 이름)
                              Qwen_Qwen3.6-27B-<quant>.gguf (브리핑 전용)
회의 데이터는 보내지 않는다. 공개 파일만 내려받는다.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
ENGINE_DIR = ROOT / 'llama-cpp'
GGUF_DIR = Path(os.environ.get('PNT_MODEL_DIR') or ROOT / 'models').expanduser().resolve() / 'gguf'
SMALL_REPO, SMALL_NAME = 'unsloth/Qwen3-4B-Instruct-2507-GGUF', 'Qwen3-4B-Instruct-2507-Q8_0.gguf'
BRIEF_REPO = 'bartowski/Qwen_Qwen3.6-27B-GGUF'
RELEASES = 'https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=20'
UA = {'User-Agent': 'pnt-b2-installer', 'Accept': 'application/vnd.github+json'}


def driver_cuda():
    try:
        out = subprocess.run(['nvidia-smi'], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None, ''
    found = re.search(r'CUDA Version:\s*(\d+)\.(\d+)', out)
    gpu = re.search(r'NVIDIA GeForce [^|]+|NVIDIA RTX [^|]+', out)
    return (int(found.group(1)), int(found.group(2))) if found else None, (gpu.group(0).strip() if gpu else '')


BRIEF_MIN_MB = 28 * 1024


def gpu_memory():
    """가장 큰 GPU의 메모리(MB). 확인하지 못하면 0."""
    try:
        out = subprocess.run(['nvidia-smi', '--query-gpu=memory.total', '--format=csv,noheader,nounits'],
                             capture_output=True, text=True, timeout=20).stdout
        return max(int(float(x)) for x in out.split() if x.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0


def fetch(url, path):
    request = urllib.request.Request(url, headers={'User-Agent': UA['User-Agent']})
    with urllib.request.urlopen(request, timeout=120) as res, open(path, 'wb') as out:
        total = int(res.headers.get('Content-Length') or 0)
        done = 0
        while True:
            chunk = res.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total:
                print(f'\r  {done / total:6.1%}  {done >> 20} / {total >> 20} MB', end='', flush=True)
    print()


def install_llama(cuda_major):
    with urllib.request.urlopen(urllib.request.Request(RELEASES, headers=UA), timeout=60) as res:
        releases = json.load(res)
    tag = f'cuda-{cuda_major}'
    for release in releases:
        assets = {a['name']: a['browser_download_url'] for a in release.get('assets') or []}
        main = next((n for n in assets if re.fullmatch(rf'llama-b\d+-bin-win-{tag}[\d.]*-x64\.zip', n)), None)
        runtime = next((n for n in assets if re.fullmatch(rf'cudart-llama-bin-win-{tag}[\d.]*-x64\.zip', n)), None)
        if main and runtime:
            break
    else:
        raise SystemExit(f'llama.cpp 릴리스에서 Windows {tag} 빌드를 찾지 못했습니다. https://github.com/ggml-org/llama.cpp/releases 를 확인해 주세요.')
    print(f'llama.cpp {release["tag_name"]} ({main}) 내려받는 중', flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        unpack = Path(tmp) / 'unpack'
        for name in (main, runtime):
            archive = Path(tmp) / name
            fetch(assets[name], archive)
            with zipfile.ZipFile(archive) as z:
                z.extractall(unpack)
        server = next(unpack.rglob('llama-server.exe'), None)
        if server is None:
            raise SystemExit('내려받은 파일에 llama-server.exe가 없습니다.')
        if ENGINE_DIR.exists():
            shutil.rmtree(ENGINE_DIR)
        shutil.copytree(server.parent, ENGINE_DIR)
        for dll in unpack.rglob('*.dll'):          # cudart zip의 DLL이 다른 폴더에 풀린 경우
            if not (ENGINE_DIR / dll.name).exists():
                shutil.copy2(dll, ENGINE_DIR / dll.name)
    print(f'엔진 설치: {ENGINE_DIR}', flush=True)


def pick(repo, pattern):
    from huggingface_hub import list_repo_files
    names = [n for n in list_repo_files(repo, token=False) if re.search(pattern, n)]
    if not names:
        raise SystemExit(f'{repo}에서 {pattern} 파일을 찾지 못했습니다.')
    return sorted(names, key=len)[0]


def download(repo, name, target):
    from huggingface_hub import hf_hub_download
    final = GGUF_DIR / target
    if final.is_file() and final.stat().st_size > 1 << 30:
        print(f'이미 있음: {final.name}', flush=True)
        return
    print(f'{repo} / {name} 내려받는 중 (크기가 커서 시간이 걸립니다)', flush=True)
    path = Path(hf_hub_download(repo_id=repo, filename=name, local_dir=GGUF_DIR, token=False))
    if path.resolve() != final.resolve():
        final.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), final)
    print(f'모델: {final} ({final.stat().st_size / (1 << 30):.1f} GB)', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--quant', default='Q4_K_M', help='브리핑 모델 양자화 (Q4_K_M 18GB, Q4_K_L 19GB, Q5_K_M 21GB)')
    parser.add_argument('--skip-brief', action='store_true', help='27B 브리핑 모델은 받지 않는다')
    parser.add_argument('--brief', action='store_true', help='GPU 메모리와 상관없이 27B 브리핑 모델을 받는다')
    parser.add_argument('--skip-engine', action='store_true', help='llama.cpp는 이미 있다')
    args = parser.parse_args()
    for key in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE'):
        os.environ.pop(key, None)
    os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'
    cuda, gpu = driver_cuda()
    memory = gpu_memory()
    print(f'GPU: {gpu or "확인 못 함"} · 메모리 {round(memory / 1024) if memory else "?"}GB · 드라이버 CUDA {".".join(map(str, cuda)) if cuda else "확인 못 함"}', flush=True)
    if cuda is None:
        print('NVIDIA GPU를 찾지 못해 llama.cpp 엔진은 설치하지 않습니다. 서비스는 그대로 실행됩니다.')
        return
    brief = args.brief or (not args.skip_brief and memory >= BRIEF_MIN_MB)
    if not brief and not args.skip_brief:
        print(f'GPU 메모리가 {BRIEF_MIN_MB // 1024}GB 미만이라 27B 브리핑 모델은 받지 않습니다. 브리핑은 4B로 대신 돕니다.')
    if not args.skip_engine:
        if cuda[0] < 13:
            print('드라이버가 CUDA 13을 지원하지 않아 CUDA 12 빌드를 받습니다. RTX 50 시리즈는 최신 드라이버로 올린 뒤 다시 실행하는 것을 권장합니다.')
        install_llama(13 if cuda[0] >= 13 else 12)
    GGUF_DIR.mkdir(parents=True, exist_ok=True)
    download(SMALL_REPO, pick(SMALL_REPO, r'(?i)Q8_0\.gguf$'), SMALL_NAME)
    if brief:
        name = pick(BRIEF_REPO, rf'-{re.escape(args.quant)}\.gguf$')
        download(BRIEF_REPO, name, name)
    print('\n엔진 설치가 끝났습니다. 실행.cmd로 서비스를 다시 켜면 엔진이 함께 시작됩니다.')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(1)
