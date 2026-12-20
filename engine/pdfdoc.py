"""Streaming PDF writer for image pages, text appendices and outlines."""
from __future__ import annotations

import io
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterable


@dataclass
class Page:
    width_px: int
    height_px: int
    dpi: float
    colorspace: str
    bits: int
    stream: bytes
    filter: str
    decode_parms: str | None = None
    extra_content: bytes | None = None
    layers: list["ImageLayer"] | None = None
    _spool: str | None = None
    _spool_cjk: bool = False


@dataclass
class ImageLayer:
    image: Page
    x: int
    y: int
    width: int
    height: int


@dataclass
class TextPage:
    """The BookInfo.dat appendix page."""
    lines: list[str]
    width_pt: float = 595.0
    height_pt: float = 842.0


@dataclass
class ContentPage:
    """A page with an existing PDF content stream, used for OCR overlays."""
    width_pt: float
    height_pt: float
    content: bytes


PdfPage = Page | TextPage | ContentPage


@dataclass
class OutlineEntry:
    """A bookmark; children make it nested."""
    title: str
    page_index: int
    children: list["OutlineEntry"] | None = None


def _utf16_literal(text: str, bom: bool = False) -> bytes:
    raw = (b"\xfe\xff" if bom else b"") + text.encode("utf-16-be", "replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _text_stream(page: TextPage) -> bytes:
    """Match the reference layout: 10 pt, x=72, 14 pt leading."""
    parts = [b"BT", b"/F1 10 Tf"]
    y = page.height_pt - 79.2
    for line in page.lines[:60]:
        parts.append(f"1 0 0 1 72 {y:.4f} Tm".encode("ascii"))
        parts.append(b"(" + _utf16_literal(line) + b")Tj")
        y -= 14
    parts.append(b"ET")
    return b"\n".join(parts)


def _page_height(page: PdfPage) -> float:
    if isinstance(page, (TextPage, ContentPage)):
        return page.height_pt
    return page.height_px * 72.0 / page.dpi


def _materialize_page(page: PdfPage) -> PdfPage:
    if not isinstance(page, Page) or page._spool is None:
        return page
    with open(page._spool, "rb") as source:
        loaded = pickle.load(source)
    if not isinstance(loaded, Page):
        raise ValueError("invalid spooled PDF page")
    loaded.dpi = page.dpi
    return loaded


class _PdfWriter:
    def __init__(self, output: BinaryIO):
        self.output = output
        self.offsets: list[int | None] = [None]
        output.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")

    def reserve(self) -> int:
        self.offsets.append(None)
        return len(self.offsets) - 1

    def write(self, object_id: int, body: bytes) -> int:
        if self.offsets[object_id] is not None:
            raise ValueError(f"PDF object {object_id} was already written")
        self.offsets[object_id] = self.output.tell()
        self.output.write(f"{object_id} 0 obj\n".encode("ascii"))
        self.output.write(body)
        self.output.write(b"\nendobj\n")
        return object_id

    def add(self, body: bytes) -> int:
        return self.write(self.reserve(), body)

    def finish(self, root_id: int) -> None:
        if any(offset is None for offset in self.offsets[1:]):
            raise ValueError("PDF contains unwritten objects")
        xref = self.output.tell()
        self.output.write(f"xref\n0 {len(self.offsets)}\n".encode("ascii"))
        self.output.write(b"0000000000 65535 f \n")
        for offset in self.offsets[1:]:
            self.output.write(f"{offset:010d} 00000 n \n".encode("ascii"))
        self.output.write(
            f"trailer\n<< /Size {len(self.offsets)} /Root {root_id} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n".encode("ascii")
        )


def _add_cjk_font(writer: _PdfWriter) -> int:
    descendant = writer.add(
        b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 5 >> "
        b"/FontDescriptor << /Type /FontDescriptor /FontName /STSong-Light "
        b"/Flags 4 /FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 880 "
        b"/Descent -120 /CapHeight 700 /StemV 80 >> >>"
    )
    cmap = (
        b"/CIDInit /ProcSet findresource begin\n"
        b"12 dict begin\n"
        b"begincmap\n"
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) "
        b"/Supplement 0 >> /CMapName /Adobe-Identity-UCS "
        b"/CMapType 2 def\n"
        b"1 begincodespacerange\n"
        b"<0000> <FFFF>\n"
        b"endcodespacerange\n"
        b"2 beginbfrange\n"
        b"<0000> <D7FF> <0000>\n"
        b"<E000> <FFFD> <E000>\n"
        b"endbfrange\n"
        b"endcmap\n"
        b"CMapName currentdict /CMap defineresource pop\n"
        b"end\nend"
    )
    to_unicode = writer.add(
        f"<< /Length {len(cmap)} >>\nstream\n".encode("ascii")
        + cmap + b"\nendstream"
    )
    return writer.add(
        b"<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light "
        b"/Encoding /UniGB-UCS2-H /DescendantFonts ["
        + f"{descendant} 0 R".encode("ascii")
        + f"] /ToUnicode {to_unicode} 0 R >>".encode("ascii")
    )


