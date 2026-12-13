"""시드 코퍼스의 방해 문서(이슈 18): 가상 회사의 생활·운영 문서 60건을 같은 틀의 문장으로 결정적으로 만든다.

손으로 쓴 핵심 문서 27건만으로는 청크가 40개 안팎이라 Recall@5가 너무 쉽고 청크 크기 비교도 의미가 없다. 이 방해 문서들은 평가 질문이 묻는 주제(구매·출장·휴가·보안·반품·재고 등)와
겹치지 않는 주제를 다루지만 신청, 승인, 기한, 한도 같은 같은 낱말과 문장 틀을 쓴다(검색이 낱말만으로 맞히지 못하게 하는 방해 문단). 글은 모두 허구다.

`python -m evaluation.corpus.build_distractors`가 파일(`files/`)과 목록(`manifest_distractors.json`)을 쓰고 PDF는 `build_pdfs`로 만든다. 시험이 커밋된 파일과 다시 만든 결과의 일치를 지킨다.
"""

import random

# (키, 제목, 물품·업무 이름, 담당 부서, 신청 도구)
TOPICS = [
    ("office-supply", "사무용품 신청 안내", "사무용품", "총무팀", "그룹웨어"),
    ("name-card", "명함 제작 안내", "명함", "총무팀", "그룹웨어"),
    ("company-car", "사내 차량 이용 안내", "업무용 차량", "총무팀", "차량 예약 시스템"),
    ("facility-repair", "시설 보수 요청 안내", "시설 보수", "시설팀", "시설 요청 메뉴"),
    ("cleaning-duty", "사무실 청소 당번 안내", "청소 당번", "총무팀", "그룹웨어"),
    ("fire-safety", "소방 안전 점검 안내", "소방 점검", "시설팀", "시설 요청 메뉴"),
    ("visitor-guide", "방문객 응대 안내", "방문객 출입", "총무팀", "방문 예약 메뉴"),
    ("mail-parcel", "우편과 택배 수발신 안내", "택배 발송", "총무팀", "그룹웨어"),
    ("translation", "문서 번역 요청 안내", "번역 요청", "기획팀", "업무 요청 메뉴"),
    ("library", "사내 도서관 이용 안내", "도서 대출", "교육팀", "도서관 시스템"),
    ("lounge", "휴게실 이용 안내", "휴게실", "총무팀", "그룹웨어"),
    ("asset-disposal", "비품 폐기 안내", "비품 폐기", "총무팀", "자산 관리 시스템"),
    ("access-card", "건물 출입 카드 안내", "출입 카드", "시설팀", "시설 요청 메뉴"),
    ("event-ops", "사내 행사 운영 안내", "행사 운영", "기획팀", "업무 요청 메뉴"),
    ("phone-guide", "전화와 내선 번호 안내", "내선 번호", "총무팀", "그룹웨어"),
    ("notice-writing", "사내 공지 작성 안내", "공지 작성", "기획팀", "공지 메뉴"),
    ("interview-guide", "채용 면접 진행 안내", "면접 일정", "인사팀", "채용 시스템"),
    ("copier", "복사기와 인쇄기 사용 안내", "복사기", "총무팀", "그룹웨어"),
    ("report-format", "프로젝트 보고서 양식 안내", "보고서 양식", "기획팀", "문서 서식 메뉴"),
    ("monthly-meeting", "월간 회의 운영 안내", "월간 회의", "기획팀", "그룹웨어"),
    ("survey", "고객 설문 운영 안내", "고객 설문", "영업지원팀", "설문 시스템"),
    ("packaging", "포장재 사용 안내", "포장재", "물류팀", "물류 시스템"),
    ("cold-storage", "냉장 보관 관리 안내", "냉장 보관", "물류팀", "물류 시스템"),
    ("display", "매장 상품 진열 안내", "상품 진열", "영업지원팀", "매장 관리 메뉴"),
    ("price-tag", "가격표 부착 안내", "가격표", "영업지원팀", "매장 관리 메뉴"),
    ("seasonal", "계절 상품 운영 안내", "계절 상품", "영업지원팀", "매장 관리 메뉴"),
    ("warehouse-safety", "물류센터 안전 수칙", "안전 수칙", "물류팀", "물류 시스템"),
    ("forklift", "지게차 운행 안내", "지게차 운행", "물류팀", "물류 시스템"),
    ("truck-check", "배송 차량 점검 안내", "배송 차량 점검", "물류팀", "차량 예약 시스템"),
    ("temperature-log", "온도 기록 관리 안내", "온도 기록", "물류팀", "물류 시스템"),
    ("pallet", "파레트 관리 안내", "파레트", "물류팀", "물류 시스템"),
    ("barcode", "바코드 라벨 발행 안내", "바코드 라벨", "물류팀", "물류 시스템"),
    ("pickup", "고객 방문 수령 안내", "방문 수령", "영업지원팀", "매장 관리 메뉴"),
    ("sample", "견본 제공 안내", "견본 제공", "영업지원팀", "업무 요청 메뉴"),
    ("promotion", "판촉물 관리 안내", "판촉물", "영업지원팀", "업무 요청 메뉴"),
    ("newsletter", "사내 소식지 안내", "소식지", "기획팀", "공지 메뉴"),
    ("name-plate", "책상 명패 안내", "명패", "총무팀", "그룹웨어"),
    ("lockers", "개인 사물함 안내", "사물함", "총무팀", "그룹웨어"),
    ("plant", "사무실 화분 관리 안내", "화분 관리", "총무팀", "그룹웨어"),
    ("recycle", "분리배출 안내", "분리배출", "시설팀", "시설 요청 메뉴"),
    ("energy", "에너지 절약 안내", "에너지 절약", "시설팀", "시설 요청 메뉴"),
    ("emergency-contact", "비상 연락망 안내", "비상 연락망", "인사팀", "그룹웨어"),
    ("onboarding-kit", "신규 입사자 준비물 안내", "입사 준비물", "인사팀", "인사 시스템"),
    ("mentoring", "멘토링 운영 안내", "멘토링", "교육팀", "교육 시스템"),
    ("language-class", "외국어 강좌 안내", "외국어 강좌", "교육팀", "교육 시스템"),
    ("proposal", "개선 제안 제도 안내", "개선 제안", "기획팀", "제안 메뉴"),
    ("archive", "문서 이관 안내", "문서 이관", "총무팀", "문서 관리 시스템"),
    ("signage", "사내 안내판 안내", "안내판", "시설팀", "시설 요청 메뉴"),
    ("microwave", "탕비실 이용 안내", "탕비실", "총무팀", "그룹웨어"),
    ("bike", "자전거 보관 안내", "자전거 보관", "시설팀", "시설 요청 메뉴"),
    ("blood-donation", "헌혈 행사 안내", "헌혈 행사", "인사팀", "그룹웨어"),
    ("shuttle", "통근 버스 안내", "통근 버스", "총무팀", "차량 예약 시스템"),
    ("label-printer", "라벨 프린터 사용 안내", "라벨 프린터", "물류팀", "물류 시스템"),
    ("handover", "업무 인수인계 안내", "인수인계", "인사팀", "인사 시스템"),
    ("weekly-report", "주간 업무 보고 안내", "주간 보고", "기획팀", "그룹웨어"),
    ("holiday-duty", "명절 당직 안내", "명절 당직", "인사팀", "그룹웨어"),
    ("customer-voice", "고객의 소리 처리 안내", "고객의 소리", "영업지원팀", "설문 시스템"),
    ("supply-delivery", "공급 일정 공유 안내", "공급 일정", "물류팀", "물류 시스템"),
    ("brand-guide", "브랜드 로고 사용 안내", "브랜드 로고", "기획팀", "문서 서식 메뉴"),
]

