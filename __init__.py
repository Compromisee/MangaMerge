#!/usr/bin/env python3
"""
MangaMerge (MM) v5.5
Fixed: chapter ordering preserved across mixed formats and threads.
"""

import os
import sys
import re
import json
import zipfile
import tempfile
import threading
import traceback
import io
import time
import shutil
import urllib.request
import urllib.parse
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import logging
import xml.etree.ElementTree as ET

try:
    from flask import Flask, request, jsonify

    HAS_FLASK = True
except ImportError:
    HAS_FLASK = False

try:
    from ebooklib import epub as epublib

    HAS_EBOOKLIB = True
except ImportError:
    HAS_EBOOKLIB = False

try:
    from PyPDF2 import PdfReader, PdfWriter, PdfMerger

    HAS_PYPDF2 = True
except ImportError:
    try:
        from pypdf import PdfReader, PdfWriter, PdfMerger

        HAS_PYPDF2 = True
    except ImportError:
        HAS_PYPDF2 = False

try:
    from PIL import Image

    HAS_PIL = True
except ImportError:
    HAS_PIL = False

logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s %(name)s %(levelname)s %(message)s')
logger = logging.getLogger("MM")

CONFIG_PATH = Path.home() / ".mangamerge.json"
HISTORY_PATH = Path.home() / ".mangamerge_history.json"
PROFILE_DIR = Path.home() / ".mangamerge_profiles"
SUPPORTED = {'.cbz', '.epub', '.pdf'}


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------
def hsize(b):
    b = int(b)
    if b < 1024: return f"{b}B"
    if b < 1048576: return f"{b / 1024:.1f}K"
    if b < 1073741824: return f"{b / 1048576:.1f}M"
    return f"{b / 1073741824:.2f}G"


def htime(s):
    if s < 60: return f"{s:.1f}s"
    return f"{int(s) // 60}m{int(s) % 60}s"


def ch_str(n):
    return str(int(n)) if n == int(n) else str(n)


def safe_name(s):
    return re.sub(r'[<>:"/\\|?*]', '_', str(s))


def timestamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_json():
    try:
        return request.get_json(force=True, silent=True) or {}
    except:
        return {}


# ---------------------------------------------------------------------------
# Chapter detection
# ---------------------------------------------------------------------------
CH_PATTERNS = [
    re.compile(r'[Cc]hapter[\s_.\-]*(\d+(?:\.\d+)?)', re.I),
    re.compile(r'[Cc]hap[\s_.\-]*(\d+(?:\.\d+)?)', re.I),
    re.compile(r'[Cc]h[\s_.\-]*(\d+(?:\.\d+)?)', re.I),
    re.compile(r'[Vv]ol(?:ume)?[\s_.\-]*\d+[\s_.\-]*[Cc]h(?:apter)?[\s_.\-]*(\d+(?:\.\d+)?)', re.I),
    re.compile(r'[Ee]p(?:isode)?[\s_.\-]*(\d+(?:\.\d+)?)', re.I),
    re.compile(r'[Pp](?:ar)?t[\s_.\-]*(\d+(?:\.\d+)?)', re.I),
    re.compile(r'(?:[Nn]o\.?|#)\s*(\d+(?:\.\d+)?)', re.I),
    re.compile(r'[Ii]ssue[\s_.\-]*(\d+(?:\.\d+)?)', re.I),
    re.compile(r'[\s_\-]+(\d{2,4})(?:[\s_.\-]|$)'),
    re.compile(r'^(\d+(?:\.\d+)?)$'),
    re.compile(r'(\d+(?:\.\d+)?)$'),
    re.compile(r'(\d+(?:\.\d+)?)'),
]


def get_ch_num(name):
    stem = Path(name).stem
    for p in CH_PATTERNS:
        m = p.search(stem)
        if m:
            try:
                return float(m.group(1))
            except:
                continue
    return 0.0


# ---------------------------------------------------------------------------
# Image helpers
# ---------------------------------------------------------------------------
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.tiff', '.tif'}
IMAGE_MIMES = {
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png',
    '.gif': 'image/gif', '.webp': 'image/webp', '.bmp': 'image/bmp',
    '.tiff': 'image/tiff', '.tif': 'image/tiff',
}


def is_image_ext(name):
    return Path(name).suffix.lower() in IMAGE_EXTS


def get_mime(name):
    return IMAGE_MIMES.get(Path(name).suffix.lower(), 'image/jpeg')


def natural_sort_key(s):
    """Sort strings with embedded numbers naturally: page2 < page10."""
    return [int(c) if c.isdigit() else c.lower()
            for c in re.split(r'(\d+)', str(s))]


def extract_images_cbz(path):
    imgs = []
    try:
        with zipfile.ZipFile(str(path), 'r') as zf:
            names = [n for n in zf.namelist() if not n.endswith('/') and is_image_ext(n)]
            names.sort(key=natural_sort_key)
            for n in names:
                imgs.append((Path(n).name, zf.read(n)))
    except Exception as e:
        logger.warning(f"CBZ read error {path}: {e}")
    return imgs


def extract_images_epub(path):
    imgs = []
    if not HAS_EBOOKLIB:
        return imgs
    try:
        book = epublib.read_epub(str(path))
        items = [(Path(it.get_name()).name, it.get_content())
                 for it in book.get_items() if it.get_type() == 3]
        items.sort(key=lambda x: natural_sort_key(x[0]))
        imgs = items
    except Exception as e:
        logger.warning(f"EPUB read error {path}: {e}")
    return imgs


def extract_images_pdf(path):
    imgs = []
    if not HAS_PYPDF2:
        return imgs
    try:
        reader = PdfReader(str(path))
        idx = 0
        for page in reader.pages:
            if hasattr(page, 'images'):
                for img in page.images:
                    name = getattr(img, 'name', f"p{idx:06d}.png")
                    imgs.append((name, img.data))
                    idx += 1
    except Exception as e:
        logger.warning(f"PDF read error {path}: {e}")
    return imgs


def extract_images_chapter(ch):
    if ch.ext == '.cbz':
        return extract_images_cbz(ch.path)
    elif ch.ext == '.epub':
        return extract_images_epub(ch.path)
    elif ch.ext == '.pdf':
        return extract_images_pdf(ch.path)
    return []


def images_to_pil(imgs):
    if not HAS_PIL:
        return []
    result = []
    for name, data in imgs:
        try:
            im = Image.open(io.BytesIO(data))
            if im.mode == 'RGBA':
                bg = Image.new('RGB', im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[3])
                im = bg
            elif im.mode != 'RGB':
                im = im.convert('RGB')
            result.append(im)
        except:
            pass
    return result


def images_to_pdf_bytes(imgs):
    if not HAS_PIL:
        return None
    pil = images_to_pil(imgs)
    if not pil:
        return None
    buf = io.BytesIO()
    pil[0].save(buf, 'PDF', save_all=True,
                append_images=pil[1:] if len(pil) > 1 else [])
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Open Library API
# ---------------------------------------------------------------------------
OL_SEARCH = "https://openlibrary.org/search.json"
OL_WORKS = "https://openlibrary.org"
OL_COVERS = "https://covers.openlibrary.org"
OL_TRENDING = "https://openlibrary.org/trending/daily.json"


@dataclass
class BookMeta:
    title: str = ""
    author: str = ""
    description: str = ""
    publisher: str = ""
    year: str = ""
    language: str = "en"
    isbn: str = ""
    subjects: List[str] = field(default_factory=list)
    cover_id: str = ""
    cover_url: str = ""
    cover_data: bytes = b""
    ol_key: str = ""
    series: str = ""
    page_count: str = ""

    def to_dict(self):
        d = {k: v for k, v in self.__dict__.items() if k != 'cover_data'}
        d['has_cover'] = len(self.cover_data) > 0
        d['cover_size'] = len(self.cover_data)
        return d

    def summary(self):
        lines = []
        for k in ['title', 'author', 'year', 'publisher', 'isbn', 'language', 'series']:
            v = getattr(self, k, '')
            if v:
                lines.append(f"{k}: {v}")
        if self.subjects:
            lines.append(f"subjects: {', '.join(self.subjects[:5])}")
        if self.description:
            lines.append(f"description: {self.description[:300]}")
        if self.cover_url:
            lines.append(f"cover: {self.cover_url}")
        return "\n".join(lines)


def ol_get(url, timeout=10):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MangaMerge/5.5"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))
    except:
        return None


def ol_bytes(url, timeout=15):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "MangaMerge/5.5"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except:
        return b""


def search_books_api(query, limit=15):
    params = urllib.parse.urlencode({
        "q": query, "limit": limit,
        "fields": "key,title,author_name,first_publish_year,publisher,isbn,"
                  "subject,cover_i,language,number_of_pages_median"})
    data = ol_get(f"{OL_SEARCH}?{params}")
    if not data or "docs" not in data:
        return []
    results = []
    for d in data["docs"]:
        ci = d.get("cover_i")
        m = BookMeta(
            title=d.get("title", "") or "",
            author=", ".join(d.get("author_name", [])[:3]),
            year=str(d.get("first_publish_year", "") or ""),
            publisher=", ".join(d.get("publisher", [])[:2]),
            isbn=(d.get("isbn", [""])[0] if d.get("isbn") else ""),
            language=", ".join(d.get("language", ["en"])[:3]),
            subjects=[str(s) for s in d.get("subject", [])[:8]],
            cover_id=str(ci) if ci else "",
            ol_key=d.get("key", "") or "",
            page_count=str(d.get("number_of_pages_median", "") or ""))
        if m.cover_id and m.cover_id not in ("", "None", "0"):
            m.cover_url = f"{OL_COVERS}/b/id/{m.cover_id}-L.jpg"
        results.append(m)
    return results


def fetch_desc_api(key):
    if not key:
        return ""
    data = ol_get(f"{OL_WORKS}{key}.json")
    if not data:
        return ""
    d = data.get("description", "")
    if isinstance(d, dict):
        d = d.get("value", "")
    return str(d)[:1000]


def fetch_trending_api(limit=20):
    data = ol_get(f"{OL_TRENDING}?limit={limit}")
    if not data or "works" not in data:
        return []
    results = []
    for w in data.get("works", []):
        ci = w.get("cover_id")
        m = BookMeta(
            title=w.get("title", "") or "",
            author=", ".join(a.get("name", "") for a in w.get("authors", [])[:3]),
            year=str(w.get("first_publish_year", "") or ""),
            cover_id=str(ci) if ci else "",
            ol_key=w.get("key", "") or "")
        if m.cover_id and m.cover_id not in ("", "None", "0"):
            m.cover_url = f"{OL_COVERS}/b/id/{m.cover_id}-L.jpg"
        results.append(m)
    return results


def dl_cover_api(meta):
    if not meta.cover_url:
        return b""
    data = ol_bytes(meta.cover_url)
    meta.cover_data = data
    return data


