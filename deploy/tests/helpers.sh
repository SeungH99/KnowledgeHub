# deploy/tests/test_*.sh가 함께 쓰는 보조 함수다. source로 읽는다.
# 검사 결과는 failures에 센다. 파일 끝에서 finish를 부른다.

failures=0
checks=0

check() {
  local name=$1 actual=$2 expected=$3
  checks=$((checks + 1))
  if [ "$actual" = "$expected" ]; then
    echo "통과: $name"
  else
    echo "실패: $name" >&2
    printf '  기대: %s\n  실제: %s\n' "$expected" "$actual" >&2
    failures=$((failures + 1))
  fi
}

# 문자열 안에 부분 문자열이 있는지(있으면 yes, 없으면 no) 본다.
contains() {
  case $1 in *"$2"*) echo yes ;; *) echo no ;; esac
}

finish() {
  local label=$1
  if [ "$failures" -gt 0 ]; then
    echo "$label 실패: $failures건 (검사 $checks건)" >&2
    exit 1
  fi
  echo "$label 통과 (검사 $checks건)"
}
