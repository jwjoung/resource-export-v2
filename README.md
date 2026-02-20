# Resource Export V2

AWS 리소스 정보를 Slack을 통해 추출하고 관리하는 시스템입니다.

## 📁 프로젝트 구조

```
resource-export-v2/
├── lambdas/
│   ├── slack_handler/          # Slack 이벤트 관리 Lambda
│   │   ├── __init__.py
│   │   ├── handler.py          # Lambda 핸들러
│   │   └── requirements.txt    # 의존성
│   │
│   └── resource_processor/     # 리소스 처리 Lambda
│       ├── __init__.py
│       ├── handler.py          # Lambda 핸들러
│       └── requirements.txt    # 의존성
│
├── shared/                     # 공유 모듈
│   ├── __init__.py
│   ├── slack_client.py         # Slack API 클라이언트
│   └── aws_client.py           # AWS 클라이언트 (Assume Role 지원)
│
├── tests/                      # 테스트 (예정)
│
├── template.yaml               # SAM 템플릿
├── plan.md                     # 기획서
└── README.md
```

## 🏗️ 아키텍처

```
┌─────────────────────────────────────────────────────────────────┐
│                         Slack                                    │
│  (Slash Commands, Interactive Components, Events)               │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
              ┌───────────────────────┐
              │     API Gateway       │
              │   /slack/events       │
              └───────────┬───────────┘
                          │
                          ▼
              ┌───────────────────────┐
              │   Slack Handler       │  ◄── 빠른 응답 (3초 이내)
              │      Lambda           │      - URL Verification
              │                       │      - 서명 검증
              │   (slack_handler)     │      - 즉시 응답 반환
              └───────────┬───────────┘
                          │ 비동기 호출
                          ▼
              ┌───────────────────────┐
              │  Resource Processor   │  ◄── 실제 비즈니스 로직
              │      Lambda           │      - AWS 리소스 조회
              │                       │      - 데이터 처리
              │ (resource_processor)  │      - Slack 응답 전송
              └───────────┬───────────┘
                          │
                          ▼
              ┌───────────────────────┐
              │     AWS Services      │
              │  (EC2, S3, RDS, ...)  │
              └───────────────────────┘
```

## 🔧 Lambda 함수 설명

### 1. Slack Handler (`slack_handler`)

**역할**: Slack에서 오는 모든 요청을 수신하고 빠르게 응답합니다.

**주요 기능**:
- URL Verification 처리
- Slack 서명 검증
- Slash Command 수신 → 모달 열기
- App Home 이벤트 처리 → 동일 UI 제공
- External Select 옵션 제공 (계정 검색)
- Interactive Component (버튼, 모달) 수신
- Resource Processor Lambda 비동기 호출
- 3초 이내 즉시 응답 반환

**환경 변수**:
- `SLACK_SIGNING_SECRET`: Slack 서명 검증용 시크릿
- `SLACK_BOT_TOKEN`: Slack Bot Token
- `PROCESSOR_LAMBDA_NAME`: Resource Processor Lambda 이름
- `FITCLOUD_API_URL`: Fitcloud API URL
- `FITCLOUD_API_KEY`: Fitcloud API Key

### 2. Resource Processor (`resource_processor`)

**역할**: 실제 비즈니스 로직을 처리합니다.

**주요 기능**:
- AWS 리소스 조회 및 처리
- Assume Role을 통한 다른 계정 접근
- 날짜 기반 필터링
- 다양한 포맷으로 데이터 출력 (xlsx, pdf, json)
- Slack으로 결과 전송 (DM)

**환경 변수**:
- `SLACK_BOT_TOKEN`: Slack Bot Token
- `FITCLOUD_API_URL`: Fitcloud API URL
- `FITCLOUD_API_KEY`: Fitcloud API Key

## 📋 UI 구성

명령어 입력 또는 App Home을 열었을 때 동일한 UI가 제공됩니다:

```
┌─────────────────────────────────────────┐
│  🔍 리소스 내역 확인                      │
├─────────────────────────────────────────┤
│  대상 계정                               │
│  [▼ 계정 검색/선택 (external_select)]     │
│  - 표시: {account_id} ({corpName})      │
│  - 100개씩 그룹화                        │
├─────────────────────────────────────────┤
│  특정 기간 이후의 리소스를 추출할까요?       │
│  ○ Yes - 특정 기간만 추출                 │
│  ● No - 전체 리소스 추출 (기본값)           │
├─────────────────────────────────────────┤
│  날짜 (Yes 선택 시 입력)                  │
│  [📅 날짜 선택]                         │
├─────────────────────────────────────────┤
│  리소스 내역 출력 포맷                   │
│  [▼ 📊 Excel (xlsx)] (기본값)          │
│     📄 PDF                             │
│     📋 JSON                            │
├─────────────────────────────────────────┤
│            [📊 추출하기]                 │
└─────────────────────────────────────────┘
```

## 🚀 배포

### 사전 요구사항

- AWS CLI 설정
- AWS SAM CLI 설치
- Python 3.12

### 배포 명령

```bash
# 빌드
sam build

# 배포 (guided)
sam deploy --guided

# 배포 (파라미터 지정)
sam deploy \
  --stack-name resource-export-v2 \
  --parameter-overrides \
    Environment=dev \
    SlackSigningSecret=your-signing-secret \
    SlackBotToken=xoxb-your-bot-token
```

## 🔐 Slack App 설정

### 1. Slack App 생성
1. [Slack API](https://api.slack.com/apps)에서 새 앱 생성
2. "From scratch" 선택

### 2. Bot Token Scopes 설정
`OAuth & Permissions` → `Bot Token Scopes`:
- `chat:write`
- `files:write`
- `commands`

### 3. Slash Command 등록
`Slash Commands` → `Create New Command`:
- Command: `/resource-export`
- Request URL: `{API_GATEWAY_URL}/slack/events`

### 4. Interactive Components 설정
`Interactivity & Shortcuts`:
- Interactivity: On
- Request URL: `{API_GATEWAY_URL}/slack/events`

### 5. Event Subscriptions 설정 (선택)
`Event Subscriptions`:
- Enable Events: On
- Request URL: `{API_GATEWAY_URL}/slack/events`

## 📝 로컬 개발

```bash
# 가상환경 생성
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 의존성 설치
pip install -r lambdas/slack_handler/requirements.txt
pip install -r lambdas/resource_processor/requirements.txt

# 로컬 테스트 (SAM)
sam local invoke SlackHandlerFunction --event events/test_event.json
```

## 📄 License

Private - Internal Use Only