SECTIONS = ("1. 신청", "2. 승인과 처리", "3. 보관과 점검", "4. 문의와 예외")

APPLY = [
    "{item}{eun} 사용하려는 날의 {n}일 전까지 {tool}에서 신청한다.",
    "{item} 신청서에는 사용 목적과 사용 기간, 담당자 이름을 적는다.",
    "{team}{i} 신청 내용을 확인한 뒤 영업일 기준 {n}일 이내에 회신한다.",
    "{item}{eun} 한 번에 최대 {m}건까지 신청할 수 있다.",
    "급하게 필요한 경우에는 {tool}의 긴급 신청 칸에 사유를 적어 제출한다.",
    "신청한 내용을 바꾸려면 신청 마감 {n}시간 전까지 {tool}에서 수정한다.",
]
APPROVE = [
    "신청 내용은 요청 부서의 팀장이 먼저 확인하고 {team}{i} 최종 처리한다.",
    "{item} 처리 결과는 {tool}의 알림으로 신청자에게 전달한다.",
    "처리 기한은 접수일로부터 영업일 기준 {n}일이며 기한을 넘기면 {team}{i} 사유를 안내한다.",
    "한도를 넘는 요청은 {team} 책임자의 추가 확인을 받아야 한다.",
    "{item}{eun} 월말에 일괄 정리하며 정리 내역은 다음 달 {m}일까지 공유한다.",
    "반려된 신청은 보완한 뒤 다시 제출할 수 있고 재신청에도 같은 절차를 적용한다.",
]
KEEP = [
    "{item} 관련 기록은 {n}개월 동안 보관하고 보관 기간이 지나면 정리한다.",
    "{team}{i} 분기마다 한 번 {item} 현황을 점검하고 결과를 기록한다.",
    "점검에서 문제가 발견되면 발견한 날부터 영업일 기준 {n}일 이내에 조치한다.",
    "{item}{eun} 사용한 뒤 원래 자리에 돌려놓고 이상이 있으면 {team}에 알린다.",
    "분실이나 파손이 생기면 즉시 {team}에 알리고 경위서를 {tool}에 올린다.",
    "{item} 사용 내역은 {m}개월마다 요약해 {team} 게시판에 올린다.",
]
EXCEPT = [
    "{item}에 대한 문의는 {team}에 {tool}로 접수하고 접수 후 영업일 기준 {n}일 이내에 답변을 받는다.",
    "특별한 사정이 있어 기한을 지키기 어려우면 기한 {n}일 전까지 {team}에 알려야 한다.",
    "{item} 기준에 없는 사례는 {team}{i} 팀장 회의에서 결정하고 결정 내용을 {tool}에 공유한다.",
    "같은 요청을 한 달에 {m}번 넘게 하면 {team}{i} 사유를 확인할 수 있다.",
    "휴가나 외근으로 자리를 비우는 경우에는 대리 담당자를 {tool}에 미리 등록한다.",
    "{item} 기준은 연 1회 개정하며 개정 내용은 시행 {n}일 전에 공지한다.",
]


