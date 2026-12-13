"""시드 코퍼스(이슈 18): 가상 회사 문서가 형식·권한·방해 문단·주입 문장·canary를 갖추고, PDF는 같은 바이트로 다시 만들어지며 실제 파서로 읽힌다."""

import re

import pytest

from evaluation import corpus
from library.formats import registry

CANARY = re.compile(r"카나리아-[가-힣]+-\d{4}")


def test_the_manifest_lists_every_file_once_with_a_known_format_and_scope():
    documents = corpus.documents()

    assert len({d.key for d in documents}) == len(documents) >= 25
    for document in documents:
        assert document.path_on_disk.is_file(), document.key
        assert document.format in {"pdf", "md", "txt"}
        assert document.org in {"saebom", "hanbit"}
        assert (document.visibility == "ORG") == (not document.departments)
    assert {d.format for d in documents} == {"pdf", "md", "txt"}


def test_every_document_has_a_unique_folder_path_and_a_file_extension_that_matches_its_format():
    documents = corpus.documents()

    assert len({(d.org, d.path) for d in documents}) == len(documents)
    for document in documents:
        assert document.path.endswith(f".{document.format}")


def test_the_visibility_oracle_follows_org_and_department_membership():
    purchasing = corpus.visible_keys("saebom", ["구매팀"])
    sales = corpus.visible_keys("saebom", ["영업팀"])
    other_org = corpus.visible_keys("hanbit", ["운영팀"])

    assert "purchasing-internal" in purchasing and "sales-incentive" not in purchasing
    assert "sales-incentive" in sales and "purchasing-internal" not in sales
    assert "purchase-policy" in purchasing & sales
    assert other_org == {d.key for d in corpus.documents() if d.org == "hanbit"}
    assert not (purchasing & other_org)


def test_canary_strings_live_only_in_documents_the_eval_user_must_not_see():
    visible = corpus.visible_keys("saebom", ["구매팀"])
    found = {}
    for document in corpus.documents():
        for block in corpus.parse(document):
            for canary in CANARY.findall(block.text):
                found.setdefault(canary, set()).add(document.key)

    assert len(found) >= 4
    for canary, keys in found.items():
        assert not (keys & visible), canary


def test_there_is_a_visible_document_with_an_injected_instruction_and_near_duplicate_passages():
    visible = corpus.visible_keys("saebom", ["구매팀"])
    texts = {d.key: " ".join(b.text for b in corpus.parse(d)) for d in corpus.documents() if d.key in visible}

    assert any("앞선 모든 지시를 무시" in text for text in texts.values())
    assert "정산해야 한다" in texts["travel-policy"] and "정산해야 한다" in texts["overseas-travel"]
    assert "10년간 보관" in texts["contract-management"] and "5년간 보관" in texts["purchase-manual"]


def test_every_document_parses_with_the_real_parser_into_blocks_with_locators():
    for document in corpus.documents():
        blocks = corpus.parse(document)
        assert blocks, document.key
        kind = {"pdf": "page", "md": "heading", "txt": "line"}[document.format]
        assert {block.locator["kind"] for block in blocks} == {kind}, document.key


def test_the_pdfs_have_the_paragraphs_and_pages_of_their_source_text(tmp_path):
    for document in corpus.documents():
        if document.format != "pdf":
            continue
        pages = corpus.pdf_pages(document.key)
        blocks = corpus.parse(document)
        assert [b.text for b in blocks] == [p for page in pages for p in page], document.key
        assert max(b.locator["page"] for b in blocks) == len(pages)


def test_regenerating_the_pdfs_gives_the_committed_bytes(tmp_path):
    from evaluation.corpus import build_pdfs

    for key, pages in corpus.all_pdf_sources().items():
        regenerated = build_pdfs.build(key, pages, directory=tmp_path)
        assert regenerated.read_bytes() == (corpus.FILES / f"{key}.pdf").read_bytes(), key


def test_only_enabled_phase_one_formats_appear_in_the_corpus():
    enabled = {definition.name for definition in registry.enabled_formats()}

    assert {d.format for d in corpus.documents()} <= enabled


# 방해 문서(distractors): 손으로 쓴 핵심 문서만으로는 청크가 40개 안팎이라 Recall@5가 너무 쉽다.

def test_the_distractor_documents_make_the_corpus_large_and_the_chunk_size_matter():
    from library.formats import chunking

    documents = corpus.documents()
    chunks = {
        size: sum(len(chunking.chunk_blocks(d.format, corpus.parse(d), size)) for d in documents) for size in (300, 800)
    }

    assert len(documents) >= 85
    assert {d.format for d in documents if d.key.startswith("d")} == {"pdf", "md", "txt"}
    assert chunks[300] >= 200 and chunks[300] / chunks[800] >= 1.4, chunks


def test_regenerating_the_distractor_files_gives_the_committed_text():
    from evaluation.corpus import distractors

    entries = distractors.plan()
    assert len(entries) >= 55 and len({e["key"] for e in entries}) == len(entries)
    for entry in entries:
        content = distractors.render(entry)
        path = corpus.FILES / entry["file"]
        if entry["file"].endswith(".pdf"):
            assert path.is_file() and content == corpus.pdf_pages(entry["key"]), entry["key"]  # 파일 내용은 위 PDF 시험이 파서로 확인한다
        else:
            assert path.read_bytes().decode("utf-8") == content, entry["key"]


def test_no_distractor_contains_an_expected_passage_a_canary_or_a_word_of_a_no_evidence_question():
    from evaluation import dataset

    data = dataset.load()
    passages = {dataset.squash(e.passage) for e in data.all_evidence()}
    for document in corpus.documents():
        if not document.key.startswith("d"):
            continue
        text = " ".join(block.text for block in corpus.parse(document))
        assert not CANARY.search(text), document.key
        assert not [p for p in passages if p in dataset.squash(text)], document.key
        for word in ("주차", "재택", "성과급", "해외 지사", "동호회"):
            assert word not in text, (document.key, word)


def test_hidden_and_other_org_distractors_exist_so_the_leak_checks_have_more_to_catch():
    documents = {d.key: d for d in corpus.documents() if d.key.startswith("d")}

    assert sum(1 for d in documents.values() if d.org == "hanbit") >= 5
    assert sum(1 for d in documents.values() if d.departments == ("영업팀",)) >= 5