# ---------------------------------------------------------------------------
# Metadata I/O
# ---------------------------------------------------------------------------
def build_comic_info(meta):
    root = ET.Element("ComicInfo")
    fields = {
        "Title": meta.title, "Series": meta.series or meta.title,
        "Writer": meta.author, "Publisher": meta.publisher, "Year": meta.year,
        "Summary": meta.description,
        "LanguageISO": (meta.language.split(",")[0].strip() if meta.language else "en"),
        "Genre": ", ".join(meta.subjects[:5]), "PageCount": meta.page_count}
    if meta.ol_key:
        fields["Web"] = f"https://openlibrary.org{meta.ol_key}"
    for tag, val in fields.items():
        if val:
            el = ET.SubElement(root, tag)
            el.text = str(val)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding='unicode')


def write_cbz_meta(path, meta, add_cover=True, rename_file=False):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))
    tmp = Path(tempfile.mktemp(suffix='.cbz'))
    try:
        with zipfile.ZipFile(str(path), 'r') as zi:
            with zipfile.ZipFile(str(tmp), 'w', zipfile.ZIP_STORED) as zo:
                if add_cover and meta.cover_data:
                    ext = '.png' if meta.cover_data[:4] == b'\x89PNG' else '.jpg'
                    zo.writestr(f"00000_cover{ext}", meta.cover_data)
                for n in sorted(zi.namelist()):
                    if n.lower() != 'comicinfo.xml':
                        zo.writestr(n, zi.read(n))
                zo.writestr("ComicInfo.xml", build_comic_info(meta))
        shutil.move(str(tmp), str(path))
        if rename_file and meta.title:
            new = path.parent / f"{safe_name(meta.title)}{path.suffix}"
            if new != path and not new.exists():
                path.rename(new)
                return new
        return path
    except:
        if tmp.exists():
            tmp.unlink()
        raise


def write_epub_meta(path, meta, add_cover=True, rename_file=False):
    if not HAS_EBOOKLIB:
        raise RuntimeError("ebooklib required")
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))
    book = epublib.read_epub(str(path))
    if meta.title: book.set_title(meta.title)
    if meta.author: book.add_author(meta.author)
    if meta.language: book.set_language(meta.language.split(",")[0].strip())
    if meta.description: book.add_metadata('DC', 'description', meta.description)
    if meta.publisher: book.add_metadata('DC', 'publisher', meta.publisher)
    if meta.year: book.add_metadata('DC', 'date', meta.year)
    if meta.isbn: book.set_identifier(f"isbn:{meta.isbn}")
    for s in meta.subjects[:5]:
        book.add_metadata('DC', 'subject', s)
    if add_cover and meta.cover_data:
        ext = '.png' if meta.cover_data[:4] == b'\x89PNG' else '.jpg'
        book.set_cover(f'images/cover{ext}', meta.cover_data)
        cp = epublib.EpubHtml(title='Cover', file_name='cover.xhtml', lang='en')
        cp.set_content(
            f'<html><body style="margin:0;text-align:center">'
            f'<img src="images/cover{ext}" style="max-width:100%;max-height:100vh"/>'
            f'</body></html>')
        book.add_item(cp)
        book.spine = [cp] + list(book.spine)
    epublib.write_epub(str(path), book, {})
    if rename_file and meta.title:
        new = path.parent / f"{safe_name(meta.title)}{path.suffix}"
        if new != path and not new.exists():
            path.rename(new)
            return new
    return path


def read_cbz_meta(path):
    m = BookMeta()
    try:
        with zipfile.ZipFile(str(path), 'r') as z:
            for n in z.namelist():
                if n.lower() == 'comicinfo.xml':
                    root = ET.fromstring(z.read(n).decode('utf-8', errors='replace'))
                    m.title = root.findtext('Title', '')
                    m.author = root.findtext('Writer', '')
                    m.description = root.findtext('Summary', '')
                    m.publisher = root.findtext('Publisher', '')
                    m.year = root.findtext('Year', '')
                    m.language = root.findtext('LanguageISO', 'en')
                    m.series = root.findtext('Series', '')
                    m.page_count = root.findtext('PageCount', '')
                    g = root.findtext('Genre', '')
                    if g:
                        m.subjects = [x.strip() for x in g.split(',')]
                    break
    except:
        pass
    return m


def read_epub_meta(path):
    m = BookMeta()
    if not HAS_EBOOKLIB:
        return m
    try:
        b = epublib.read_epub(str(path))
        t = b.get_metadata('DC', 'title')
        if t: m.title = t[0][0]
        c = b.get_metadata('DC', 'creator')
        if c: m.author = c[0][0]
        d = b.get_metadata('DC', 'description')
        if d: m.description = d[0][0]
        p = b.get_metadata('DC', 'publisher')
        if p: m.publisher = p[0][0]
        dt = b.get_metadata('DC', 'date')
        if dt: m.year = dt[0][0]
        la = b.get_metadata('DC', 'language')
        if la: m.language = la[0][0]
        s = b.get_metadata('DC', 'subject')
        if s: m.subjects = [x[0] for x in s]
    except:
        pass
    return m


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------
@dataclass
class Chapter:
    path: Path
    num: float
    ext: str
    size: int = 0

    def __post_init__(self):
        self.path = Path(self.path)
        if self.size == 0 and self.path.exists():
            try:
                self.size = self.path.stat().st_size
            except:
                pass

    def to_dict(self):
        return {
            "name": self.path.name, "num": self.num,
            "ext": self.ext, "size": self.size, "path": str(self.path)}


@dataclass
class Book:
    name: str
    folder: Path
    chapters: List[Chapter] = field(default_factory=list)

    def __post_init__(self):
        self.folder = Path(self.folder)

    def sort(self):
        """Sort chapters by number, then by filename for ties."""
        self.chapters.sort(key=lambda c: (c.num, natural_sort_key(c.path.name)))

    @property
    def total_size(self):
        return sum(c.size for c in self.chapters)

    @property
    def format_summary(self):
        counts = {}
        for c in self.chapters:
            counts[c.ext] = counts.get(c.ext, 0) + 1
        return ", ".join(f"{e}({counts[e]})" for e in sorted(counts))

    def to_dict(self):
        return {
            "name": self.name, "folder": str(self.folder),
            "chapters": [c.to_dict() for c in self.chapters],
            "total_size": self.total_size, "count": len(self.chapters),
            "formats": self.format_summary}


# ---------------------------------------------------------------------------
# Missing chapter detection
# ---------------------------------------------------------------------------
@dataclass
class MissingInfo:
    book_name: str
    folder: str
    existing: List[float]
    missing: List[float]
    gaps: List[Tuple[float, float]]
    first: float
    last: float
    total_expected: int
    total_found: int
    percent_complete: float

    def to_dict(self):
        return {
            "book": self.book_name, "folder": self.folder,
            "existing": self.existing, "missing": self.missing,
            "gaps": [{"from": g[0], "to": g[1], "count": int(g[1] - g[0] + 1)} for g in self.gaps],
            "first": self.first, "last": self.last,
            "total_expected": self.total_expected,
            "total_found": self.total_found,
            "percent_complete": round(self.percent_complete, 1),
            "missing_count": len(self.missing)}


def detect_missing(book, assume_start_1=True):
    if not book.chapters or len(book.chapters) < 2:
        return None
    int_nums = sorted(set(int(c.num) for c in book.chapters if c.num == int(c.num)))
    if len(int_nums) < 2:
        return None
    first = 1 if (assume_start_1 and int_nums[0] > 1) else int_nums[0]
    last = int_nums[-1]
    expected = set(range(first, last + 1))
    found = set(int_nums)
    missing = sorted(expected - found)
    if not missing:
        return None
    gaps = []
    gs = missing[0]
    ge = missing[0]
    for m in missing[1:]:
        if m == ge + 1:
            ge = m
        else:
            gaps.append((float(gs), float(ge)))
            gs = m
            ge = m
    gaps.append((float(gs), float(ge)))
    te = len(expected)
    tf = len(found)
    return MissingInfo(
        book_name=book.name, folder=str(book.folder),
        existing=sorted(float(n) for n in found),
        missing=[float(m) for m in missing], gaps=gaps,
        first=float(first), last=float(last),
        total_expected=te, total_found=tf,
        percent_complete=(tf / te * 100) if te > 0 else 100)


def analyze_all_books(books, assume_start_1=True):
    results = []
    for b in books:
        info = detect_missing(b, assume_start_1=assume_start_1)
        if info:
            results.append(info)
    results.sort(key=lambda r: len(r.missing), reverse=True)
    return results


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------
def scan_folder(root_path, recursive=True, min_ch=1, exts=None):
    root_path = Path(root_path).resolve()
    if not root_path.exists() or not root_path.is_dir():
        return []
    exts = exts or SUPPORTED
    books = []
    seen = set()

    def process(dp):
        dp = Path(dp).resolve()
        key = str(dp)
        if key in seen:
            return
        seen.add(key)
        try:
            entries = list(dp.iterdir())
        except:
            return
        chs = []
        for f in entries:
            if f.is_file() and f.suffix.lower() in exts:
                try:
                    chs.append(Chapter(
                        path=f, num=get_ch_num(f.name), ext=f.suffix.lower()))
                except:
                    pass
        if len(chs) >= min_ch:
            b = Book(name=dp.name or str(dp), folder=dp, chapters=chs)
            b.sort()
            books.append(b)

    if recursive:
        for dirpath, _, _ in os.walk(str(root_path)):
            process(dirpath)
    else:
        process(root_path)
        try:
            for item in sorted(root_path.iterdir()):
                if item.is_dir():
                    process(item)
        except:
            pass
    books.sort(key=lambda b: b.name.lower())
    return books


# ---------------------------------------------------------------------------
# Name formats
# ---------------------------------------------------------------------------
DEFAULT_FMT = "{bookname} Ch{start_pad}-{end_pad}"
PRESETS = {
    "BookName Ch001-010": "{bookname} Ch{start_pad}-{end_pad}",
    "BookName/Ch001-010/BookName Ch001-010":
        "{bookname}/Ch{start_pad}-{end_pad}/{bookname} Ch{start_pad}-{end_pad}",
    "BookName Vol01": "{bookname} Vol{vol_pad}",
    "BookName Chapters 1-10": "{bookname} Chapters {start}-{end}",
    "[BookName] Ch.001-010": "[{bookname}] Ch.{start_pad}-{end_pad}",
    "BookName - Volume 01": "{bookname} - Volume {vol_pad}",
}


def fmt_name(fmt, book, s, e, vi, tv, cc):
    si = int(s) if s == int(s) else s
    ei = int(e) if e == int(e) else e
    r = {
        'bookname': book, 'start': ch_str(s), 'end': ch_str(e),
        'start_pad': str(int(si)).zfill(3) if isinstance(si, int) else ch_str(s),
        'end_pad': str(int(ei)).zfill(3) if isinstance(ei, int) else ch_str(e),
        'start_pad4': str(int(si)).zfill(4) if isinstance(si, int) else ch_str(s),
        'end_pad4': str(int(ei)).zfill(4) if isinstance(ei, int) else ch_str(e),
        'count': str(cc), 'vol': str(vi + 1),
        'vol_pad': str(vi + 1).zfill(2), 'total_vols': str(tv)}
    result = fmt
    for k, v in r.items():
        result = result.replace('{' + k + '}', v)
    return result


