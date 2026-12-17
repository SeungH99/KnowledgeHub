# 배포

서버 한 대(SmartFlow ERP와 같은 EC2)에서 Docker Compose로 `compose.yaml`과 `compose.prod.yaml`을 겹쳐 실행합니다. 이미지는 GitHub Actions가 빌드해 GHCR에 올리고, 서버는 인증 없이 받습니다. SSH는 쓰지 않고 AWS Systems Manager(SSM)로 명령을 실행합니다. KH는 호스트 포트를 열지 않고, 앞단 Nginx(ERP edge)가 외부 Docker 네트워크 `portfolio-edge`로 `kh-backend`, `kh-frontend`에 붙습니다.

호스트 이름, 인스턴스 ID, 역할 ARN, 버킷 이름, IP 주소는 저장소에 적지 않습니다. GitHub Secrets와 서버의 `.env`에만 둡니다. 이 문서의 `<...>`는 직접 채울 자리입니다.

## 구성 요소

| 파일 | 역할 |
| --- | --- |
| `compose.prod.yaml` | 운영 오버라이드: GHCR 이미지(태그 필수), 호스트 포트 없음, edge 네트워크 별칭 `kh-backend`·`kh-frontend`, 재시작 정책, 운영 값. `mem_limit`은 걸지 않습니다 |
| `deploy/deploy.sh` | 한 커밋 배포: `deploy.lock` 잠금 → DB 스냅샷 → edge 네트워크 확인 → 이미지 받기 → migrate와 기동 → smoke → `LAST_GOOD` 기록 → 이전 KH 이미지 정리. 실패하면 되돌리기 |
| `deploy/smoke.sh` | 배포된 스택을 바깥에서 확인: ready(확장 3개), 화면 서버, ERP 호스트 구분, 로그인, 시드 질문을 차례로(최대 3개) 물어 하나가 `answered`, 인용 위치와 원본 파일 열람 |
| `deploy/first-seed.sh` | 첫 배포 뒤 한 번 하는 시드(`seed_demo`, `seed_questions`, `seed_corpus`)와 질의 스모크. 배포마다 돌지 않습니다 |
| `deploy/backup.sh`, `deploy/restore.sh` | S3 백업(DB 덤프 + 원본 문서 묶음)과 임시 DB 복원 연습 |
| `deploy/cleanup-daily.sh` | `manage.py cleanup_daily`를 `deploy.lock` 아래에서 실행 |
| `deploy/health-check.sh` | 디스크, 커널 OOM, 컨테이너 상태, 백업 최신성 점검 |
| `deploy/ssm-run.sh` | 러너에서 SSM으로 서버 명령을 실행하고 출력과 결과를 가져오기(워크플로 공용) |
| `deploy/lib.sh` | 위 스크립트의 공용 함수(`.env` 읽기, 상태 경로, 이미지 태그) |
| `deploy/check_prod_image.py` | 운영 이미지 검사(비루트, Django 앱 COPY 누락, 관리 명령, 시험 코드 없음) |
| `deploy/aws/deploy-role.yaml` | KH 배포 역할(IAM 역할 하나)을 만드는 CloudFormation 템플릿. 만들기만 하는 파일입니다 |
| `deploy/tests/` | 위 스크립트의 시험(가짜 docker, git, aws와 가짜 KH 서버). `bash deploy/tests/run_all.sh` |
| `.github/workflows/deploy.yml` | 수동 실행. 이미지 빌드, 운영 이미지 검사, 비밀값 검사, GHCR push, SSM으로 `deploy.sh` 실행 |
| `.github/workflows/backup.yml`, `cleanup-daily.yml`, `health-check.yml` | 매일 정기 실행(수동 실행도 가능) |

서버 경로 기본값: 앱 `/opt/knowledgehub/app`, 상태 `/opt/knowledgehub/state`(서버 `.env`의 `KH_STATE_DIR`, 워크플로의 Variable `KH_APP_DIR`로 바꿀 수 있습니다).

## 처음 한 번 하는 준비

AWS와 서버에서 하는 일은 AWS 계정을 가진 사람이 직접 합니다. 저장소의 코드는 이 일 없이도 병합할 수 있습니다.

순서는 ERP 저장소 `deploy/README.md`의 "KnowledgeHub 호스트" 절 "처음 여는 순서"와 같습니다. KH 호스트의 인증서와 80·443 서버 블록은 ERP 저장소의 게이트웨이가 만들고 갱신합니다. KH에는 인증서를 받는 단계가 없습니다. KH의 서버 smoke는 공개 호스트 이름으로(게이트웨이를 거쳐) 요청하므로, 게이트웨이의 443 블록이 켜지기 전에 KH를 배포하면 smoke가 실패합니다(아래 5~6단계를 먼저 합니다). 반대로 KH가 내려가 있으면 KH 호스트의 요청만 502이고 ERP 호스트는 영향이 없습니다.

