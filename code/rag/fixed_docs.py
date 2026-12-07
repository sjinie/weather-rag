"""고정 문서(IPCC 용어집 PDF, 기상청 날씨누리 용어 표)를 용어 하나 단위로 자른다."""
from html.parser import HTMLParser

from pypdf import PdfReader

# 쪽마다 용어 글꼴로 찍히는 머리글. 홀수 쪽과 짝수 쪽의 순서가 다르다
GLOSSARY_HEADERS = {"Annex VII Glossary", "Glossary Annex VII", "AVII"}
STUB_MAX = 200  # "See X."뿐인 참조 항목은 이보다 짧다
LEVELS = ("주의보", "경보", "중대경보")


def read_glossary_runs(path) -> list[tuple[int, str, str]]:
    """PDF 글자 조각을 (쪽, 종류, 글자)로. 용어는 BlackCn 글꼴, 쪽 번호는 BoldCn 글꼴이다."""
    runs = []
    for no, page in enumerate(PdfReader(path).pages, 1):
        def visit(text, cm, tm, font, size, no=no):
            name = str((font or {}).get("/BaseFont", ""))
            runs.append((no, "term" if "BlackCn" in name else "header" if "BoldCn" in name else "body", text))
        page.extract_text(visitor_text=visit)
    return runs


def split_glossary_runs(runs: list[tuple[int, str, str]]) -> list[tuple[str, str, int]]:
    """(용어, 정의, 용어가 시작한 쪽). 첫 용어 앞의 글과 머리글·쪽 번호, 용어집 뒤의 참고문헌은 버린다.

    정의 없이 "See X."뿐인 참조 항목(전체의 27%)도 뺀다. 검색 1순위를 차지하면 답할 내용 없이 자리만 쓴다
    ("typhoon" → "Typhoon: See Tropical cyclone."). 가리키는 항목의 본문에 그 이름이 나오므로 빼도 찾아진다.
    """
    entries, term, parts, page, last_kind = [], "", [], 0, ""

    def close():
        text = " ".join(" ".join(parts).split())
        if term and text and not (text.startswith("See ") and len(text) < STUB_MAX):
            entries.append((term, text, page))

    for no, kind, text in runs:
        if kind == "header" and text.strip() == "References":
            break
        if not text.strip() or kind == "header" or (kind == "term" and " ".join(text.split()) in GLOSSARY_HEADERS):
            continue
        if kind == "term" and last_kind == "term":
            term = f"{term} {text.strip()}"  # 한 용어가 글자 조각 여러 개로 나뉜 경우
        elif kind == "term":
            close()
            term, parts, page = text.strip(), [], no
        else:
            parts.append(text)
        last_kind = kind
    close()
    return entries


class _Tables(HTMLParser):
    """표마다 설명(caption)·머리글(thead)·본문 행을 모은다. 주석 처리된 행은 HTMLParser가 건너뛴다."""

    def __init__(self):
        super().__init__()
        self.tables, self.in_head, self.row, self.cell = [], False, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append({"caption": "", "labels": [], "rows": []})
        elif tag == "caption":
            self.cell = []
        elif tag == "thead":
            self.in_head = True
        elif tag == "tr":
            self.row = []
        elif tag in ("th", "td"):
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag == "thead":
            self.in_head = False
        elif tag == "caption" and self.cell is not None and self.tables:
            self.tables[-1]["caption"] = " ".join("".join(self.cell).split())
            self.cell = None
        elif tag in ("th", "td") and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.tables:
            if self.in_head:
                self.tables[-1]["labels"] = self.row
            else:
                self.tables[-1]["rows"].append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def split_kma_terms(html: str) -> list[tuple[str, str]]:
    """표의 첫 칸을 용어로, 나머지 칸을 '(표 설명) 머리글: 내용 / …'으로 묶는다. 내용이 '-'뿐인 칸은 뺀다.

    특보 등급 칸은 '폭염주의보: …'처럼 용어와 붙여 쓴다. '폭염: 주의보: …'로 두면 "폭염주의보 기준"이라는 검색어에
    '주의보'·'기준'이 똑같이 든 다른 특보(폭풍해일)가 1순위로 나온다. 표 설명은 그 행이 무엇의 표인지 알려 준다.
    """
    parser = _Tables()
    parser.feed(html)
    entries = []
    for table in parser.tables:
        labels = table["labels"][1:]
        context = f"({table['caption']}) " if table["caption"] else ""
        for row in table["rows"]:
            if not row:
                continue
            values = row[1:]
            parts = [f"{row[0] if label in LEVELS else ''}{label}: {v}" if label else v
                     for label, v in zip(labels + [""] * len(values), values) if v and v != "-"]
            if parts:
                entries.append((row[0], context + " / ".join(parts)))
    return entries