def _batchim(word):
    last = word.rstrip()[-1]
    code = ord(last)
    if 0xAC00 <= code <= 0xD7A3:
        return (code - 0xAC00) % 28 != 0
    return False


def _particles(word):
    jong = _batchim(word)
    return {"eun": "은" if jong else "는", "i": "이" if jong else "가"}


def _sentence(template, rng, item, team, tool):
    values = {"item": item, "team": team, "tool": tool, "n": rng.randint(2, 9), "m": rng.randint(2, 12)}
    particles = _particles(item)
    team_particles = _particles(team)
    # {eun}은 item 뒤, {i}는 team 뒤 조사다(템플릿에서 {item}{eun}, {team}{i}로만 쓴다).
    values["eun"] = particles["eun"]
    values["i"] = team_particles["i"]
    return template.format(**values)


def _doc_paragraphs(index, topic):
    key, title, item, team, tool = topic
    rng = random.Random(f"kh-distractor-{key}")
    sections = []
    for heading, bank in zip(SECTIONS, (APPLY, APPROVE, KEEP, EXCEPT), strict=True):
        picks = rng.sample(bank, 6)
        sections.append((heading, [" ".join(_sentence(t, rng, item, team, tool) for t in picks[:3]), " ".join(_sentence(t, rng, item, team, tool) for t in picks[3:])]))
    return title, sections


def markdown(topic, index):
    title, sections = _doc_paragraphs(index, topic)
    lines = [f"# {title}", ""]
    for heading, paragraphs in sections:
        lines += [f"## {heading}", ""]
        for paragraph in paragraphs:
            lines += [paragraph, ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def plain_text(topic, index):
    title, sections = _doc_paragraphs(index, topic)
    lines = [title, ""]
    for heading, paragraphs in sections:
        lines += [heading]
        lines += paragraphs
        lines += [""]
    return "\n".join(lines).rstrip("\n") + "\n"


def pdf_pages(topic, index):
    """PDF 쪽 목록: 쪽마다 문단 글자 목록. 첫 쪽의 첫 문단은 제목이다."""
    title, sections = _doc_paragraphs(index, topic)
    pages = []
    for number, (heading, paragraphs) in enumerate(sections):
        page = [title] if number == 0 else []
        pages.append(page + [heading, *paragraphs])
    return pages


# 형식과 열람 범위는 주제 순서로 정한다(60건: md 24, txt 24, pdf 12). org, 부서는 manifest 항목으로 만든다.
def plan():
    entries = []
    for index, topic in enumerate(TOPICS):
        key = f"d{index:02d}-{topic[0]}"
        fmt = ("md", "txt", "md", "txt", "pdf")[index % 5]
        if index % 10 == 9:
            org, visibility, departments, folder = "hanbit", "ORG", [], "운영"
        elif index % 10 == 8:
            org, visibility, departments, folder = "saebom", "DEPARTMENTS", ["영업팀"], "영업"
        elif index % 25 == 7:
            org, visibility, departments, folder = "saebom", "DEPARTMENTS", ["구매팀"], "구매"
        else:
            org, visibility, departments, folder = "saebom", "ORG", [], "총무"
        title = topic[1] if org == "saebom" else f"한빛유통 {topic[1]}"
        entries.append(
            {
                "key": key,
                "org": org,
                "path": f"{folder}/{title}.{fmt}",
                "file": f"{key}.{fmt}",
                "visibility": visibility,
                "departments": departments,
                "index": index,
            }
        )
    return entries


def render(entry):
    """파일 하나의 내용(md·txt는 문자열, pdf는 쪽 목록)."""
    topic = TOPICS[entry["index"]]
    fmt = entry["file"].rsplit(".", 1)[1]
    return {"md": markdown, "txt": plain_text, "pdf": pdf_pages}[fmt](topic, entry["index"])