1. **ERP 스택이 만드는 것**: 백업 S3 버킷, 그 버킷의 7일 만료 수명 주기 규칙(접두 `kh/` 하나), 인스턴스 역할의 S3 권한, GitHub OIDC provider는 KH 템플릿이 아니라 ERP 스택 몫입니다. 버킷 이름은 ERP 스택 출력 `BackupBucketName`이고, 이 값을 아래 서버 `.env`의 `KH_BACKUP_BUCKET`에 옮깁니다. KH 스크립트는 S3 객체를 지우지 않습니다(만료만이 지웁니다).
2. **KH 배포 역할 스택 만들기.** 이 템플릿(`deploy/aws/deploy-role.yaml`)이 KH 배포 역할을 만듭니다. 이미 있는 GitHub OIDC provider를 참조하므로 provider는 새로 만들지 않습니다. provider는 ERP 스택이 만든 하나뿐이고 ERP 스택에는 provider ARN 출력이 없어서 아래 `list-open-id-connect-providers`로 찾습니다. ERP 스택을 지우면 provider도 사라져 이 역할을 쓸 수 없게 됩니다.

   ```sh
   # 이미 있는 provider의 ARN (token.actions.githubusercontent.com)
   aws iam list-open-id-connect-providers

   # 배포 역할의 신뢰 조건에 넣을 값. 저장소마다 형식이 다릅니다.
   gh api repos/<owner>/<repo>/actions/oidc/customization/sub --jq .sub_claim_prefix

   # 템플릿에 한글 주석이 있으므로 Windows에서는 AWS_CLI_FILE_ENCODING=UTF-8을 먼저 설정합니다.
   aws cloudformation deploy --region <리전> --stack-name <스택 이름> \
     --template-file deploy/aws/deploy-role.yaml --capabilities CAPABILITY_IAM \
     --parameter-overrides GitHubOidcProviderArn=<provider ARN> GitHubOidcSubjectPrefix=<위에서 조회한 값> InstanceId=<ERP와 같은 인스턴스 ID>

   # 출력(배포 역할 ARN)
   aws cloudformation describe-stacks --region <리전> --stack-name <스택 이름> --query "Stacks[0].Outputs" --output table
   ```

   역할은 KH 저장소 `main`에서 실행한 워크플로만 맡을 수 있고, 그 인스턴스에 `AWS-RunShellScript`로 SSM 명령을 보내고 결과를 읽는 권한만 가집니다. 인스턴스를 교체하면 인스턴스 ID가 바뀌므로 이 스택을 새 ID로 업데이트하고 Secret `DEPLOY_INSTANCE_ID`도 바꿉니다.
3. 도메인 등록업체에서 KH 호스트 이름의 A 레코드를 서버의 Elastic IP로 설정합니다.
4. ERP 서버의 `.env`에 KH 호스트 변수를 더합니다. 변수 이름과 값은 ERP 저장소 `deploy/README.md`의 "KnowledgeHub 호스트" 절을 따릅니다.
5. ERP를 배포합니다(ERP 저장소의 Deploy 워크플로). 게이트웨이가 새 변수로 다시 만들어지면서 KH 호스트의 80 블록이 생깁니다. 인증서가 아직 없어 443 블록은 없습니다.
6. 게이트웨이가 떠 있는 상태에서 ERP 저장소의 `deploy/issue-cert.sh --webroot <KH 호스트>`로 KH 인증서를 받습니다(443 블록이 켜집니다). 명령과 실행 위치는 ERP 문서의 같은 절 "처음 여는 순서"를 따릅니다. DNS가 Elastic IP를 가리킨 뒤에 실행해야 합니다. 갱신도 게이트웨이 쪽이 합니다.
7. SSM Session Manager로 서버에 들어가 앱과 상태 디렉터리를 만듭니다. Docker와 Compose는 ERP 스택이 이미 설치했습니다(Compose 2.24.4 이상이어야 `compose.prod.yaml`의 `!reset` 태그를 읽습니다).

   ```sh
   sudo git clone https://github.com/<owner>/<repo>.git /opt/knowledgehub/app
   sudo mkdir -p /opt/knowledgehub/state
   ```
8. 같은 세션에서 `/opt/knowledgehub/app/.env`를 만들고 `sudo chmod 600`으로 둡니다(아래 표). `.env.example`의 값은 로컬 가상 데이터용이라 운영에 쓰지 않습니다.
9. GitHub 저장소 Secrets에 `AWS_DEPLOY_ROLE_ARN`, `DEPLOY_INSTANCE_ID`, `DEPLOY_HOST`를 넣습니다.
10. 첫 배포(아래 "첫 배포")를 합니다. 6단계가 끝나 게이트웨이의 443 블록이 켜져 있어야 smoke가 통과합니다. 첫 push 뒤 GHCR 패키지 3개(`knowledgehub-backend`, `knowledgehub-frontend`, `knowledgehub-db`, 이름은 `ghcr.io/<소문자 소유자>/` 아래)를 패키지 설정에서 공개로 바꿉니다. 공개 전환은 되돌릴 수 없습니다. 공개하기 전의 첫 배포는 서버가 이미지를 받지 못해 실패하므로, 바꾼 뒤 워크플로를 다시 실행합니다.

### 서버의 `.env`

