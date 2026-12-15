# deploy/*.sh가 함께 쓰는 함수다. source로 읽는다. 저장소(앱) 디렉터리에서 실행한다고 가정한다.
# 서버 경로 가안: 앱 /opt/knowledgehub/app, 상태 /opt/knowledgehub/state. 상태 경로는 KH_STATE_DIR로 바꾼다.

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

# 외부 edge 네트워크 이름. 기본값 portfolio-edge는 compose.prod.yaml의 기본값과 같고 ERP 쪽 세션이 정한 이름이다(2026-12-15 사용자 전달). 서버 .env의 KH_EDGE_NETWORK로 바꿀 수 있다.
edge_network() {
  local name
  name=$(setting KH_EDGE_NETWORK)
  printf '%s' "${name:-portfolio-edge}"
}

# aws를 실행하되 오류 출력(stderr)의 버킷 이름을 <bucket>으로 바꿔 내보낸다. 서버 출력은 공개 저장소의 Actions 로그에 그대로 남는다.
# aws의 종료 코드와 표준 출력은 그대로 지킨다. aws 오류 글에는 s3://<버킷>/<키>가 들어 있어서 aws를 직접 부르지 않고 이 함수로 부른다.
aws_masked() {
  local bucket errfile line code=0
  bucket=$(setting KH_BACKUP_BUCKET)
  errfile=$(mktemp)
  aws "$@" 2> "$errfile" || code=$?
  while IFS= read -r line || [ -n "$line" ]; do
    if [ -n "$bucket" ]; then line=${line//"$bucket"/<bucket>}; fi
    printf '%s\n' "$line" >&2
  done < "$errfile"
  rm -f "$errfile"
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
