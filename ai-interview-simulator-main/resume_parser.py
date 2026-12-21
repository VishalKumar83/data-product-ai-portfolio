"""
Extract plain text from an uploaded resume (PDF, DOCX or TXT).

- PDF  -> pypdf (pip install pypdf)
- DOCX -> read word/document.xml directly (no extra package needed)
- TXT  -> decoded as UTF-8
"""
import io
import re
import zipfile
from xml.etree import ElementTree

MAX_CHARS = 15000          # keep prompts within Groq token limits
MAX_BYTES = 5 * 1024 * 1024


class ResumeParseError(Exception):
    pass


def _clean(text: str) -> str:
    text = text.replace("\x00", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def _pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ResumeParseError("PDF support needs the 'pypdf' package. Run: python -m pip install pypdf "
                               "(or upload a .docx / .txt, or paste the text).")
    try:
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception as e:
        raise ResumeParseError(f"Could not read this PDF ({type(e).__name__}).")


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml")
    except Exception:
        raise ResumeParseError("Could not read this Word file. Save it as .docx or PDF and try again.")
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    root = ElementTree.fromstring(xml)
    paragraphs = []
    for p in root.iter(f"{{{ns['w']}}}p"):
        parts = [t.text or "" for t in p.iter(f"{{{ns['w']}}}t")]
        paragraphs.append("".join(parts))
    return "\n".join(paragraphs)


def extract_resume_text(filename: str, data: bytes) -> str:
    if not data:
        raise ResumeParseError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ResumeParseError("The file is larger than 5 MB.")
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        text = _pdf_text(data)
    elif name.endswith(".docx"):
        text = _docx_text(data)
    elif name.endswith((".txt", ".md")):
        text = data.decode("utf-8", errors="ignore")
    elif name.endswith(".doc"):
        raise ResumeParseError("Old .doc files aren't supported. Save it as .docx or PDF.")
    else:
        raise ResumeParseError("Please upload a PDF, DOCX or TXT file.")

    text = _clean(text)
    if len(text) < 50:
        raise ResumeParseError("Couldn't find readable text in this file. If it's a scanned PDF, "
                               "paste the text instead.")
    return text[:MAX_CHARS]