| 변수 | 값 |
| --- | --- |
| `COMPOSE_FILE` | `compose.yaml:compose.prod.yaml` |
| `KH_HOST` | 공개 호스트 이름(smoke가 `https://<KH_HOST>`를 부릅니다) |
| `KH_STATE_DIR` | 기본 `/opt/knowledgehub/state` |
| `KH_IMAGE_PREFIX` | `ghcr.io/<소문자 소유자>/knowledgehub` |
| `KH_EDGE_NETWORK` | 선택. 기본 `portfolio-edge`(ERP compose도 같은 이름을 씁니다). 없으면 `deploy.sh`가 만들고, ERP 배포와 겹쳐 만들기가 실패해도 네트워크가 있으면 성공으로 봅니다 |
| `POSTGRES_PASSWORD` | 새로 만든 무작위 값 |
| `DJANGO_SECRET_KEY` | 새로 만든 무작위 값(50자 이상) |
| `DJANGO_ALLOWED_HOSTS` | `<호스트 이름>,kh-backend,127.0.0.1` (`kh-backend`는 화면 서버가 내부에서 부르는 이름, `127.0.0.1`은 컨테이너 안의 상태 확인) |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://<호스트 이름>` |
| `DJANGO_HSTS_SECONDS` | 처음에는 `300`. HTTPS가 안정된 뒤 늘립니다 |
| `KH_NUM_PROXIES` | 기본 `1`(앞단 Nginx 한 단) |
| `KH_EMBEDDING_BACKEND`, `VOYAGE_API_KEY` | `voyage`와 Atlas의 Voyage 모델 API 키. 비우면 기동하지 않습니다(키 누락이 조용히 가짜로 돌지 않게 필수입니다) |
| `KH_GENERATION_BACKEND`, `ANTHROPIC_API_KEY` | `anthropic`과 Anthropic 키. 마찬가지로 필수입니다 |
| `KH_GENERATION_ENABLED` | 기본 `1`. `0`이면 모든 질의가 근거 전용이고 Claude 송신이 0회입니다 |
| `DEMO_PASSWORD` | `seed_demo`가 가상 계정에 주는 비밀번호이자 smoke의 로그인 비밀번호. 저장소의 공개 예제 값이면 `seed_demo`가 거부합니다 |
| `KH_DEMO_LOGIN_ENABLED` | 기본 `0`. 공개 시연은 이 문서의 범위 밖입니다 |
| `KH_BACKUP_BUCKET` | 백업 버킷 이름(ERP 스택 출력에서 옮김) |
| `KH_AWS_REGION` | 선택. 기본 `ap-southeast-2` |
| `KH_SNAPSHOT_KEEP` | 선택. 배포 전 DB 스냅샷 보관 개수, 기본 `5` |
| `KH_SMOKE_USERNAME` | 선택. smoke가 로그인하는 계정, 기본 `admin-all`(`seed_demo`가 만든 가상 계정) |
| `KH_SMOKE_ERP_URL` | 선택. 값이 있으면 smoke가 그 ERP 호스트 응답이 KH의 것이 아닌지 확인합니다(KH의 응답이 오면 실패). 연결하지 못하면 경고(curl 종료 코드만, 주소는 출력하지 않음)를 남기고 이 확인만 건너뜁니다. 없으면 건너뜁니다 |
| `KH_DISK_WARN_PERCENT`, `KH_OOM_WINDOW_HOURS`, `KH_BACKUP_MAX_AGE_HOURS` | 선택. 점검 문턱: 기본 `80`, `26`, `26` |

배포한 이미지의 태그(`KH_TAG`, `KH_DB_TAG`)는 `.env`에 적지 않습니다. `deploy.sh`가 정합니다. 서버 세션에서 `docker compose` 명령을 직접 실행할 때는 마지막 배포의 태그를 불러옵니다.

```sh
cd /opt/knowledgehub/app
sudo bash -c '. deploy/lib.sh && use_last_good && docker compose ps'
```

### 첫 배포

1. Actions에서 Deploy를 `main`으로 수동 실행하고 `first_deploy`를 켭니다. `LAST_GOOD`이 아직 없고 시드 전이라 질의 스모크가 `answered`일 수 없으므로, 이 한 번만 기본 확인(ready, 화면 서버)만 합니다. `LAST_GOOD`이 있는 서버에서는 이 방식을 거부합니다.
2. 서버에서 시드를 실행합니다. 이 단계는 **실제 Voyage 임베딩 호출**(시드 코퍼스 86건 색인)과 **실제 Anthropic 호출 1건에서 최대 3건**(질의 스모크)을 합니다. `--yes`가 있어야 실행합니다.

   ```sh
   cd /opt/knowledgehub/app && sudo deploy/first-seed.sh --yes
   ```

   두 번 돌려도 같습니다(이미 있는 행과 문서는 바꾸지 않습니다).
3. 이후 배포는 `first_deploy` 없이 실행합니다. 매 배포의 smoke가 실제 Anthropic 호출을 1건에서 최대 3건 합니다(되돌리면 그 smoke가 한 번 더 돌아 최대 6건). 되돌린 뒤의 smoke는 되돌린 커밋의 `deploy/smoke.sh`로 돕니다(`deploy.sh`의 `release`가 그 커밋을 체크아웃합니다). 이 호출은 앱의 일일 생성 한도에 함께 잡힙니다.

## 배포와 되돌리기