@dataclass
class _OutlineNode:
    entry: OutlineEntry
    object_id: int
    children: list["_OutlineNode"]


def _reserve_outlines(
    writer: _PdfWriter, entries: Iterable[OutlineEntry], page_count: int
) -> list[_OutlineNode]:
    nodes = []
    for entry in entries:
        if not 0 <= entry.page_index < page_count:
            continue
        children = _reserve_outlines(writer, entry.children or [], page_count)
        nodes.append(_OutlineNode(entry, writer.reserve(), children))
    return nodes


def _outline_count(nodes: list[_OutlineNode]) -> int:
    return sum(1 + _outline_count(node.children) for node in nodes)


def _write_outlines(
    writer: _PdfWriter,
    nodes: list[_OutlineNode],
    parent_id: int,
    pages: list[PdfPage],
    page_ids: list[int],
) -> None:
    for index, node in enumerate(nodes):
        entry = node.entry
        dest = (
            f"[{page_ids[entry.page_index]} 0 R /XYZ 0 "
            f"{_page_height(pages[entry.page_index]):.0f} 0.0]"
        )
        body = (
            f"<< /Parent {parent_id} 0 R /Title (".encode("ascii")
            + _utf16_literal(entry.title, bom=True)
            + f") /Dest {dest}".encode("ascii")
        )
        if index:
            body += f" /Prev {nodes[index - 1].object_id} 0 R".encode("ascii")
        if index + 1 < len(nodes):
            body += f" /Next {nodes[index + 1].object_id} 0 R".encode("ascii")
        if node.children:
            body += (
                f" /First {node.children[0].object_id} 0 R"
                f" /Last {node.children[-1].object_id} 0 R"
                f" /Count {_outline_count(node.children)}".encode("ascii")
            )
        writer.write(node.object_id, body + b" >>")
        _write_outlines(writer, node.children, node.object_id, pages, page_ids)


def _add_image(writer: _PdfWriter, page: Page) -> int:
    parms = (f"/DecodeParms {page.decode_parms} ".encode("ascii")
             if page.decode_parms else b"")
    return writer.add(
        b"<< /Type /XObject /Subtype /Image "
        + f"/Width {page.width_px} /Height {page.height_px} ".encode("ascii")
        + f"/ColorSpace {page.colorspace} /BitsPerComponent {page.bits} ".encode("ascii")
        + f"/Filter {page.filter} ".encode("ascii") + parms
        + f"/Length {len(page.stream)} ".encode("ascii")
        + b">>\nstream\n" + page.stream + b"\nendstream"
    )