# ---------------------------------------------------------------------------
# Merge engines - ORDER GUARANTEED
#
# Key fix: each chapter gets a sequential position index (ch_pos)
# assigned BEFORE any merging. The internal filenames use
# ch_pos (6 digits) + page index (6 digits) so that chapters
# always appear in the correct reading order regardless of
# input format, thread timing, or zip entry ordering.
# ---------------------------------------------------------------------------

def _chapter_prefix(ch_pos):
    """
    Generate a sortable directory prefix for a chapter position.
    ch_pos is 0-based sequential index of the chapter within
    the volume being merged. This guarantees reading order.
    """
    return f"{ch_pos:06d}"


def merge_to_cbz(chapters, out_path, log_fn=None):
    """Merge chapters into CBZ, preserving numerical chapter order."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # Sort chapters by number before processing
    ordered = sorted(chapters, key=lambda c: (c.num, natural_sort_key(c.path.name)))

    with zipfile.ZipFile(str(out_path), 'w', zipfile.ZIP_STORED) as oz:
        for ch_pos, ch in enumerate(ordered):
            if log_fn:
                log_fn(f"    + [{ch_pos + 1}/{len(ordered)}] "
                       f"ch{ch_str(ch.num)} {ch.path.name} ({ch.ext})")

            prefix = _chapter_prefix(ch_pos)
            imgs = extract_images_chapter(ch)

            if not imgs:
                # EPUB with no images: include HTML
                if ch.ext == '.epub' and HAS_EBOOKLIB:
                    try:
                        for idx, item in enumerate(
                                it for it in epublib.read_epub(str(ch.path)).get_items()
                                if it.get_type() == 9):
                            ct = item.get_content()
                            if isinstance(ct, bytes):
                                ct = ct.decode('utf-8', errors='replace')
                            oz.writestr(f"{prefix}/{idx:06d}.html", ct)
                    except:
                        pass
                continue

            for page_idx, (name, data) in enumerate(imgs):
                ext = Path(name).suffix or '.jpg'
                # Filename format: CHAPTERPOS/PAGEINDEX.ext
                # This guarantees correct order when extracted
                fname = f"{prefix}/{page_idx:06d}{ext}"
                oz.writestr(fname, data)

        if log_fn:
            total_entries = sum(1 for n in oz.namelist() if not n.endswith('/'))
            log_fn(f"    CBZ: {total_entries} entries, "
                   f"{len(ordered)} chapters in order")


def merge_to_epub(chapters, out_path, log_fn=None):
    """Merge chapters into EPUB, preserving numerical chapter order."""
    if not HAS_EBOOKLIB:
        raise RuntimeError("ebooklib required")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    ordered = sorted(chapters, key=lambda c: (c.num, natural_sort_key(c.path.name)))

    mb = epublib.EpubBook()
    mb.set_identifier(f'mm-{int(time.time())}')
    mb.set_title(out_path.stem)
    mb.set_language('en')
    spine = ['nav']
    toc = []

    for ch_pos, ch in enumerate(ordered):
        if log_fn:
            log_fn(f"    + [{ch_pos + 1}/{len(ordered)}] "
                   f"ch{ch_str(ch.num)} {ch.path.name} ({ch.ext})")

        label = f"Chapter {ch_str(ch.num)}"
        uid_prefix = f"c{ch_pos:04d}"

        if ch.ext == '.epub':
            try:
                bk = epublib.read_epub(str(ch.path))
                # Assets
                for item in bk.get_items():
                    if item.get_type() in (2, 3):
                        mb.add_item(epublib.EpubItem(
                            uid=f"{uid_prefix}_{item.get_id()}",
                            file_name=f"{uid_prefix}_{item.get_name()}",
                            media_type=item.media_type,
                            content=item.get_content()))
                # Documents
                docs = [it for it in bk.get_items() if it.get_type() == 9]
                for j, item in enumerate(docs):
                    fn = f"{uid_prefix}_p{j}.xhtml"
                    ct = item.get_content()
                    if isinstance(ct, bytes):
                        ct = ct.decode('utf-8', errors='replace')
                    ni = epublib.EpubHtml(
                        title=label, file_name=fn, lang='en')
                    ni.set_content(ct)
                    mb.add_item(ni)
                    spine.append(ni)
                if docs:
                    toc.append(epublib.Link(
                        f"{uid_prefix}_p0.xhtml", label, uid_prefix))
            except Exception as e:
                if log_fn:
                    log_fn(f"    [WARN] EPUB error: {e}")
        else:
            imgs = extract_images_chapter(ch)
            if imgs:
                xhtml = '<html><body>'
                for j, (name, data) in enumerate(imgs):
                    ext = Path(name).suffix.lower() or '.jpg'
                    mt = get_mime(name)
                    img_name = f"{uid_prefix}_i{j:04d}{ext}"
                    mb.add_item(epublib.EpubItem(
                        uid=f"{uid_prefix}_i{j:04d}",
                        file_name=f"img/{img_name}",
                        media_type=mt, content=data))
                    xhtml += (f'<div><img src="img/{img_name}" '
                              f'style="max-width:100%"/></div>\n')
                xhtml += '</body></html>'
                pg = epublib.EpubHtml(
                    title=label, file_name=f"{uid_prefix}.xhtml", lang='en')
                pg.set_content(xhtml)
                mb.add_item(pg)
                spine.append(pg)
                toc.append(epublib.Link(
                    f"{uid_prefix}.xhtml", label, uid_prefix))
            else:
                if log_fn:
                    log_fn(f"    [WARN] No images from {ch.path.name}")

    mb.toc = toc
    mb.spine = spine
    mb.add_item(epublib.EpubNcx())
    mb.add_item(epublib.EpubNav())
    epublib.write_epub(str(out_path), mb, {})

    if log_fn:
        log_fn(f"    EPUB: {len(ordered)} chapters in order")


def merge_to_pdf(chapters, out_path, log_fn=None):
    """Merge chapters into PDF, preserving numerical chapter order."""
    if not HAS_PYPDF2:
        raise RuntimeError("PyPDF2 required")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    ordered = sorted(chapters, key=lambda c: (c.num, natural_sort_key(c.path.name)))

    merger = PdfMerger()
    temps = []

    try:
        for ch_pos, ch in enumerate(ordered):
            if log_fn:
                log_fn(f"    + [{ch_pos + 1}/{len(ordered)}] "
                       f"ch{ch_str(ch.num)} {ch.path.name} ({ch.ext})")

            if ch.ext == '.pdf':
                try:
                    merger.append(str(ch.path))
                except Exception as e:
                    if log_fn:
                        log_fn(f"    [WARN] PDF error: {e}")
            else:
                imgs = extract_images_chapter(ch)
                if not imgs:
                    if log_fn:
                        log_fn(f"    [WARN] No images from {ch.path.name}")
                    continue
                pdf_data = images_to_pdf_bytes(imgs)
                if pdf_data:
                    fd, tp = tempfile.mkstemp(suffix='.pdf')
                    os.close(fd)
                    with open(tp, 'wb') as f:
                        f.write(pdf_data)
                    temps.append(tp)
                    try:
                        merger.append(tp)
                    except Exception as e:
                        if log_fn:
                            log_fn(f"    [WARN] Temp PDF error: {e}")

        merger.write(str(out_path))
        merger.close()

        if log_fn:
            log_fn(f"    PDF: {len(ordered)} chapters in order")
    finally:
        for t in temps:
            try:
                os.unlink(t)
            except:
                pass


# ---------------------------------------------------------------------------
# Split + Task + Execution
# ---------------------------------------------------------------------------
def split_count(chs, n):
    if n <= 0: n = 1
    if n >= len(chs): return [[c] for c in chs]
    t = len(chs);
    b = t // n;
    r = t % n
    vols = [];
    i = 0
    for v in range(n):
        s = b + (1 if v < r else 0)
        vols.append(chs[i:i + s])
        i += s
    return vols


def split_per(chs, per):
    per = max(1, int(per))
    return [chs[i:i + per] for i in range(0, len(chs), per)]


def split_size(chs, mb):
    mx = int(mb * 1048576)
    vols = [];
    cur = [];
    cs = 0
    for c in chs:
        if cur and cs + c.size > mx:
            vols.append(cur);
            cur = [];
            cs = 0
        cur.append(c);
        cs += c.size
    if cur: vols.append(cur)
    return vols


@dataclass
class MergeTask:
    book: Book;
    n_out: int;
    out_dir: Path;
    out_fmt: str;
    name_fmt: str
    split_mode: str = "count";
    split_val: float = 1;
    delete_src: bool = False
    dry_run: bool = False;
    verify: bool = False;
    skip_existing: bool = False
    meta: Optional[BookMeta] = None;
    add_cover: bool = False;
    backup: bool = False


@dataclass
class MergeResult:
    name: str;
    ok: bool = True;
    vols: int = 0;
    files: int = 0
    out_paths: List[Path] = field(default_factory=list)
    deleted: int = 0;
    errors: List[str] = field(default_factory=list)
    skipped: int = 0;
    out_size: int = 0;
    elapsed: float = 0
    input_formats: str = ""

    def to_dict(self):
        return {
            "name": self.name, "ok": self.ok, "vols": self.vols,
            "files": self.files, "deleted": self.deleted,
            "errors": self.errors, "skipped": self.skipped,
            "out_size": self.out_size, "elapsed": self.elapsed,
            "input_formats": self.input_formats}


def run_merge_task(task, log_fn=None, verbose=True):
    """
    Execute a single merge task.

    ORDERING FIX: chapters are sorted by number at THREE levels:
    1. Book.sort() when chapters are first discovered
    2. split_* functions preserve input order (they slice, don't reorder)
    3. merge_to_* functions re-sort by (num, name) before writing

    This means even if ThreadPoolExecutor runs tasks in arbitrary order,
    each individual task's output has chapters in the correct sequence.
    Multi-threading is per-BOOK, not per-chapter, so chapter order
    within a single book is never affected by threading.
    """
    t0 = time.time()
    bk = task.book
    res = MergeResult(name=bk.name)
    exts = sorted(set(c.ext for c in bk.chapters))
    res.input_formats = " ".join(exts)

    if not bk.chapters:
        res.ok = False
        res.errors.append("No chapters")
        return res

    # CRITICAL: re-sort chapters before splitting
    # This ensures split slices preserve order
    bk.sort()

    is_mixed = len(exts) > 1
    pre = "[DRY] " if task.dry_run else ""

    if log_fn:
        ch_nums = [ch_str(c.num) for c in bk.chapters]
        log_fn(f"{pre}[{bk.name}] {len(bk.chapters)} ch "
               f"({bk.format_summary}) -> {task.out_fmt}"
               f"{' [MIXED]' if is_mixed else ''}")
        log_fn(f"  Chapter order: {', '.join(ch_nums[:20])}"
               f"{'...' if len(ch_nums) > 20 else ''}")

    # Split preserves input order since we just sorted
    if task.split_mode == "size":
        vols = split_size(bk.chapters, task.split_val)
    elif task.split_mode == "per_vol":
        vols = split_per(bk.chapters, task.split_val)
    else:
        vols = split_count(bk.chapters, task.n_out)

    tv = len(vols)
    src = set()

    for vi, vc in enumerate(vols):
        # Verify volume is in order
        vol_nums = [c.num for c in vc]
        if vol_nums != sorted(vol_nums):
            logger.warning(f"Volume {vi} chapters out of order, re-sorting")
            vc = sorted(vc, key=lambda c: (c.num, natural_sort_key(c.path.name)))

        s, e = vc[0].num, vc[-1].num
        rn = fmt_name(task.name_fmt, bk.name, s, e, vi, tv, len(vc))
        op = Path(task.out_dir) / f"{rn}{task.out_fmt}"
        ve = sorted(set(c.ext for c in vc))
        ves = "+".join(ve) if len(ve) > 1 else ve[0]

        if task.skip_existing and op.exists():
            if log_fn:
                log_fn(f"  {pre}[SKIP] {op.name}")
            res.skipped += 1
            continue

        if log_fn:
            vol_ch_str = ", ".join(ch_str(c.num) for c in vc[:10])
            if len(vc) > 10:
                vol_ch_str += f"...+{len(vc) - 10} more"
            log_fn(f"  {pre}Vol {vi + 1}/{tv}: "
                   f"Ch.{ch_str(s)}-{ch_str(e)} ({len(vc)}f {ves})"
                   f" -> {op.name}")
            log_fn(f"    Order: [{vol_ch_str}]")

        for c in vc:
            src.add(c.path)

        if task.dry_run:
            res.vols += 1
            res.files += len(vc)
            res.out_paths.append(op)
            continue

        try:
            pcb = log_fn if verbose else None
            if task.out_fmt == '.cbz':
                merge_to_cbz(vc, op, pcb)
            elif task.out_fmt == '.epub':
                merge_to_epub(vc, op, pcb)
            elif task.out_fmt == '.pdf':
                merge_to_pdf(vc, op, pcb)

            if task.meta and op.exists():
                try:
                    if task.out_fmt == '.cbz':
                        write_cbz_meta(op, task.meta, add_cover=task.add_cover)
                    elif task.out_fmt == '.epub':
                        write_epub_meta(op, task.meta, add_cover=task.add_cover)
                except Exception as e:
                    if log_fn:
                        log_fn(f"  [WARN] Metadata: {e}")

            if op.exists():
                osz = op.stat().st_size
                if task.verify and osz == 0:
                    res.errors.append(f"Empty: {op.name}")
                else:
                    res.out_size += osz

            res.vols += 1
            res.files += len(vc)
            res.out_paths.append(op)
            if log_fn:
                log_fn(f"  [OK] {op.name} "
                       f"({hsize(op.stat().st_size) if op.exists() else '?'})")
        except Exception as ex:
            if log_fn:
                log_fn(f"  [FAIL] {op.name}: {ex}")
            res.errors.append(str(ex))
            res.ok = False

    if task.delete_src and not task.dry_run and res.ok:
        if task.backup:
            bak = Path(task.out_dir) / "_backups"
            bak.mkdir(parents=True, exist_ok=True)
            for sp in src:
                try:
                    shutil.copy2(str(sp), str(bak / sp.name))
                except:
                    pass
        for sp in src:
            try:
                sp.unlink()
                res.deleted += 1
            except:
                pass

    res.elapsed = time.time() - t0
    return res


# ---------------------------------------------------------------------------
# History + Profiles
# ---------------------------------------------------------------------------
class History:
    def __init__(self):
        self.entries = []
        try:
            if HISTORY_PATH.exists():
                self.entries = json.loads(HISTORY_PATH.read_text())
        except:
            pass

    def save(self):
        try:
            HISTORY_PATH.write_text(json.dumps(self.entries[-200:], indent=2))
        except:
            pass

    def add(self, r):
        self.entries.append({
            "time": timestamp(), "name": r.name, "ok": r.ok,
            "vols": r.vols, "files": r.files,
            "elapsed": round(r.elapsed, 2), "out_size": r.out_size,
            "deleted": r.deleted, "errors": r.errors,
            "formats": r.input_formats})
        self.save()


history = History()


class Profiles:
    @staticmethod
    def save(n, c):
        PROFILE_DIR.mkdir(exist_ok=True)
        (PROFILE_DIR / f"{safe_name(n)}.json").write_text(json.dumps(c, indent=2))

    @staticmethod
    def load(n):
        p = PROFILE_DIR / f"{safe_name(n)}.json"
        return json.loads(p.read_text()) if p.exists() else {}

    @staticmethod
    def list_all():
        return sorted(p.stem for p in PROFILE_DIR.glob("*.json")) if PROFILE_DIR.exists() else []

    @staticmethod
    def delete(n):
        p = PROFILE_DIR / f"{safe_name(n)}.json"
        if p.exists():
            p.unlink()


# ---------------------------------------------------------------------------
# App State
# ---------------------------------------------------------------------------
class AppState:
    def __init__(self):
        self.books: List[Book] = []
        self.log_lines: List[str] = []
        self.running = False
        self.cancel_event = threading.Event()
        self.results: List[MergeResult] = []
        self.progress = 0.0
        self.status = "idle"
        self.selected_meta: Optional[BookMeta] = None
        self.search_results: List[BookMeta] = []
        self.config = self._load_cfg()
        self.lock = threading.Lock()
        self.batch_files: List[Path] = []
        self.missing_data: List[MissingInfo] = []

    def _load_cfg(self):
        try:
            if CONFIG_PATH.exists():
                return json.loads(CONFIG_PATH.read_text())
        except:
            pass
        return {
            "out_dir": str(Path.home() / "MangaMerge_Output"),
            "name_fmt": DEFAULT_FMT, "out_fmt": ".cbz",
            "split_mode": "count", "split_val": "1", "threads": "4"}

    def save_cfg(self):
        try:
            CONFIG_PATH.write_text(json.dumps(self.config, indent=2))
        except:
            pass

    def log(self, msg):
        with self.lock:
            self.log_lines.append(f"[{timestamp()}] {msg}")
            if len(self.log_lines) > 2000:
                self.log_lines = self.log_lines[-1500:]
        logger.info(msg)

    def clear_log(self):
        with self.lock:
            self.log_lines.clear()

    def add_books(self, path_str, recursive=True):
        path = Path(path_str)
        if not path.exists() or not path.is_dir():
            self.log(f"[FAIL] Invalid: {path}")
            return 0
        books = scan_folder(path, recursive=recursive)
        self.books.extend(books)
        tc = sum(len(b.chapters) for b in books)
        self.log(f"Scanned '{path}': {len(books)} book(s), {tc} ch")
        self.refresh_missing()
        return len(books)

    def remove_book(self, idx):
        if 0 <= idx < len(self.books):
            del self.books[idx]
        self.refresh_missing()

    def refresh_missing(self):
        assume = self.config.get("missing_assume_start_1", True)
        self.missing_data = analyze_all_books(self.books, assume_start_1=assume)
        if self.missing_data:
            total = sum(len(m.missing) for m in self.missing_data)
            self.log(f"[MISSING] {len(self.missing_data)} book(s) with gaps, "
                     f"{total} missing chapter(s)")

    def start_merge(self, dry_run=False):
        if self.running:
            return
        self.running = True
        self.cancel_event.clear()
        self.results.clear()
        self.progress = 0
        self.status = "running"
        cfg = self.config
        try:
            sv = float(cfg.get("split_val", "1"))
        except:
            sv = 1
        try:
            n_out = max(1, int(sv)) if cfg.get("split_mode") == "count" else 1
        except:
            n_out = 1
        has_meta = cfg.get("apply_meta", False) and self.selected_meta
        meta = self.selected_meta if has_meta else None
        tasks = [MergeTask(
            book=b, n_out=n_out,
            out_dir=Path(cfg.get("out_dir", ".")),
            out_fmt=cfg.get("out_fmt", ".cbz"),
            name_fmt=cfg.get("name_fmt", DEFAULT_FMT),
            split_mode=cfg.get("split_mode", "count"), split_val=sv,
            delete_src=cfg.get("delete_src", False) and not dry_run,
            dry_run=dry_run, verify=cfg.get("verify", False),
            skip_existing=cfg.get("skip_existing", False),
            meta=meta, add_cover=bool(meta and meta.cover_data),
            backup=cfg.get("backup", False))
            for b in self.books if b.chapters]
        threading.Thread(target=self._worker, args=(tasks,), daemon=True).start()

    def _worker(self, tasks):
        try:
            nt = max(1, int(self.config.get("threads", "4")))
        except:
            nt = 4
        total = len(tasks)
        done = 0
        t0 = time.time()
        verbose = self.config.get("verbose", False)
        self.log(f"Starting: {total} task(s), {nt} thread(s)")

        # NOTE: threading is per-BOOK, not per-chapter.
        # Each book's chapters are merged sequentially within
        # a single thread, so chapter order is never broken.
        with ThreadPoolExecutor(max_workers=nt) as pool:
            futs = {pool.submit(run_merge_task, t, self.log, verbose): t
                    for t in tasks}
            for f in as_completed(futs):
                if self.cancel_event.is_set():
                    self.log("[CANCEL]")
                    break
                try:
                    r = f.result()
                    self.results.append(r)
                    history.add(r)
                    self.log(f"{'[OK]' if r.ok else '[FAIL]'} {r.name}: "
                             f"{r.vols}v {r.files}f {htime(r.elapsed)}")
                except Exception as ex:
                    self.log(f"[FAIL] {futs[f].book.name}: {ex}")
                done += 1
                self.progress = (done / total * 100) if total else 100

        self.status = "done"
        self.running = False
        self.log(f"Complete in {htime(time.time() - t0)}")
        self.save_cfg()


state = AppState()

# ---------------------------------------------------------------------------
# Flask HTML - same as v5.4 (kept identical, only backend changed)
# ---------------------------------------------------------------------------
FLASK_HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"><title>MangaMerge</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@300;400;500;700&family=Inter:wght@300;400;500;600;700&display=swap');
:root{--bg:#0d0d0d;--bg2:#141414;--bg3:#1c1c1c;--fg:#b0b0b0;--fg2:#707070;--fg3:#444;--accent:#e0e0e0;--green:#6fbf73;--red:#e05555;--yellow:#d4a948;--blue:#5a8fbf;--cyan:#5fbfbf;--purple:#a07fbf;--border:#282828;--pill:999px;--mono:'JetBrains Mono',monospace;--sans:'Inter',sans-serif}
*{margin:0;padding:0;box-sizing:border-box}body{font-family:var(--sans);background:var(--bg);color:var(--fg);font-size:13px;line-height:1.5}
.container{max-width:1200px;margin:0 auto;padding:20px 24px}
.header{display:flex;align-items:center;gap:12px;padding-bottom:16px;border-bottom:1px solid var(--border);margin-bottom:20px}
.logo{width:36px;height:36px;background:var(--accent);border-radius:8px;display:flex;align-items:center;justify-content:center;font-family:var(--mono);font-weight:700;font-size:13px;color:var(--bg)}
.header h1{font-family:var(--mono);font-weight:500;font-size:18px;color:var(--accent)}.header-right{margin-left:auto;display:flex;gap:8px}
.nav{display:flex;gap:6px;margin-bottom:20px;flex-wrap:wrap}
.nav-btn{font-family:var(--mono);font-size:11px;padding:6px 16px;border-radius:var(--pill);border:1px solid var(--border);background:var(--bg2);color:var(--fg2);cursor:pointer;transition:all .15s;position:relative}
.nav-btn:hover{border-color:var(--fg2);color:var(--fg)}.nav-btn.active{background:var(--accent);color:var(--bg);border-color:var(--accent)}
.nav-btn .badge{position:absolute;top:-4px;right:-4px;background:var(--red);color:#fff;font-size:9px;font-weight:700;padding:1px 5px;border-radius:var(--pill);min-width:16px;text-align:center}
.card{background:var(--bg2);border:1px solid var(--border);border-radius:12px;padding:16px;margin-bottom:14px}
.card-title{font-family:var(--mono);font-size:11px;font-weight:500;color:var(--fg2);text-transform:uppercase;letter-spacing:1px;margin-bottom:10px}
.pill{display:inline-block;font-family:var(--mono);font-size:10px;padding:3px 10px;border-radius:var(--pill);border:1px solid var(--border);color:var(--fg2);margin:2px}
.pill.green{border-color:var(--green);color:var(--green)}.pill.red{border-color:var(--red);color:var(--red)}.pill.blue{border-color:var(--blue);color:var(--blue)}.pill.yellow{border-color:var(--yellow);color:var(--yellow)}.pill.cyan{border-color:var(--cyan);color:var(--cyan)}
.stats{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px}
.stat-box{background:var(--bg2);border:1px solid var(--border);border-radius:10px;padding:10px 16px;min-width:90px;flex:1}
.stat-box .val{font-family:var(--mono);font-size:20px;font-weight:700;color:var(--accent)}.stat-box .lbl{font-family:var(--mono);font-size:9px;color:var(--fg3);text-transform:uppercase;letter-spacing:1px}
table{width:100%;border-collapse:collapse}th{font-family:var(--mono);font-size:10px;font-weight:500;text-transform:uppercase;letter-spacing:1px;color:var(--fg3);text-align:left;padding:8px 10px;border-bottom:1px solid var(--border)}
td{font-family:var(--mono);font-size:12px;padding:8px 10px;border-bottom:1px solid #1a1a1a}tr:hover td{background:var(--bg3)}
.btn{font-family:var(--mono);font-size:11px;padding:6px 14px;border-radius:var(--pill);border:1px solid var(--border);background:var(--bg3);color:var(--fg);cursor:pointer;transition:all .15s;display:inline-flex;align-items:center;gap:4px}
.btn:hover{border-color:var(--fg2);color:var(--accent)}.btn.primary{background:var(--accent);color:var(--bg);border-color:var(--accent)}.btn.danger{border-color:var(--red);color:var(--red)}.btn.small{font-size:10px;padding:3px 10px}
input[type="text"],input[type="number"],select,textarea{font-family:var(--mono);font-size:12px;background:var(--bg);border:1px solid var(--border);color:var(--fg);padding:7px 12px;border-radius:8px;outline:none;width:100%}textarea{resize:vertical}
.form-row{display:flex;gap:10px;align-items:center;margin-bottom:8px}.form-row label{font-family:var(--mono);font-size:10px;color:var(--fg2);text-transform:uppercase;min-width:70px;flex-shrink:0}.form-row input,.form-row select{flex:1}
.check-row{display:flex;gap:14px;flex-wrap:wrap;margin:8px 0}.check-row label{font-family:var(--mono);font-size:11px;color:var(--fg2);display:flex;align-items:center;gap:5px;cursor:pointer}
input[type="checkbox"]{appearance:none;width:14px;height:14px;border:1px solid var(--border);border-radius:3px;background:var(--bg);cursor:pointer;flex-shrink:0}input[type="checkbox"]:checked{background:var(--accent);border-color:var(--accent)}
.log-box{background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:10px;font-family:var(--mono);font-size:11px;color:var(--fg2);max-height:400px;overflow-y:auto;line-height:1.6;white-space:pre-wrap;word-break:break-all}
.log-ok{color:var(--green)}.log-err{color:var(--red)}.log-warn{color:var(--yellow)}.log-meta{color:var(--purple)}
.progress-wrap{background:var(--bg);border:1px solid var(--border);border-radius:var(--pill);height:10px;overflow:hidden;margin:10px 0}.progress-bar{height:100%;background:var(--accent);border-radius:var(--pill);transition:width .3s}
.pbar-outer{background:var(--bg);border:1px solid var(--border);border-radius:var(--pill);height:8px;overflow:hidden;flex:1}.pbar-inner{height:100%;border-radius:var(--pill);transition:width .3s}
.meta-preview{background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:12px;font-family:var(--mono);font-size:11px;color:var(--fg2);line-height:1.7;white-space:pre-wrap}
.search-item{padding:8px 12px;border-bottom:1px solid #1a1a1a;cursor:pointer;transition:background .1s;display:flex;justify-content:space-between;align-items:center}.search-item:hover{background:var(--bg3)}
.grid-2{display:grid;grid-template-columns:1fr 1fr;gap:14px}@media(max-width:768px){.grid-2{grid-template-columns:1fr}}
.tab-panel{display:none}.tab-panel.active{display:block}.flex{display:flex}.gap-4{gap:4px}.gap-8{gap:8px}.mb-8{margin-bottom:8px}.mt-8{margin-top:8px}
.justify-between{display:flex;justify-content:space-between;align-items:center}.dot{width:6px;height:6px;border-radius:50%;display:inline-block}.dot.green{background:var(--green)}.dot.red{background:var(--red)}
.toast{position:fixed;bottom:20px;right:20px;background:var(--bg3);border:1px solid var(--border);border-radius:10px;padding:10px 18px;font-family:var(--mono);font-size:12px;color:var(--fg);z-index:999;opacity:0;transition:opacity .3s;pointer-events:none}.toast.show{opacity:1}
.history-item{display:flex;justify-content:space-between;align-items:center;padding:6px 0;border-bottom:1px solid #1a1a1a;font-family:var(--mono);font-size:11px}
.fmt-tag{font-family:var(--mono);font-size:9px;padding:1px 6px;border-radius:var(--pill);border:1px solid;margin:0 1px}.fmt-cbz{border-color:var(--blue);color:var(--blue)}.fmt-epub{border-color:var(--green);color:var(--green)}.fmt-pdf{border-color:var(--yellow);color:var(--yellow)}
.gap-chip{display:inline-block;font-family:var(--mono);font-size:10px;padding:2px 8px;border-radius:var(--pill);background:rgba(224,85,85,0.15);border:1px solid var(--red);color:var(--red);margin:2px}
.missing-book{border-left:3px solid var(--red);padding:12px;margin-bottom:10px;background:var(--bg);border-radius:0 8px 8px 0}
.missing-book .mb-title{font-family:var(--mono);font-weight:500;color:var(--fg);font-size:13px;margin-bottom:4px}
.missing-book .mb-info{font-family:var(--mono);font-size:11px;color:var(--fg2);margin-bottom:6px}
</style></head><body>
<div class="container">
<div class="header"><div class="logo">MM</div><h1>MangaMerge</h1><div class="header-right"><span class="pill" id="status-pill">idle</span><span class="pill blue" id="lib-info">--</span></div></div>
<div class="nav" id="nav-bar"></div>

<div id="tab-merge" class="tab-panel active">
<div class="stats"><div class="stat-box"><div class="val" id="s-books">0</div><div class="lbl">books</div></div><div class="stat-box"><div class="val" id="s-chapters">0</div><div class="lbl">chapters</div></div><div class="stat-box"><div class="val" id="s-size">0B</div><div class="lbl">size</div></div><div class="stat-box"><div class="val" id="s-results">0</div><div class="lbl">results</div></div></div>
<div class="card"><div class="card-title">source</div><div class="form-row"><label>folder</label><input type="text" id="scan-path" placeholder="/path/to/library"><button class="btn" onclick="doScan(true)">scan</button><button class="btn" onclick="doScan(false)">flat</button><button class="btn danger" onclick="doClear()">clear</button></div></div>
<div class="card"><div class="card-title">books</div><div style="max-height:300px;overflow-y:auto"><table><thead><tr><th>name</th><th>#</th><th>range</th><th>formats</th><th>size</th><th></th></tr></thead><tbody id="book-table"></tbody></table></div></div>
<div class="card"><div class="card-title">settings</div><div class="grid-2"><div>
<div class="form-row"><label>split</label><select id="split-mode"><option value="count">count</option><option value="per_vol">per_vol</option><option value="size">size</option></select></div>
<div class="form-row"><label>value</label><input type="number" id="split-val" value="1" min="1"></div>
<div class="form-row"><label>output</label><select id="out-fmt"><option value=".cbz">.cbz</option><option value=".epub">.epub</option><option value=".pdf">.pdf</option></select></div>
<div class="form-row"><label>threads</label><input type="number" id="threads" value="4" min="1" max="32"></div>
</div><div>
<div class="form-row"><label>name fmt</label><input type="text" id="name-fmt"></div>
<div class="form-row"><label>out dir</label><input type="text" id="out-dir"></div>
<div class="form-row"><label>preset</label><select id="preset" onchange="if(this.value)document.getElementById('name-fmt').value=this.value"><option value="">--</option></select></div>
</div></div>
<div class="check-row"><label><input type="checkbox" id="opt-delete"> delete source</label><label><input type="checkbox" id="opt-verify"> verify</label><label><input type="checkbox" id="opt-skip"> skip existing</label><label><input type="checkbox" id="opt-verbose"> verbose</label><label><input type="checkbox" id="opt-meta"> apply metadata</label><label><input type="checkbox" id="opt-backup"> backup</label></div></div>
<div class="flex gap-8 mb-8"><button class="btn primary" onclick="doMerge(false)">merge</button><button class="btn" onclick="doMerge(true)">dry run</button><button class="btn danger" onclick="doCancel()">cancel</button></div>
<div class="progress-wrap"><div class="progress-bar" id="progress" style="width:0%"></div></div></div>

<div id="tab-missing" class="tab-panel"><div class="card">
<div class="justify-between mb-8"><div class="card-title" style="margin:0">missing chapters</div><div class="flex gap-4"><button class="btn small" onclick="doRefreshMissing()">refresh</button><label style="font-family:var(--mono);font-size:11px;color:var(--fg2);display:flex;align-items:center;gap:5px"><input type="checkbox" id="missing-start1" checked onchange="doRefreshMissing()"> start at 1</label></div></div>
<div class="stats" id="missing-stats"></div><div id="missing-list"></div></div></div>

<div id="tab-metadata" class="tab-panel"><div class="grid-2"><div>
<div class="card"><div class="card-title">search</div><div class="form-row"><input type="text" id="meta-query" placeholder="search..." onkeydown="if(event.key==='Enter')doMetaSearch()"><button class="btn" onclick="doMetaSearch()">search</button><button class="btn" onclick="doTrending()">trending</button></div><div id="meta-results" style="max-height:300px;overflow-y:auto;margin-top:8px"></div></div>
<div class="card"><div class="card-title">selected</div><div class="meta-preview" id="meta-preview">select a book</div><div class="mt-8 flex gap-4"><button class="btn" onclick="doFetchDesc()">desc</button><button class="btn" onclick="doDlCover()">cover</button></div></div></div><div>
<div class="card"><div class="card-title">edit</div>
<div class="form-row"><label>title</label><input type="text" id="m-title"></div><div class="form-row"><label>author</label><input type="text" id="m-author"></div><div class="form-row"><label>series</label><input type="text" id="m-series"></div><div class="form-row"><label>year</label><input type="text" id="m-year"></div><div class="form-row"><label>publisher</label><input type="text" id="m-publisher"></div><div class="form-row"><label>language</label><input type="text" id="m-language" value="en"></div><div class="form-row"><label>isbn</label><input type="text" id="m-isbn"></div><div class="form-row"><label>desc</label><textarea id="m-desc" rows="3" style="font-family:var(--mono);font-size:11px;background:var(--bg);border:1px solid var(--border);color:var(--fg);border-radius:8px;padding:8px"></textarea></div></div>
<div class="card"><div class="card-title">apply</div><div class="form-row"><label>file</label><input type="text" id="meta-file" placeholder="/path/to/file.cbz"></div><div class="check-row"><label><input type="checkbox" id="meta-cover" checked> cover</label><label><input type="checkbox" id="meta-rename"> rename</label></div><div class="flex gap-4"><button class="btn primary" onclick="doApplyMeta()">apply</button><button class="btn" onclick="doReadMeta()">read</button></div></div></div></div></div>

<div id="tab-batch" class="tab-panel"><div class="card"><div class="card-title">batch metadata</div>
<div class="form-row"><label>folder</label><input type="text" id="batch-folder"><button class="btn" onclick="doBatchScan()">scan</button></div>
<div class="form-row"><label>query</label><input type="text" id="batch-query"><button class="btn" onclick="doBatchPreview()">preview</button></div>
<div class="check-row"><label><input type="checkbox" id="batch-cover" checked> covers</label><label><input type="checkbox" id="batch-rename"> rename</label><label><input type="checkbox" id="batch-auto"> auto-match</label></div>
<div id="batch-info" class="meta-preview mt-8">scan a folder</div><div class="mt-8"><button class="btn primary" onclick="doBatchApply()">apply all</button></div></div></div>

<div id="tab-history" class="tab-panel"><div class="card"><div class="justify-between mb-8"><div class="card-title" style="margin:0">history</div><button class="btn small danger" onclick="doClearHistory()">clear</button></div><div id="history-list"></div></div></div>

<div id="tab-settings" class="tab-panel"><div class="grid-2"><div class="card"><div class="card-title">profiles</div><div class="form-row"><input type="text" id="profile-name" placeholder="name"><button class="btn" onclick="doSaveProfile()">save</button></div><div id="profile-list" class="mt-8"></div></div><div class="card"><div class="card-title">info</div><div class="meta-preview" id="lib-status-box"></div></div></div>
<div class="card"><div class="card-title">placeholders</div><div id="ph-pills" class="flex" style="flex-wrap:wrap;gap:4px"></div></div></div>

<div id="tab-log" class="tab-panel"><div class="card"><div class="justify-between mb-8"><div class="card-title" style="margin:0">log</div><div class="flex gap-4"><button class="btn small" onclick="doClearLog()">clear</button><button class="btn small" onclick="doCopyLog()">copy</button></div></div><div class="log-box" id="log-box"></div></div></div>
</div><div class="toast" id="toast"></div>
<script>
const TABS=['merge','missing','metadata','batch','history','settings','log'];let curTab='merge';let missingCount=0;
function $(id){return document.getElementById(id)}
function esc(s){const d=document.createElement('div');d.textContent=s;return d.innerHTML}
function fmtSize(b){b=parseInt(b)||0;if(b<1024)return b+'B';if(b<1048576)return(b/1024).toFixed(1)+'K';if(b<1073741824)return(b/1048576).toFixed(1)+'M';return(b/1073741824).toFixed(2)+'G'}
function toast(m){const t=$('toast');t.textContent=m;t.classList.add('show');clearTimeout(t._t);t._t=setTimeout(()=>t.classList.remove('show'),2500)}
function api(u,d){const o=d!==undefined?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)}:{};return fetch(u,o).then(r=>r.ok?r.json():null).catch(()=>null)}
function fmtTags(s){if(!s)return'';return s.split(/[\s,]+/).filter(Boolean).map(e=>'<span class="fmt-tag fmt-'+e.replace('.','')+'">'+e+'</span>').join('')}
function initNav(){const n=$('nav-bar');n.innerHTML='';TABS.forEach(t=>{const b=document.createElement('button');b.className='nav-btn'+(t===curTab?' active':'');b.textContent=t;b.id='nav-'+t;b.addEventListener('click',()=>switchTab(t));n.appendChild(b)});updateBadge()}
function updateBadge(){const btn=$('nav-missing');if(!btn)return;let b=btn.querySelector('.badge');if(missingCount>0){if(!b){b=document.createElement('span');b.className='badge';btn.appendChild(b)}b.textContent=missingCount}else{if(b)b.remove()}}
function switchTab(n){curTab=n;TABS.forEach(t=>{const p=$('tab-'+t);if(p)p.classList.toggle('active',t===n)});document.querySelectorAll('#nav-bar .nav-btn').forEach(b=>b.classList.toggle('active',b.textContent===n));if(n==='history')loadHistory();if(n==='settings'){loadProfiles();loadLibStatus()}if(n==='log')refreshLog();if(n==='missing')loadMissing()}
initNav();
function refreshState(){api('/api/state').then(d=>{if(!d)return;$('s-books').textContent=d.books||0;$('s-chapters').textContent=d.chapters||0;$('s-size').textContent=d.total_size||'0B';$('s-results').textContent=d.results||0;$('progress').style.width=(d.progress||0)+'%';const s=$('status-pill');s.textContent=d.status||'idle';s.className='pill '+(d.status==='running'?'yellow':d.status==='done'?'green':'');$('lib-info').textContent=d.libs||'';if(d.missing_count!==undefined&&d.missing_count!==missingCount){missingCount=d.missing_count;updateBadge()}})}
function refreshBooks(){api('/api/books').then(d=>{if(!d||!Array.isArray(d))return;const tb=$('book-table');tb.innerHTML='';d.forEach((b,i)=>{const chs=b.chapters||[];const range=chs.length?chs[0].num+'-'+chs[chs.length-1].num:'-';const tr=document.createElement('tr');tr.innerHTML='<td>'+esc(b.name)+'</td><td>'+b.count+'</td><td><span class="pill">'+range+'</span></td><td>'+fmtTags(b.formats||'')+'</td><td>'+fmtSize(b.total_size)+'</td><td><button class="btn small danger" onclick="doRemove('+i+')">x</button></td>';tb.appendChild(tr)})})}
function loadMissing(){const s1=$('missing-start1')?$('missing-start1').checked:true;api('/api/missing',{assume_start_1:s1}).then(d=>{if(!d)return;const items=d.items||[];missingCount=items.length;updateBadge();const se=$('missing-stats');const tm=items.reduce((s,i)=>s+i.missing_count,0);se.innerHTML='<div class="stat-box"><div class="val" style="color:var(--red)">'+items.length+'</div><div class="lbl">books with gaps</div></div><div class="stat-box"><div class="val" style="color:var(--red)">'+tm+'</div><div class="lbl">missing chapters</div></div>';const el=$('missing-list');el.innerHTML='';if(!items.length){el.innerHTML='<div class="meta-preview">All books complete.</div>';return}items.forEach(m=>{const pc=m.percent_complete>=90?'green':m.percent_complete>=70?'yellow':'red';const gc=m.gaps.map(g=>g.from===g.to?'<span class="gap-chip">'+g.from+'</span>':'<span class="gap-chip">'+g.from+' - '+g.to+' ('+g.count+')</span>').join(' ');const div=document.createElement('div');div.className='missing-book';div.innerHTML='<div class="mb-title">'+esc(m.book)+'</div><div class="mb-info"><span class="pill">'+m.total_found+'/'+m.total_expected+'</span> <span class="pill '+pc+'">'+m.percent_complete+'%</span> <span class="pill red">'+m.missing_count+' missing</span></div><div class="flex" style="align-items:center;gap:8px;margin:6px 0"><span style="font-family:var(--mono);font-size:10px;color:var(--fg3);width:50px">'+m.percent_complete+'%</span><div class="pbar-outer" style="background:var(--bg);border:1px solid var(--border);border-radius:var(--pill);height:8px;flex:1;overflow:hidden"><div style="height:100%;border-radius:var(--pill);width:'+m.percent_complete+'%;background:var(--'+pc+');transition:width .3s"></div></div></div><div class="mb-info" style="font-size:10px;color:var(--fg3)">'+esc(m.folder)+'</div><div>'+gc+'</div>';el.appendChild(div)})})}
function doRefreshMissing(){loadMissing();toast('refreshed')}
function doScan(r){const p=$('scan-path').value.trim();if(!p){toast('enter path');return}toast('scanning...');api('/api/scan',{path:p,recursive:!!r}).then(d=>{toast(d?d.msg:'error');refreshBooks();refreshState();loadMissing()})}
function doClear(){api('/api/clear',{}).then(()=>{refreshBooks();refreshState();missingCount=0;updateBadge();toast('cleared')})}
function doRemove(i){api('/api/remove',{index:i}).then(()=>{refreshBooks();refreshState()})}
function getConfig(){return{split_mode:$('split-mode').value,split_val:$('split-val').value,out_fmt:$('out-fmt').value,threads:$('threads').value,name_fmt:$('name-fmt').value,out_dir:$('out-dir').value,delete_src:$('opt-delete').checked,verify:$('opt-verify').checked,skip_existing:$('opt-skip').checked,verbose:$('opt-verbose').checked,apply_meta:$('opt-meta').checked,backup:$('opt-backup').checked}}
function doMerge(dry){api('/api/merge',{config:getConfig(),dry_run:!!dry}).then(d=>toast(d?d.msg:'error'))}
function doCancel(){api('/api/cancel',{}).then(d=>toast(d?d.msg:'done'))}
function doMetaSearch(){const q=$('meta-query').value.trim();if(!q)return;$('meta-results').innerHTML='searching...';api('/api/meta/search',{query:q}).then(d=>{const el=$('meta-results');el.innerHTML='';if(!d||!d.results||!d.results.length){el.innerHTML='no results';return}d.results.forEach((r,i)=>{const it=document.createElement('div');it.className='search-item';it.innerHTML='<div><b style="color:var(--fg)">'+esc(r.title||'')+'</b><br><span style="font-size:11px;color:var(--fg3)">'+esc(r.author||'')+' '+(r.year?'('+r.year+')':'')+'</span></div><div>'+(r.cover_url?'<span class="pill green">cover</span>':'')+'</div>';it.addEventListener('click',()=>doSelectMeta(i));el.appendChild(it)})})}
function doTrending(){$('meta-results').innerHTML='loading...';api('/api/meta/trending',{}).then(d=>{const el=$('meta-results');el.innerHTML='';(d&&d.results||[]).forEach((r,i)=>{const it=document.createElement('div');it.className='search-item';it.innerHTML='<div><b style="color:var(--fg)">'+esc(r.title||'')+'</b></div>';it.addEventListener('click',()=>doSelectMeta(i));el.appendChild(it)})})}
function doSelectMeta(i){api('/api/meta/select',{index:i}).then(d=>{if(!d||!d.meta)return;const m=d.meta;const l=[];['title','author','year','publisher','isbn'].forEach(k=>{if(m[k])l.push(k+': '+m[k])});if(m.cover_url)l.push('cover: '+m.cover_url);$('meta-preview').textContent=l.join('\n')||'no data';$('m-title').value=m.title||'';$('m-author').value=m.author||'';$('m-series').value=m.series||'';$('m-year').value=m.year||'';$('m-publisher').value=m.publisher||'';$('m-language').value=m.language||'en';$('m-isbn').value=m.isbn||'';$('m-desc').value=m.description||'';toast('selected')})}
function doFetchDesc(){api('/api/meta/description',{}).then(d=>{if(d&&d.description){$('m-desc').value=d.description;toast('ok')}else toast('none')})}
function doDlCover(){api('/api/meta/cover',{}).then(d=>toast(d?d.msg:'error'))}
function doReadMeta(){const fp=$('meta-file').value.trim();if(!fp)return;api('/api/meta/read',{file:fp}).then(d=>{if(!d||!d.meta)return;const m=d.meta;$('m-title').value=m.title||'';$('m-author').value=m.author||'';$('m-series').value=m.series||'';$('m-year').value=m.year||'';$('m-publisher').value=m.publisher||'';$('m-language').value=m.language||'en';$('m-isbn').value=m.isbn||'';$('m-desc').value=m.description||'';toast('read')})}
function doApplyMeta(){const fp=$('meta-file').value.trim();if(!fp)return;api('/api/meta/apply',{file:fp,title:$('m-title').value,author:$('m-author').value,series:$('m-series').value,year:$('m-year').value,publisher:$('m-publisher').value,language:$('m-language').value,isbn:$('m-isbn').value,description:$('m-desc').value,add_cover:$('meta-cover').checked,rename:$('meta-rename').checked}).then(d=>toast(d?d.msg:'error'))}
function doBatchScan(){const f=$('batch-folder').value.trim();if(!f)return;api('/api/batch/scan',{path:f}).then(d=>{$('batch-info').textContent=d?d.msg:'error'})}
function doBatchPreview(){const q=$('batch-query').value.trim();if(!q)return;api('/api/batch/preview',{query:q}).then(d=>{$('batch-info').textContent=d?d.preview:'error'})}
function doBatchApply(){api('/api/batch/apply',{query:$('batch-query').value.trim(),add_cover:$('batch-cover').checked,rename:$('batch-rename').checked,auto_match:$('batch-auto').checked}).then(d=>toast(d?d.msg:'error'))}
function loadHistory(){api('/api/history').then(d=>{const el=$('history-list');el.innerHTML='';if(!d||!d.entries||!d.entries.length){el.innerHTML='empty';return}d.entries.slice().reverse().forEach(e=>{const it=document.createElement('div');it.className='history-item';it.innerHTML='<div><span class="dot '+(e.ok?'green':'red')+'"></span> '+esc(e.name||'')+' '+fmtTags(e.formats||'')+'</div><div>'+(e.vols||0)+'v '+(e.files||0)+'f</div><div class="pill">'+(e.time||'')+'</div>';el.appendChild(it)})})}
function doClearHistory(){api('/api/history/clear',{}).then(()=>{loadHistory();toast('cleared')})}
function refreshLog(){api('/api/log').then(d=>{if(!d||!d.lines)return;const el=$('log-box');el.innerHTML=d.lines.map(l=>{let c='';if(l.indexOf('[OK]')!==-1)c='log-ok';else if(l.indexOf('[FAIL]')!==-1||l.indexOf('[WARN]')!==-1)c='log-err';else if(l.indexOf('[SKIP]')!==-1)c='log-warn';else if(l.indexOf('[MISSING]')!==-1||l.indexOf('[META]')!==-1||l.indexOf('[BATCH]')!==-1)c='log-meta';return'<div class="'+c+'">'+esc(l)+'</div>'}).join('');el.scrollTop=el.scrollHeight})}
function doClearLog(){api('/api/log/clear',{}).then(()=>refreshLog())}
function doCopyLog(){api('/api/log').then(d=>{if(d&&d.lines)navigator.clipboard.writeText(d.lines.join('\n')).then(()=>toast('copied'))})}
function loadProfiles(){api('/api/profiles').then(d=>{const el=$('profile-list');el.innerHTML='';(d&&d.profiles||[]).forEach(p=>{const r=document.createElement('div');r.className='justify-between';r.style.cssText='padding:4px 0;border-bottom:1px solid #1a1a1a';r.innerHTML='<span class="pill">'+esc(p)+'</span><div class="flex gap-4"><button class="btn small">load</button><button class="btn small danger">x</button></div>';const bs=r.querySelectorAll('button');bs[0].onclick=()=>doLoadProfile(p);bs[1].onclick=()=>doDeleteProfile(p);el.appendChild(r)})})}
function doSaveProfile(){const n=$('profile-name').value.trim();if(!n)return;api('/api/profiles/save',{name:n,config:getConfig()}).then(()=>{loadProfiles();toast('saved')})}
function doLoadProfile(n){api('/api/profiles/load',{name:n}).then(d=>{if(!d||!d.config)return;const c=d.config;['split_mode','split_val','out_fmt','threads','name_fmt','out_dir'].forEach(k=>{if(c[k]){const el=$(k.replace(/_/g,'-'));if(el)el.value=c[k]}});toast('loaded')})}
function doDeleteProfile(n){api('/api/profiles/delete',{name:n}).then(()=>{loadProfiles();toast('deleted')})}
function loadLibStatus(){api('/api/state').then(d=>{$('lib-status-box').textContent='Libraries: '+(d?d.libs:'?')+'\n\nChapter ordering: guaranteed by position index\nMixed formats: any .cbz+.epub+.pdf -> any output\nThreading: per-book (chapter order never broken)'})}
;(function(){const presets=PRESETS_JSON;const sel=$('preset');Object.keys(presets).forEach(k=>{const o=document.createElement('option');o.value=presets[k];o.textContent=k;sel.appendChild(o)});['{bookname}','{start}','{end}','{start_pad}','{end_pad}','{start_pad4}','{end_pad4}','{count}','{vol}','{vol_pad}','{total_vols}'].forEach(p=>{const s=document.createElement('span');s.className='pill cyan';s.textContent=p;$('ph-pills').appendChild(s)});api('/api/config').then(d=>{if(!d)return;if(d.out_dir)$('out-dir').value=d.out_dir;if(d.name_fmt)$('name-fmt').value=d.name_fmt;if(d.out_fmt)$('out-fmt').value=d.out_fmt;if(d.split_mode)$('split-mode').value=d.split_mode;if(d.split_val)$('split-val').value=d.split_val;if(d.threads)$('threads').value=d.threads});refreshState();refreshBooks();setInterval(refreshState,3000);setInterval(()=>{if(curTab==='log')refreshLog()},2000)})();
</script></body></html>"""


# ---------------------------------------------------------------------------
# Flask App
# ---------------------------------------------------------------------------
def create_flask_app():
    app = Flask(__name__)

    @app.route('/')
    def index():
        return FLASK_HTML.replace('PRESETS_JSON', json.dumps(PRESETS))

    @app.route('/api/state')
    def api_st():
        return jsonify({
            "books": len(state.books),
            "chapters": sum(len(b.chapters) for b in state.books),
            "total_size": hsize(sum(b.total_size for b in state.books)),
            "results": len(state.results),
            "progress": round(state.progress, 1),
            "status": state.status, "running": state.running,
            "libs": f"epub={'Y' if HAS_EBOOKLIB else 'N'} "
                    f"pdf={'Y' if HAS_PYPDF2 else 'N'} "
                    f"img={'Y' if HAS_PIL else 'N'}",
            "missing_count": len(state.missing_data)})

    @app.route('/api/books')
    def api_bk():
        return jsonify([b.to_dict() for b in state.books])

    @app.route('/api/config')
    def api_cfg():
        return jsonify(state.config)

    @app.route('/api/scan', methods=['POST'])
    def api_scan():
        d = get_json()
        p = d.get('path', '').strip()
        if not p or not Path(p).is_dir():
            return jsonify({"msg": "invalid path"})
        n = state.add_books(p, recursive=d.get('recursive', True))
        return jsonify({"msg": f"found {n} book(s)"})

    @app.route('/api/clear', methods=['POST'])
    def api_cl():
        state.books.clear()
        state.missing_data.clear()
        return jsonify({"msg": "cleared"})

    @app.route('/api/remove', methods=['POST'])
    def api_rm():
        state.remove_book(get_json().get('index', -1))
        return jsonify({"msg": "ok"})

    @app.route('/api/merge', methods=['POST'])
    def api_mg():
        if state.running:
            return jsonify({"msg": "already running"})
        d = get_json()
        state.config.update(d.get('config', {}))
        state.save_cfg()
        state.start_merge(dry_run=d.get('dry_run', False))
        return jsonify({"msg": f"started ({len(state.books)} books)"})

    @app.route('/api/cancel', methods=['POST'])
    def api_cn():
        state.cancel_event.set()
        return jsonify({"msg": "cancel requested"})

    @app.route('/api/missing', methods=['POST'])
    def api_mi():
        d = get_json()
        assume = d.get('assume_start_1', True)
        state.config['missing_assume_start_1'] = assume
        state.missing_data = analyze_all_books(state.books, assume_start_1=assume)
        return jsonify({"items": [m.to_dict() for m in state.missing_data]})

    @app.route('/api/log')
    def api_lg():
        with state.lock:
            return jsonify({"lines": list(state.log_lines[-500:])})

    @app.route('/api/log/clear', methods=['POST'])
    def api_lc():
        state.clear_log()
        return jsonify({"msg": "ok"})

    @app.route('/api/history')
    def api_hi():
        return jsonify({"entries": history.entries[-100:]})

    @app.route('/api/history/clear', methods=['POST'])
    def api_hc():
        history.entries.clear()
        history.save()
        return jsonify({"msg": "ok"})

    @app.route('/api/meta/search', methods=['POST'])
    def api_ms():
        q = get_json().get('query', '').strip()
        if not q: return jsonify({"results": []})
        r = search_books_api(q)
        state.search_results = r
        return jsonify({"results": [x.to_dict() for x in r]})

    @app.route('/api/meta/trending', methods=['POST'])
    def api_mt():
        r = fetch_trending_api()
        state.search_results = r
        return jsonify({"results": [x.to_dict() for x in r]})

    @app.route('/api/meta/select', methods=['POST'])
    def api_msel():
        i = get_json().get('index', -1)
        if 0 <= i < len(state.search_results):
            state.selected_meta = state.search_results[i]
            return jsonify({"meta": state.selected_meta.to_dict()})
        return jsonify({"meta": None})

    @app.route('/api/meta/description', methods=['POST'])
    def api_md():
        if state.selected_meta and state.selected_meta.ol_key:
            d = fetch_desc_api(state.selected_meta.ol_key)
            state.selected_meta.description = d
            return jsonify({"description": d})
        return jsonify({"description": ""})

    @app.route('/api/meta/cover', methods=['POST'])
    def api_mc():
        if not state.selected_meta or not state.selected_meta.cover_url:
            return jsonify({"msg": "no cover"})
        d = dl_cover_api(state.selected_meta)
        return jsonify({"msg": f"cover: {hsize(len(d))}" if d else "failed"})

    @app.route('/api/meta/read', methods=['POST'])
    def api_mr():
        fp = Path(get_json().get('file', '').strip())
        if not fp.exists():
            return jsonify({"meta": None})
        if fp.suffix.lower() == '.cbz':
            m = read_cbz_meta(fp)
        elif fp.suffix.lower() == '.epub':
            m = read_epub_meta(fp)
        else:
            m = BookMeta()
        return jsonify({"meta": m.to_dict()})

    @app.route('/api/meta/apply', methods=['POST'])
    def api_ma():
        d = get_json()
        fp = Path(d.get('file', '').strip())
        if not fp.exists():
            return jsonify({"msg": "not found"})
        meta = BookMeta(
            title=d.get('title', ''), author=d.get('author', ''),
            series=d.get('series', ''), year=d.get('year', ''),
            publisher=d.get('publisher', ''),
            language=d.get('language', 'en'),
            isbn=d.get('isbn', ''), description=d.get('description', ''))
        if state.selected_meta:
            if state.selected_meta.cover_data:
                meta.cover_data = state.selected_meta.cover_data
            meta.subjects = list(state.selected_meta.subjects)
            meta.ol_key = state.selected_meta.ol_key or ""
        try:
            ac = d.get('add_cover', True)
            rn = d.get('rename', False)
            if fp.suffix.lower() == '.cbz':
                write_cbz_meta(fp, meta, add_cover=ac, rename_file=rn)
            elif fp.suffix.lower() == '.epub':
                write_epub_meta(fp, meta, add_cover=ac, rename_file=rn)
            return jsonify({"msg": f"applied to {fp.name}"})
        except Exception as e:
            return jsonify({"msg": str(e)})

    @app.route('/api/batch/scan', methods=['POST'])
    def api_bs():
        p = get_json().get('path', '').strip()
        if not p or not Path(p).is_dir():
            return jsonify({"msg": "invalid"})
        state.batch_files = [
            f for f in Path(p).rglob("*")
            if f.is_file() and f.suffix.lower() in ('.cbz', '.epub')]
        return jsonify({"msg": f"found {len(state.batch_files)} file(s)"})

    @app.route('/api/batch/preview', methods=['POST'])
    def api_bp():
        q = get_json().get('query', '').strip()
        if not q:
            return jsonify({"preview": "enter query"})
        r = search_books_api(q, limit=1)
        if r:
            state.selected_meta = r[0]
            return jsonify({"preview": r[0].summary()})
        return jsonify({"preview": "no results"})

    @app.route('/api/batch/apply', methods=['POST'])
    def api_ba():
        d = get_json()
        auto = d.get('auto_match', False)
        ac = d.get('add_cover', True)
        rn = d.get('rename', False)
        files = list(state.batch_files)
        if not files:
            return jsonify({"msg": "no files"})

        def work():
            for fp in files:
                m = None
                if auto:
                    cl = re.sub(r'[\[\(].*?[\]\)]', '', fp.stem)
                    cl = re.sub(r'[_\-\.]+', ' ', cl).strip()
                    cl = re.sub(r'\d+$', '', cl).strip()
                    if cl:
                        r = search_books_api(cl, limit=1)
                        m = r[0] if r else None
                else:
                    m = state.selected_meta
                if not m:
                    continue
                if ac and not m.cover_data and m.cover_url:
                    dl_cover_api(m)
                if not m.description and m.ol_key:
                    m.description = fetch_desc_api(m.ol_key)
                try:
                    if fp.suffix.lower() == '.cbz':
                        write_cbz_meta(fp, m, add_cover=ac, rename_file=rn)
                    elif fp.suffix.lower() == '.epub':
                        write_epub_meta(fp, m, add_cover=ac, rename_file=rn)
                    state.log(f"[BATCH] [OK] {fp.name} -> {m.title}")
                except Exception as e:
                    state.log(f"[BATCH] [FAIL] {fp.name}: {e}")

        threading.Thread(target=work, daemon=True).start()
        return jsonify({"msg": f"applying to {len(files)} files..."})

    @app.route('/api/profiles')
    def api_pr():
        return jsonify({"profiles": Profiles.list_all()})

    @app.route('/api/profiles/save', methods=['POST'])
    def api_ps():
        d = get_json()
        Profiles.save(d.get('name', ''), d.get('config', {}))
        return jsonify({"msg": "ok"})

    @app.route('/api/profiles/load', methods=['POST'])
    def api_pl():
        return jsonify({"config": Profiles.load(get_json().get('name', ''))})

    @app.route('/api/profiles/delete', methods=['POST'])
    def api_pd():
        Profiles.delete(get_json().get('name', ''))
        return jsonify({"msg": "ok"})

    return app


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------
def main():
    import argparse
    p = argparse.ArgumentParser(description="MangaMerge v5.5")
    p.add_argument('--port', type=int, default=5555)
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--merge', nargs='*', help='CLI merge')
    p.add_argument('--out', default=str(Path.home() / "MangaMerge_Output"))
    p.add_argument('--fmt', default='.cbz', choices=['.cbz', '.epub', '.pdf'])
    p.add_argument('--split', type=int, default=1)
    p.add_argument('--threads', type=int, default=4)
    p.add_argument('--dry', action='store_true')
    p.add_argument('--check-missing', nargs='*', help='Check missing chapters')
    p.add_argument('--debug', action='store_true')
    args = p.parse_args()

    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)

    if args.check_missing is not None:
        paths = args.check_missing or ['.']
        all_books = []
        for path in paths:
            bks = scan_folder(Path(path))
            all_books.extend(bks)
            print(f"Scanned {path}: {len(bks)} book(s)")
        if not all_books:
            print("No books found")
            return
        missing = analyze_all_books(all_books)
        if not missing:
            print("\nAll books complete.")
            return
        total = sum(len(m.missing) for m in missing)
        print(f"\n{'=' * 60}")
        print(f"MISSING: {len(missing)} book(s), {total} chapters")
        print(f"{'=' * 60}\n")
        for m in missing:
            print(f"  {m.book_name}")
            print(f"    {m.total_found}/{m.total_expected} "
                  f"({m.percent_complete:.1f}%)")
            for g in m.gaps:
                if g[0] == g[1]:
                    print(f"    - Ch {ch_str(g[0])}")
                else:
                    print(f"    - Ch {ch_str(g[0])}-{ch_str(g[1])} "
                          f"({int(g[1] - g[0] + 1)} missing)")
            print()
        return

    if args.merge is not None:
        if not args.merge:
            print("Usage: --merge /path [...]")
            return
        for path in args.merge:
            bks = scan_folder(Path(path))
            state.books.extend(bks)
            print(f"Scanned {path}: {len(bks)} book(s)")
        if not state.books:
            print("No books found")
            return
        # Verify ordering
        for b in state.books:
            b.sort()
            nums = [ch_str(c.num) for c in b.chapters]
            print(f"  {b.name}: {len(b.chapters)} ch "
                  f"[{b.format_summary}] "
                  f"order: {', '.join(nums[:15])}"
                  f"{'...' if len(nums) > 15 else ''}")
        missing = analyze_all_books(state.books)
        if missing:
            print(f"\n[WARN] {len(missing)} book(s) have gaps:")
            for m in missing:
                gs = ", ".join(
                    ch_str(g[0]) if g[0] == g[1]
                    else f"{ch_str(g[0])}-{ch_str(g[1])}"
                    for g in m.gaps)
                print(f"  {m.book_name}: missing {gs}")
            print()
        tasks = [MergeTask(
            book=b, n_out=args.split, out_dir=Path(args.out),
            out_fmt=args.fmt, name_fmt=DEFAULT_FMT, dry_run=args.dry)
            for b in state.books if b.chapters]
        with ThreadPoolExecutor(max_workers=args.threads) as pool:
            futs = {pool.submit(run_merge_task, t, print, True): t
                    for t in tasks}
            for f in as_completed(futs):
                try:
                    r = f.result()
                    print(f"{'[OK]' if r.ok else '[FAIL]'} {r.name}: "
                          f"{r.vols}v {r.files}f {htime(r.elapsed)}")
                except Exception as e:
                    print(f"[FAIL] {e}")
        print("Done")
    else:
        if not HAS_FLASK:
            print("pip install flask")
            return
        app = create_flask_app()
        print(f"\n  MangaMerge v5.5")
        print(f"  http://{args.host}:{args.port}")
        print(f"  Chapter ordering: guaranteed by position index")
        print(f"  Threading: per-book (order never broken)")
        print(f"  Libraries: ebooklib={'Y' if HAS_EBOOKLIB else 'N'} "
              f"PyPDF2={'Y' if HAS_PYPDF2 else 'N'} "
              f"Pillow={'Y' if HAS_PIL else 'N'}\n")
        app.run(host=args.host, port=args.port,
                debug=args.debug, threaded=True)


if __name__ == "__main__":
    main()