Deploy 워크플로의 시작은 수동 실행(`workflow_dispatch`)뿐이고 `main`에서만 돕니다. main에 push해도 자동 배포하지 않습니다.

- 배포할 커밋(실행한 `main`의 커밋)의 main push CI가 `success`가 아니면 이미지를 빌드하기 전에 멈춥니다.
- backend(prod 단계), frontend, PG 이미지를 빌드합니다. backend와 frontend는 커밋 SHA로, PG 이미지는 `db/` 디렉터리의 git 트리 해시로 태그를 답니다. `db/`가 같으면 이미 올라간 PG 이미지를 다시 빌드하지 않습니다(다시 올리면 이미지 ID가 바뀌어 배포마다 DB 컨테이너가 다시 만들어집니다).
- 운영 이미지 검사(`deploy/check_prod_image.py`)와 비밀값 검사(Trivy, 이미지는 공개됩니다)를 통과해야 GHCR에 올립니다.
- 배포 job은 한 번에 하나만 돌고 진행 중인 배포를 취소하지 않습니다.

워크플로가 SSM으로 아래 명령을 실행합니다.

```sh
cd /opt/knowledgehub/app && git fetch --quiet origin && git checkout --quiet --detach <SHA> && deploy/deploy.sh <SHA>
```

`deploy.sh`의 순서: 잠금(`deploy.lock`, 백업·정리와 같은 파일) → 배포 전 DB 스냅샷(최근 5개 보관, 아래 규칙) → edge 네트워크 확인(없으면 만듦. ERP 배포와 겹쳐 만들기가 "already exists"로 실패해도 그 뒤 확인에서 네트워크가 있으면 성공으로 봅니다. 만들지도 못하고 없기도 하면 그 자리에서 멈춥니다) → 이미지 받기 → `docker compose up`(migrate가 backend와 worker보다 먼저 한 번 실행됨) → smoke → `LAST_GOOD` 기록 → 방금 올린 태그가 아닌 KH 이미지 정리(같은 서버의 ERP 이미지는 지우지 않습니다).

- 스냅샷 없이는 마이그레이션이 돌지 않습니다. 스냅샷을 만들지 못하거나(`pg_dump` 실패) DB 상태를 확인하지 못하면(`docker compose ps` 실패) 배포를 시작하지 않고 0이 아닌 코드로 끝납니다. 이전 배포(`LAST_GOOD`)가 있는데 DB가 실행 중이 아니어도 시작하지 않습니다. 이때는 아래 "DB가 꺼져 있을 때"로 DB를 올린 뒤 다시 배포합니다. `LAST_GOOD`이 없는 첫 배포만 DB가 없어서 스냅샷을 건너뜁니다.
- 시작하기 전에 실패하면(잠금 시간 초과, 스냅샷 실패, 설정 누락, 첫 배포 전용 방식 거부) 컨테이너는 그대로이므로 서버의 작업 트리도 `LAST_GOOD` 커밋으로 되돌립니다. 워크플로가 새 커밋을 먼저 checkout하기 때문에, 되돌리지 않으면 정기 백업, 정리, 점검이 새 커밋의 스크립트와 compose 파일을 쓰게 됩니다. 되돌리기가 실패하면 경고만 남기고 원래 실패로 끝납니다. 시작 전과 배포 중의 모든 단계(스냅샷 파일 이름 바꾸기, `LAST_GOOD` 쓰기 등)는 하나라도 실패하면 그 자리에서 멈추고 0이 아닌 코드로 끝납니다. 네트워크 만들기는 만들지도 못하고 없기도 할 때만 멈춥니다(ERP 배포가 먼저 만들어 만들기만 실패하고 네트워크가 있으면 한 줄을 남기고 계속합니다). 실패한 단계가 있는데 "배포 완료"로 끝나는 일은 없습니다.
- 이미지 받기, 기동, smoke 중 하나라도 실패하면 `LAST_GOOD` 커밋의 코드와 이미지로 다시 올리고 0이 아닌 코드로 끝납니다.
- smoke의 질의는 시드 질문을 목록 순서대로 최대 `SMOKE_MAX_QUESTIONS`개(기본 3, 질문마다 새 대화, 질문 하나의 대기는 `SMOKE_QUERY_TIMEOUT` 기본 120초이며 서버의 생성 최악 시간 100초(요청 45초 x 2회 + 재시도 대기 상한 10초)보다 길어야 합니다) 묻고, `answered`이고 인용이 있는 첫 답에서 멈춥니다. 공급자 호출이 성공한 뒤 답이 인용 대조를 통과하지 못한 두 결과(`evidence_only`와 `CITATION_CHECK_FAILED`, `withheld`와 `NO_VERIFIED_CITATION`)만 경고를 남기고 다음 질문으로 넘어갑니다. 그 밖의 결과는 바로 실패하고 사유에 맞는 안내를 출력합니다. 안내는 공급자의 일시적인 오류(`PROVIDER_RATE_LIMITED`, `PROVIDER_TIMEOUT`, `PROVIDER_ERROR`)면 잠시 뒤 다시 배포하라는 것, 답을 쓸 수 없는 경우(`PROVIDER_REFUSED`, `PROVIDER_TRUNCATED`, `PROVIDER_EMPTY`)면 시드 질문과 생성 설정을 확인하라는 것, 그 밖의 공급자 사유와 `GENERATION_DISABLED`면 공급자 설정(키, 모델)을 확인하라는 것이고, 생성 한도와 근거 없음에는 각각 한도 설정과 시드 코퍼스를 확인하라는 안내가 붙습니다. 물은 질문이 모두 넘어가는 결과로 끝나면 "시드 질문 N개가 모두 answered가 아니다" 줄로 실패하며, 이는 키와 모델 설정 문제가 아니라 답이 인용 대조를 통과하지 못했다는 뜻입니다.
- 첫 배포(`LAST_GOOD` 없음)가 실패하면 되돌릴 것이 없다고 알리고 스택을 그대로 둡니다. 실패한 커밋이 `LAST_GOOD`과 같은 커밋일 때도 되돌릴 다른 커밋이 없어 스택을 그대로 둡니다. 로그를 확인한 뒤 다시 배포합니다.
- **DB는 되돌리지 않습니다.** 그래서 마이그레이션은 직전 배포의 코드와 호환돼야 합니다. migrate가 끝난 뒤 옛 backend가 내려가기 전까지 옛 코드가 새 스키마를 만나기도 합니다. 컬럼 삭제, 이름 변경, NOT NULL 추가는 두 번의 배포로 나눕니다(먼저 코드가 새 구조를 쓰게 하고, 다음 배포에서 옛 구조를 지웁니다).
- 스냅샷은 `/opt/knowledgehub/state/snapshots/`의 `pg_dump --format=custom` 파일입니다. 스냅샷으로 되돌리는 일은 아래 "수동 최후 수단"입니다.
- 서버가 재부팅되면 컨테이너는 재시작 정책(`unless-stopped`)으로 스스로 다시 뜹니다.