def write_pdf_to(
    output: BinaryIO,
    pages: list[PdfPage],
    outlines: list[OutlineEntry] | None = None,
) -> None:
    writer = _PdfWriter(output)
    catalog_id = writer.reserve()
    pages_id = writer.reserve()
    needs_cjk = any(
        isinstance(page, (TextPage, ContentPage)) or page.extra_content
        or (isinstance(page, Page) and page._spool_cjk)
        for page in pages
    )
    cjk_font_id = _add_cjk_font(writer) if needs_cjk else None

    page_ids = []
    for page in pages:
        page = _materialize_page(page)
        if isinstance(page, (TextPage, ContentPage)):
            content = _text_stream(page) if isinstance(page, TextPage) else page.content
            content_id = writer.add(
                f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
                + content + b"\nendstream"
            )
            page_ids.append(writer.add(
                b"<< /Type /Page "
                + f"/Parent {pages_id} 0 R ".encode("ascii")
                + f"/MediaBox [0 0 {page.width_pt:.2f} {page.height_pt:.2f}] ".encode("ascii")
                + f"/Resources << /Font << /F1 {cjk_font_id} 0 R >> >> ".encode("ascii")
                + f"/Contents {content_id} 0 R >>".encode("ascii")
            ))
            continue
        image_id = _add_image(writer, page)
        width = page.width_px * 72.0 / page.dpi
        height = page.height_px * 72.0 / page.dpi
        contents = [
            b"q\n"
            + f"{width:.2f} 0 0 {height:.2f} 0 0 cm /Im0 Do\nQ\n".encode("ascii")
        ]
        xobjects = [f"/Im0 {image_id} 0 R ".encode("ascii")]
        for index, layer in enumerate(page.layers or [], 1):
            layer_id = _add_image(writer, layer.image)
            xobjects.append(f"/Im{index} {layer_id} 0 R ".encode("ascii"))
            layer_width = layer.width * width / page.width_px
            layer_height = layer.height * height / page.height_px
            layer_x = layer.x * width / page.width_px
            layer_y = height - (layer.y + layer.height) * height / page.height_px
            contents.append(
                b"q\n" + f"{layer_width:.2f} 0 0 {layer_height:.2f} "
                f"{layer_x:.2f} {layer_y:.2f} cm /Im{index} Do\nQ\n".encode("ascii")
            )
        contents.append(page.extra_content or b"")
        content = b"".join(contents)
        resources = b"/Resources << /XObject << " + b"".join(xobjects) + b">> "
        if page.extra_content:
            resources += f"/Font << /F1 {cjk_font_id} 0 R >> ".encode("ascii")
        resources += b">> "
        content_id = writer.add(
            f"<< /Length {len(content)} >>\nstream\n".encode("ascii")
            + content + b"endstream"
        )
        page_ids.append(writer.add(
            b"<< /Type /Page "
            + f"/Parent {pages_id} 0 R ".encode("ascii")
            + f"/MediaBox [0 0 {width:.2f} {height:.2f}] ".encode("ascii")
            + resources + f"/Contents {content_id} 0 R >>".encode("ascii")
        ))

    writer.write(pages_id, (
        b"<< /Type /Pages /Kids ["
        + b" ".join(f"{page_id} 0 R".encode("ascii") for page_id in page_ids)
        + f"] /Count {len(page_ids)} >>".encode("ascii")
    ))

    outline_nodes = _reserve_outlines(writer, outlines or [], len(page_ids))
    root_id = None
    if outline_nodes:
        root_id = writer.reserve()
        _write_outlines(writer, outline_nodes, root_id, pages, page_ids)
        writer.write(root_id, (
            f"<< /Type /Outlines /First {outline_nodes[0].object_id} 0 R "
            f"/Last {outline_nodes[-1].object_id} 0 R "
            f"/Count {_outline_count(outline_nodes)} >>".encode("ascii")
        ))

    catalog = f"<< /Type /Catalog /Pages {pages_id} 0 R".encode("ascii")
    if root_id is not None:
        catalog += f" /Outlines {root_id} 0 R".encode("ascii")
    writer.write(catalog_id, catalog + b" >>")
    writer.finish(catalog_id)


def write_pdf(
    pages: list[PdfPage],
    outlines: list[OutlineEntry] | None = None,
) -> bytes:
    output = io.BytesIO()
    write_pdf_to(output, pages, outlines)
    return output.getvalue()


def write_pdf_file(
    path: Path,
    pages: list[PdfPage],
    outlines: list[OutlineEntry] | None = None,
) -> None:
    with path.open("wb") as output:
        write_pdf_to(output, pages, outlines)
