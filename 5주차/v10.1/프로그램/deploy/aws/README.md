# v10 AWS 하이브리드 배포

웹 서비스와 DB(SQLite)는 AWS 서버 1대에서, AI 모델(llama.cpp)은 GPU가 있는 사내 PC에서 실행합니다. PC가 서버로 SSH 역터널을 걸어 연결하므로, 공유기 포트를 열 필요도 서버에 새 포트를 열 필요도 없습니다. PC는 계속 켜 두는 것을 전제로 합니다.

```
브라우저 ──HTTPS──> [AWS] Caddy(비밀번호) ─> v10 웹(127.0.0.1:8780) ─> 127.0.0.1:8786 ══SSH 역터널(PC가 연결)══> [PC] llama-server(127.0.0.1:8796, API 키)
```

PC가 꺼져 있으면 새 회의록 AI 분석과 AI 챗봇 답변만 멈추고, 조회·등록은 계속 됩니다.

## 1. 준비 (직접 해 주셔야 하는 것)

1. AWS 계정. Lightsail(또는 EC2)에서 **Ubuntu 24.04, x86_64, RAM 4GB 이상** 서버 1대. 설치 스크립트가 2GB 스왑을 만듭니다.
2. 방화벽: 22(SSH)는 내 IP만, 80과 443은 외부 접속을 위해 전체에 엽니다(비밀번호로 보호). 8780과 8786은 열지 않습니다.
3. 고정 IP(Elastic IP). 도메인이 없으면 `<IP의 점을 대시로>.sslip.io`를 주소로 씁니다. 예: `3.35.1.2` → `3-35-1-2.sslip.io`

## 2. PC에서 패키지 만들기

```powershell
powershell -ExecutionPolicy Bypass -File 프로그램\deploy\aws\pack-for-aws.ps1
```

`pnt-v10-aws.tar.gz`(약 280MB)가 만들어집니다. 4B 가중치, gguf, llama.cpp, .venv는 들어가지 않습니다. 지금 PC의 회의록 데이터를 옮기려면 `-IncludeData`를 붙입니다(첫 설치 때만 사용).

## 3. 서버 설치

```bash
scp -i 키.pem pnt-v10-aws.tar.gz ubuntu@<서버IP>:~/
ssh -i 키.pem ubuntu@<서버IP>
tar xzf pnt-v10-aws.tar.gz
sudo bash app/deploy/aws/setup-ec2.sh 3-35-1-2.sslip.io      # 팀 비밀번호를 물어봅니다
```

## 4. PC에서 AI 엔진과 터널 켜기

1. **터널 키 만들기(처음 한 번).** PC에서 아래 명령으로 키를 만들고, 공개키(`.pub`) 한 줄을 서버에 등록합니다. 이 키로는 서버의 127.0.0.1:8786 하나만 열 수 있고, 셸 접속이나 다른 포트 연결은 거부됩니다.
   ```powershell
   ssh-keygen -t ed25519 -C pnt-v10-tunnel -f "$env:LOCALAPPDATA\pnt-v10\tunnel_ed25519"
   ```
   ```bash
   sudo bash /opt/pnt-v10/app/deploy/aws/add-tunnel-key.sh '<tunnel_ed25519.pub 내용>'
   ```
2. **엔진+터널 실행.** 아래 스크립트가 llama-server를 이 PC의 127.0.0.1:8796에만 열고(API 키 필요), 서버로 역터널을 겁니다. 터널이나 엔진이 끊기면 10초 뒤 다시 연결합니다. 로그는 `%LOCALAPPDATA%\pnt-v8\tunnel.log`에 남습니다.
   ```powershell
   powershell -ExecutionPolicy Bypass -File 프로그램\deploy\aws\start-ai-engine-tunnel.ps1
   ```
   PC 로그인 때 자동으로 켜려면 관리자 PowerShell에서 `register-autostart.ps1`을 한 번 실행합니다.
3. **서버에 API 키 넣기.** `%LOCALAPPDATA%\pnt-v8\engine-key.txt`의 값을 서버 설정에 넣습니다.
   ```bash
   sudo nano /etc/pnt-v10/pnt-v10.env      # B2_ENGINE_API_KEY (B2_ENGINE_URL은 http://127.0.0.1:8786 그대로)
   sudo systemctl restart pnt-v10
   sudo bash /opt/pnt-v10/app/deploy/aws/check.sh
   ```

`https://<주소>/`로 접속해 팀 비밀번호를 넣은 뒤 이름을 선택합니다.

## 업데이트·백업

- 코드 업데이트: 패키지를 다시 만들어 올리고 `setup-ec2.sh`를 다시 실행합니다. 데이터(`/var/lib/pnt-v10`)와 설정(`/etc/pnt-v10`)은 그대로 둡니다.
- 백업: EBS 볼륨 암호화를 켜고, Data Lifecycle Manager로 일일 스냅샷을 설정합니다.
- 로그: `journalctl -u pnt-v10 -f`, `journalctl -u caddy -f`

## 서버에서 다르게 동작하는 것

- Word(.docx) 회의록은 미리보기 PDF를 만들지 못합니다. Windows의 Word로 변환하기 때문입니다. 본문 분석은 되지만 원본 보기와 형광펜은 PDF·Excel·텍스트에서만 됩니다.
- Excel 미리보기는 한글 글꼴(fonts-nanum)이 필요하며, 설치 스크립트가 함께 설치합니다.

## 보안 메모

- 앱 자체 로그인은 이름만 고르는 체험 방식이라, 그 앞에 Caddy 비밀번호를 하나 둡니다. 외부에서도 접속하므로 이 비밀번호가 유일한 관문입니다. 12자 이상으로 정하고 팀 밖에 공유하지 않습니다.
- llama-server는 PC의 127.0.0.1에만 열리고 API 키를 요구합니다. 서버 쪽 터널 입구도 127.0.0.1:8786이라 인터넷에서는 보이지 않습니다.
- 터널 계정(pnt-tunnel)은 셸이 없고, 서버의 127.0.0.1:8786 역방향 포워딩만 허용됩니다. PC의 터널 키가 유출되면 `add-tunnel-key.sh`로 새 키를 등록하면 됩니다.
- 메일은 `MAIL_MODE=console`이라 실제로 보내지 않습니다. 고객 승인 메일 링크를 쓰려면 Caddy 비밀번호 예외 경로가 따로 필요합니다.