직접 되돌릴 때는 SSM 세션에서 `deploy/deploy.sh <되돌릴 SHA>`를 실행합니다.

### DB가 꺼져 있을 때

`LAST_GOOD`이 있는데 DB 컨테이너가 실행 중이 아니면 배포가 시작되지 않습니다. 서버의 SSM 세션에서 마지막 배포의 태그로 DB만 올리고 다시 배포합니다.

```sh
cd /opt/knowledgehub/app
sudo bash -c '. deploy/lib.sh && use_last_good && docker compose up --detach --wait db'
```

DB가 올라온 것을 확인(`docker compose ps db`)한 뒤 Deploy 워크플로를 다시 실행합니다. 올라오지 않으면 `docker compose logs db`로 원인을 봅니다.

### 제한 시간

워크플로의 서버 명령 제한은 3000초(job 제한 60분)입니다. 실패해 `LAST_GOOD`으로 되돌리는 최악 경로는 잠금 대기 600초 + 스냅샷 120초(가정) + 2회 x (이미지 받기 120초(가정) + 컨테이너 정지 유예 250초 + 기동 대기 180초 + smoke 최대 510초) = 2840초입니다. smoke 최대는 (curl 호출 10회 x 15초) + (시드 질문 최대 3개 x 질문당 120초)입니다. 이 계산은 `deploy/tests/test_workflows.py`가 코드에서 다시 세어 제한 시간이 더 긴지 확인합니다.

## 백업과 복원

백업은 매일 1회, 7일 보관입니다. KH DB와 원본 문서가 이 저장소 몫이고 ERP DB 백업은 ERP 저장소 몫입니다.

`deploy/backup.sh`(워크플로 `backup.yml`)는 DB 덤프를 먼저 뜨고 원본 문서 볼륨을 tar 묶음으로 만든 뒤, 같은 날짜 표시(`STAMP=YYYYMMDDTHHMMSSZ`)로 올립니다.

| 객체 | 내용 |
| --- | --- |
| `s3://<버킷>/kh/db/knowledgehub-db-<STAMP>.dump` | `pg_dump --format=custom` |
| `s3://<버킷>/kh/originals/knowledgehub-originals-<STAMP>.tar.gz` | 원본 문서 볼륨 전체 |

