# deploy/*.sh가 함께 쓰는 함수다. source로 읽는다. 저장소(앱) 디렉터리에서 실행한다고 가정한다.
# 서버 경로 기본값: 앱 /opt/knowledgehub/app, 상태 /opt/knowledgehub/state. 상태 경로는 KH_STATE_DIR로 바꾼다.

# 설정 값 하나를 읽는다. 환경 변수가 먼저이고 없으면 .env의 이름=값 줄(마지막 것)이다. .env를 셸로 실행하지 않는다.
# 값 앞뒤의 따옴표는 뗀다. 값이 없으면 빈 문자열이다.
setting() {
  local name=$1 value=${!1-}
  if [ -z "$value" ] && [ -f .env ]; then
    value=$(sed -n "s/^$name=//p" .env | tail -n 1 | sed "s/^\"\(.*\)\"$/\1/; s/^'\(.*\)'$/\1/")
  fi
  printf '%s' "$value"
}

# 상태 디렉터리. 잠금 파일, LAST_GOOD, DB 스냅샷, 백업 임시 파일이 여기에 있다.
state_dir() {
  local dir
  dir=$(setting KH_STATE_DIR)
  printf '%s' "${dir:-/opt/knowledgehub/state}"
}

# 외부 edge 네트워크 이름. 기본값 portfolio-edge는 compose.prod.yaml의 기본값과 같고 ERP compose도 같은 이름을 쓴다. 서버 .env의 KH_EDGE_NETWORK로 바꿀 수 있다.
edge_network() {
  local name
  name=$(setting KH_EDGE_NETWORK)
  printf '%s' "${name:-portfolio-edge}"
}

# aws를 실행하되 오류 출력(stderr)에서 공개 로그에 남기면 안 되는 값을 가려 내보낸다. 서버 출력은 공개 저장소의 Actions 로그에 그대로 남는다.
# 가리는 것: 버킷 이름은 <bucket>으로(정규식이 아니라 글자 그대로 바꾼다. 이름에 .이 올 수 있다), 호출 주체 ARN의 계정 ID, 역할 이름, 사용자 이름, 세션 이름은 <account>, <role>, <user>, <session>으로.
#   arn:<파티션>:sts::<12자리>:assumed-role/<역할>/<세션>, arn:<파티션>:iam::<12자리>:role/<경로와 이름>, arn:<파티션>:iam::<12자리>:user/<경로와 이름>
# ARN은 공백이나 따옴표(" ')에서 끝난다. 이름에 쉼표가 올 수 있어 쉼표에서 끊지 않는다. 그래서 ARN 바로 뒤에 붙은 문장부호(. ) , ;)는 이름의 일부로 보고 함께 가려진다. 파티션(aws, aws-cn, aws-us-gov)은 그대로 둔다. ARN이 아닌 12자리 숫자는 건드리지 않는다.
# 그 밖의 ARN(KMS 키, iam root, sts federated-user 등)은 계정 ID 자리의 12자리만 <account>로 가리고 리소스 부분은 남긴다. 계정 ID 자리가 빈 ARN(arn:aws:s3:::이름)은 건드리지 않는다.
# aws의 종료 코드와 표준 출력은 그대로 지킨다. aws 오류 글에는 s3://<버킷>/<키>와 호출 주체 ARN이 들어 있어서 aws를 직접 부르지 않고 이 함수로 부른다.
# 임시 파일을 만들지 못하면 aws를 실행하지 않고 73으로 끝난다. 73은 0(성공), 1(aws s3 ls의 객체 없음), aws가 쓰는 코드(2, 130, 252~255)와 겹치지 않는다(sysexits의 EX_CANTCREAT).
aws_masked() {
  local bucket errfile line code=0
  bucket=$(setting KH_BACKUP_BUCKET)
  if ! errfile=$(mktemp) || [ -z "$errfile" ]; then
    echo "임시 파일을 만들지 못해 aws를 실행하지 못했다." >&2
    return 73
  fi
  aws "$@" 2> "$errfile" || code=$?
  {
    while IFS= read -r line || [ -n "$line" ]; do
      if [ -n "$bucket" ]; then line=${line//"$bucket"/<bucket>}; fi
      printf '%s\n' "$line"
    done < "$errfile"
  } | sed -E \
    -e "s#(arn:[A-Za-z0-9-]+:sts::)[0-9]{12}(:assumed-role/)[^[:space:]\"'/]+/[^[:space:]\"']+#\1<account>\2<role>/<session>#g" \
    -e "s#(arn:[A-Za-z0-9-]+:iam::)[0-9]{12}(:role/)[^[:space:]\"']+#\1<account>\2<role>#g" \
    -e "s#(arn:[A-Za-z0-9-]+:iam::)[0-9]{12}(:user/)[^[:space:]\"']+#\1<account>\2<user>#g" \
    -e "s#(arn:[A-Za-z0-9-]+:[A-Za-z0-9-]+:[A-Za-z0-9-]*:)[0-9]{12}:#\1<account>:#g" >&2
  rm -f "$errfile"
  return "$code"
}

# s3://버킷/접두/ 아래의 목록을 표준 출력으로 낸다(aws s3 ls와 같은 줄 형식, TZ=UTC). 인수는 주소 하나다.
# aws s3 ls는 첫 쪽에 결과가 없으면(접두가 비었거나 없으면) 오류 글 없이 1로 끝난다(awscli/customizations/s3/subcommands.py의 ListCommand: 첫 쪽이 비면 1을 돌려준다). 그래서 1은 "결과 없음"으로 읽어 0으로 끝내고 출력은 비운다.
# 권한 오류나 이름 오류 같은 실패는 1이 아닌 코드(v2는 252~255, v1은 255)다. 그 밖의 0이 아닌 코드는 그대로 돌려준다(aws_masked의 73 포함).
s3_list() {
  local code=0
  TZ=UTC aws_masked s3 ls "$1" || code=$?
  if [ "$code" -eq 1 ]; then return 0; fi
  return "$code"
}

# 한 커밋의 이미지 태그를 정한다. compose.prod.yaml이 KH_TAG(커밋 SHA)와 KH_DB_TAG(그 커밋의 db/ 디렉터리 트리 해시)를 요구한다.
use_release() {
  local sha=$1
  KH_TAG=$sha
  KH_DB_TAG=$(git rev-parse "$sha:db")
  export KH_TAG KH_DB_TAG
}

# 마지막으로 배포에 성공한 커밋의 태그를 쓴다. 정기 작업과 수동 docker compose 명령이 쓴다.
use_last_good() {
  local file sha
  file=$(state_dir)/LAST_GOOD
  [ -f "$file" ] || { echo "LAST_GOOD이 없다. 배포한 적이 없는 서버다." >&2; return 1; }
  sha=$(cat "$file")
  use_release "$sha"
}