- 둘이 한 짝입니다. 복원할 때 DB 행과 원본 파일이 같은 시점이어야 하기 때문입니다. 원본 묶음을 먼저, DB 덤프를 나중에 올리므로 DB 덤프가 있으면 한 짝이 모두 올라간 것입니다. 복원은 두 객체가 다 있는 날짜만 씁니다.
- 7일 보관은 버킷의 수명 주기 규칙(접두 `kh/` 하나)이 합니다. `kh/db/`와 `kh/originals/`를 포함해 `kh/` 아래 전체가 만든 지 7일 뒤 지워집니다. 규칙은 ERP 스택 템플릿 몫입니다(KH 스크립트는 규칙을 만들지 않고 객체를 지우지 않습니다). 규칙이 없으면 백업이 계속 쌓이므로 첫 배포 전에 확인합니다.
- 자격 증명은 인스턴스 역할이 줍니다(키를 파일에 두지 않습니다). 역할은 ERP 스택 몫이고, 버킷 이름은 ERP 스택 출력 `BackupBucketName`입니다. 역할의 쓰기(`s3:PutObject`)와 읽기(`s3:GetObject`)는 버킷 전체(`<버킷 ARN>/*`)에 걸려 있고 목록(`s3:ListBucket`)은 버킷에 걸려 있으며, 삭제 권한은 없습니다. 권한이 `kh/` 접두로 좁혀져 있지 않아 같은 버킷의 다른 접두(ERP의 백업)도 이 역할로 읽고 쓸 수 있습니다. KH 스크립트는 `kh/` 접두만 씁니다. 버킷의 버전 관리가 꺼져 있어 같은 키를 덮어쓰면 이전 객체를 되돌릴 수 없습니다. KH의 키에는 초 단위 날짜 표시(`STAMP`)가 들어 있어 보통의 실행은 덮어쓰지 않습니다(`KH_BACKUP_STAMP`로 같은 값을 주면 덮어씁니다).
- `backup.sh`는 매 실행마다 원본 문서 볼륨 전체를 한 묶음으로 올리므로(증분이 아닙니다) 가장 최근 7일의 짝은 언제나 그 자체로 온전합니다. 이전 묶음에 기대는 복원 순서가 없습니다.
- 실패하면 0이 아닌 코드로 끝납니다. 올리기 전에 덤프가 비었는지와 tar가 읽히는지를 확인합니다.
- 서버 출력은 공개 저장소의 Actions 로그에 남습니다. `aws`의 오류 글에 든 버킷 이름은 `lib.sh`의 `aws_masked`가 `<bucket>`으로 바꿔 내보내고(종료 코드는 그대로), 호출 주체 ARN(`assumed-role`, `role`, `user` 꼴)의 계정 ID, 역할(사용자) 이름, 세션 이름도 `<account>`, `<role>`, `<user>`, `<session>`으로 가립니다(그 밖의 ARN은 계정 ID만 `<account>`로 가리고 리소스 부분은 남깁니다). 정상 경로에는 버킷 이름을 찍지 않습니다. 계정 ID는 러너의 `configure-aws-credentials`가 `mask-aws-account-id`로 로그에서 가립니다.
- `health-check.sh`는 `kh/db/`와 `kh/originals/`를 따로 보고, 객체가 없으면 "백업이 하나도 없다"(Backup을 먼저 실행), `aws`가 실패하면 "백업 목록을 읽지 못했다"(`aws`의 오류 글이 바로 위에 나오고, 종료 코드는 그 문제 줄 안에 있습니다)로 보고합니다. 자세한 뜻은 아래 "정기 워크플로"에 있습니다.

### 복원 연습

`deploy/restore.sh <YYYY-MM-DD|YYYYMMDD|latest>`는 한 짝을 받아 **임시 DB**(`kh_restore_<STAMP>`)에 복원하고 확인한 뒤 임시 DB와 작업 폴더를 지웁니다. 운영 DB와 운영 볼륨은 건드리지 않습니다.

```sh
cd /opt/knowledgehub/app && sudo deploy/restore.sh latest
```

확인하는 것: 확장 3개(`vector`, `pg_bigm`, `ltree`), 주요 테이블 행 수 출력(조직 행이 0이면 실패, 시드 전 백업은 `KH_RESTORE_ALLOW_EMPTY=1`), 원본 묶음을 임시 폴더에 풀어 파일 수를 세고 DB의 문서 버전이 가리키는 파일이 모두 있는지. 가리키는 파일 목록을 읽지 못하거나, 문서 버전 행이 있는데 가리키는 파일이 하나도 없으면 실패입니다. 서버 디스크에 덤프와 묶음을 내려받을 공간이 필요합니다. `kh/db/`나 `kh/originals/`의 목록 조회가 실패하면 "복원할 짝이 없다"가 아니라 "백업 목록을 읽지 못했다(s3://버킷/kh/db/, aws 종료 코드 N)"로 끝나고, 아무것도 내려받지 않습니다.

### 운영 DB로 실제 복원하는 절차(수동 최후 수단)

데이터가 사라질 수 있으므로 운영자가 판단합니다. 자동화하지 않았습니다.

1. 한 짝을 받습니다: `aws s3 cp s3://<버킷>/kh/db/knowledgehub-db-<STAMP>.dump .`, `aws s3 cp s3://<버킷>/kh/originals/knowledgehub-originals-<STAMP>.tar.gz .`
2. 지금의 DB 스냅샷을 먼저 뜹니다(`deploy.sh`의 스냅샷과 같은 명령).
3. 앱을 멈춥니다: `docker compose stop frontend backend worker`(마지막 배포의 태그를 불러온 세션에서).
4. DB를 비우고 복원합니다.

   ```sh
   docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
   docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --exit-on-error' < knowledgehub-db-<STAMP>.dump
   ```
5. 원본 문서를 되돌립니다(덮어쓰기). backend를 띄운 뒤 묶음을 풉니다.

   ```sh
   docker compose up --detach --wait backend
   docker compose exec -T backend sh -c 'tar -C "$KH_ORIGINAL_STORAGE_ROOT" -xzf -' < knowledgehub-originals-<STAMP>.tar.gz
   ```
6. 전체를 올리고 확인합니다: `docker compose up --detach --wait`, `deploy/smoke.sh https://<호스트>`(환경 변수 `SMOKE_PASSWORD` 필요).

## 정기 워크플로

모두 SSM으로 서버의 스크립트를 실행하고 같은 역할(`AWS_DEPLOY_ROLE_ARN`)을 씁니다. `main`에서만 돌고 수동 실행(`workflow_dispatch`)도 됩니다. 새 AWS 자원(경보 등)은 만들지 않습니다.

| 워크플로 | 시각(UTC, KST) | 하는 일 |
| --- | --- | --- |
| `backup.yml` | 17:30, 02:30 | `deploy/backup.sh` |
| `cleanup-daily.yml` | 18:00, 03:00 | `deploy/cleanup-daily.sh`(`manage.py cleanup_daily`, 한 단계라도 실패하면 실패) |
| `health-check.yml` | 18:30, 03:30 | `deploy/health-check.sh`: 디스크 사용률(문턱 80%), 최근 26시간 커널 OOM 기록, KH 컨테이너 4개 healthy, `kh/db/`와 `kh/originals/`의 최신 객체가 26시간 안인지. 문제가 있으면 워크플로가 실패해 GitHub이 알립니다 |

점검의 백업 항목은 두 문구를 구분합니다. "백업이 하나도 없다(s3://버킷/kh/db/)"는 그 접두 바로 아래에 객체가 없다는 뜻입니다(하위 접두만 있는 경우도 같습니다. 백업을 한 번도 올리지 않은 서버, 또는 백업이 끝나기 전에 점검이 돈 경우). Backup 워크플로를 먼저 실행합니다. "백업 목록을 읽지 못했다(s3://버킷/kh/db/, aws 종료 코드 N)"는 `aws s3 ls`가 실패한 것입니다. 바로 위에 `aws`의 오류 글(버킷 이름은 `<bucket>`)이 나오고, 종료 코드는 그 문제 줄 안에 있습니다. `aws s3 ls`는 접두가 비면 오류 글 없이 종료 코드 1로 끝나므로, 점검은 1을 "객체 없음"으로 읽고 그 밖의 0이 아닌 코드만 "읽지 못했다"로 보고합니다(이 해석은 `lib.sh`의 `s3_list` 하나에 있고 점검과 복원이 함께 씁니다). 종료 코드 73은 `aws_masked`가 임시 파일을 만들지 못해 `aws`를 실행하지 못했다는 뜻입니다(`aws`는 73을 쓰지 않습니다).

시각의 근거: 사용량이 적은 새벽이고, 30분씩 띄워 서로 겹치지 않습니다. 백업이 먼저라 정리가 지우기 전의 상태가 백업에 남고, 점검은 백업이 끝난 뒤라 그날의 백업을 봅니다. ERP의 데모 초기화(19:00 UTC)와도 겹치지 않습니다. 백업, 정리, 배포는 서버에서 같은 `deploy.lock`을 잡아 서로 줄을 섭니다(최대 10분).

Secrets(`AWS_DEPLOY_ROLE_ARN`, `DEPLOY_INSTANCE_ID`)가 없는 저장소에서는 정기 워크플로가 실패하지 않고 건너뜁니다. 이때 경고(`::warning`)와 실행 요약에 "건너뜀"이 남으므로 성공으로만 보이지 않습니다.

## 앞단 게이트웨이와 맞춘 값

80과 443은 ERP 저장소의 nginx 게이트웨이가 받고 Host로 나눠 KH로 보냅니다. 본문 한도, 읽기 시간, 요청 제한과 nginx가 직접 내는 413과 429 응답은 그 저장소의 게이트웨이 템플릿과 배포 문서(`deploy/README.md`의 "KnowledgeHub 호스트" 절)가 정본입니다. 그 값들은 아래 KH의 값에서 나왔습니다.

| KH의 값 | 위치 |
| --- | --- |
| 파일 하나의 상한 중 가장 큰 값 25 MiB | `backend/config/limits.py`의 `UPLOAD_MAX_BYTES` |
| 묶음 하나의 최대 파일 수 50개 | `UPLOAD_BATCH_MAX_FILES` |
| gunicorn 시간 제한 240초 | `GUNICORN_TIMEOUT_SECONDS` |
| 로그인과 시연 로그인의 IP당 제한 분당 10회(기본값) | `backend/config/settings.py`의 `THROTTLE_RATES` |
| `FILE_TOO_LARGE`(413)와 `RATE_LIMITED`(429)의 `type`, `title`, `detail`, `recovery`, `code` 문구와 본문 필드(`type`, `title`, `status`, `detail`, `code`, `request_id`, `recovery`), 413의 `next_action: REPLACE_FILE` | `backend/config/problems.py`, `backend/library/documents/intake.py` |

이 값을 바꾸면 ERP 저장소의 게이트웨이 템플릿과 배포 문서를 함께 바꿉니다. 바꾼 사람이 알 수 있도록 `backend/tests/test_edge_contract.py`가 위 값을 고정합니다. 이 시험이 실패하면 값을 되돌리거나, 시험과 게이트웨이를 함께 고칩니다. 게이트웨이 쪽 한도 숫자(본문 한도, 읽기 시간, 요청 제한)는 ERP 문서가 정본이라 이 문서에 옮겨 적지 않습니다.

`Retry-After`는 맞춘 값이 아닙니다. 게이트웨이가 직접 내는 429는 게이트웨이가 정한 `Retry-After`를 붙입니다. KH 앱의 로그인 제한 429는 남은 대기 시간을, 질의 429(`QUERY_RETRY_AFTER_SECONDS`)는 그 값을 붙입니다. 이 값들은 서로 맞출 필요가 없습니다. KH 화면은 응답 헤더를 읽지 않으므로 `Retry-After`도 읽지 않습니다(`frontend/src`에 응답 헤더를 읽는 코드가 없습니다).

nginx가 내는 응답의 `request_id`는 하이픈 없는 32자 16진수여서 KH 앱이 내는 UUID 표기와 모양이 다릅니다. KH 화면은 `request_id`의 형식을 검사하지 않고 문자열이면 그대로 보여 줍니다(`frontend/src/lib/api/client.ts`의 `ApiError`).

### 응답 보안 헤더

| 응답 | 누가 붙이는가 |
| --- | --- |
| API(`/api/v1/`) | Django(`SecurityMiddleware`, `XFrameOptionsMiddleware`): `X-Content-Type-Options: nosniff`, `Referrer-Policy: same-origin`, `X-Frame-Options: DENY` |
| 화면(그 밖의 경로, 정적 파일 포함) | Next.js(`frontend/next.config.mjs`의 `headers()`): 같은 세 헤더. `/api/v1`과 `/api/v1/` 아래 경로는 빼서 rewrites로 넘긴 API 응답에 헤더가 두 번 붙지 않습니다(`/api/v10`처럼 이름만 비슷한 경로는 화면 경로입니다). KH 화면의 iframe은 `srcdoc`뿐이라 `X-Frame-Options: DENY`의 영향을 받지 않습니다 |
| 화면의 `Strict-Transport-Security` | 게이트웨이. API의 `Strict-Transport-Security`는 Django가 붙입니다(`DJANGO_HSTS_SECONDS`) |
| `Content-Security-Policy` | 없음(알려진 한계) |

## 시험

```sh
bash deploy/tests/run_all.sh   # 스택 없이: 스크립트 시험, 운영 compose 구성, 판정 함수, 템플릿 구조 (필요: docker compose, jq, curl, python3)
# 떠 있는 스택(seed_demo 뒤)에서: DB 덤프와 원본 묶음 -> (가짜 S3) -> 임시 DB 복원
bash deploy/tests/test_backup_restore_stack.sh
```

CI는 `deploy` job에서 `run_all.sh`와 운영 이미지 검사를, 백엔드 job에서 백업·복원 스택 시험을 실행합니다.

## 알려진 한계

- 서버와 AWS가 있어야만 확인되는 것은 저장소의 시험으로는 확인하지 못했습니다: 실제 S3 업로드와 내려받기, 수명 주기 만료, SSM 실행과 OIDC 역할 맡기, 서버에서의 `docker compose` 운영 기동과 재부팅 뒤 자동 기동, 실제 GHCR push와 공개 전환, edge를 거친 smoke(Host별 응답), 실제 Anthropic과 Voyage 호출, 서버의 `journalctl`과 디스크 값, CloudFormation 템플릿의 실제 생성. 첫 배포에서 처음 확인됩니다.
- 정기 워크플로가 실행하는 스크립트는 서버에 체크아웃된 마지막 배포 커밋의 것입니다. 이 워크플로를 처음 병합한 뒤 Deploy를 한 번 실행해야 서버에 스크립트가 생깁니다. 그 전에는 정기 워크플로가 "스크립트가 서버에 없다"며 실패합니다(Secrets가 있는 경우).
- smoke는 로그인 뒤 세션 쿠키 속성을 확인하지 않고, 질의 계정은 `admin-all`(관리자)입니다. 시드 질문 하나를 물을 때마다 실제 Anthropic 호출이 1건 생기며, 질의 스모크는 1건에서 최대 3건(되돌리면 최대 6건)이고 앱의 일일 생성 한도에 함께 잡힙니다.
- 공개 저장소는 60일 동안 저장소 활동이 없으면 GitHub이 정기 실행을 끕니다.
- 배포 역할은 인스턴스에서 root로 명령을 실행할 수 있습니다. `main`에 push할 수 있는 사람이 곧 서버를 바꿀 수 있는 사람입니다.
- 스냅샷과 백업은 같은 서버 디스크(스냅샷)와 S3(백업)에 있습니다. 서버 디스크는 DB, 원본 문서, 스냅샷, Docker 이미지가 함께 씁니다(점검의 디스크 문턱이 알립니다).
- 첫 배포의 `first_deploy` 방식은 질의 스모크를 건너뜁니다. 시드 뒤 `deploy/first-seed.sh`의 스모크가 같은 확인을 대신합니다.
- `Content-Security-Policy`를 어느 응답에도 붙이지 않습니다. 화면 응답의 보안 헤더는 `nosniff`, `same-origin` 레퍼러, `DENY` 프레임 정책 셋입니다.
- 컨테이너 메모리 상한(`mem_limit`)은 걸지 않습니다. 스왑이 없어 커널 OOM killer가 ERP 프로세스를 고를 수 있고, 점검이 OOM 기록으로 알립니다.
