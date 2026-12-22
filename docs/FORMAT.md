# PDG container format — implementation notes

> Clean-room specification for the self-developed engine (Phase B).
> Written in our own words from observed behavior of sample files and
> public descriptions. No third-party code or verbatim documentation is
> reproduced here.

## 1. What a PDG file is

A PDG file is a *container* around a page image. Historical variants exist
(V1, V2 with sub-types), but the wrapped payload is always one of a small
set of standard image formats, detected by magic bytes — never by file
extension. The wrapper carries a small header with page geometry
(width, height, DPI) and a type tag.

The original tool classifies pages as:

- **T1** — black & white page. Payload: CCITT Group 4 fax data.
- **T2** — grayscale / color page. Payload: JPEG (baseline) or JPEG 2000.
- **T3** — multi-layer page (a text/base layer plus one or more image
  layers). Layers are stored like ordinary pages and merged on output.

## 2. Payload detection (magic bytes)

| Payload      | Magic (hex)                              |
|--------------|------------------------------------------|
| JPEG         | `FF D8 FF`                                |
| PNG          | `89 50 4E 47 0D 0A 1A 0A`                 |
| TIFF         | `49 49 2A 00` or `4D 4D 00 2A`            |
| JPEG 2000    | `00 00 00 0C 6A 50 20 20` (jp2) or raw JPX|
| DjVu         | `41 54 26 54 46 4F 52 4D` ("AT&TFORM") + `44 4A 56 55`/`44 4A 56 4D` |
| PDF          | `25 50 44 46` ("%PDF")                    |
| ZIP (textPDG)| `50 4B 03 04` ("PK..")                    |

Files whose payload is a standard format (JPEG/PNG/TIFF/JP2/DjVu/PDF) are
passed through unchanged by the reference converter, except DjVu which is
transcoded.

Text-type PDG files are encrypted ZIP archives whose members are PDF page
fragments; naming encodes page ranges (see §4).

For native 1-bit output, the PDF CCITT decode parameters explicitly set
`BlackIs1=true`, matching the encoder's packed input convention (0 = black,
1 = white). Omitting this flag inverts the rendered page in Poppler.

## 3. Page geometry and DPI

Page width/height are properties of the payload image itself (SOF marker
for JPEG, IHDR for PNG/TIFF/JP2). DPI may come from:

- JPEG: APP0 JFIF density units (EXIF density is not currently read)
- PNG: `pHYs` chunk (pixels per meter)
- container header (authoritative when present; exact offset TBD by
  corpus analysis — see §6)

When no valid DPI is known, 300 dpi matches the reference behavior on the
calibration books. Invalid values such as a 157 pixels/metre PNG density
(about 4 dpi), and screen-resolution hints below 100 dpi, are treated as
missing; valid image density at or above that threshold is preserved.

## 4. Naming convention and reading order

Page order is derived from file names:

- `covNNN` — cover (cov001 front, cov002 often the back cover)
- `bokNNN` — title page
- `fowNNN` — foreword / front matter
- `!NNNNN` — table of contents pages
- `legNNN` — copyright page
- `NNNNNN` — body pages, numbered by printed page number
- `appNNN` / `bacNNN` — appendix / back cover

Sort order: cover → bok → leg → fow → `!` → numeric body → appendix → bac,
then by number. The reference tool additionally offers "cov002 to the end".

## 5. Book metadata

- `bookcontents.dat` — table of contents (nested bookmark structure)
- `BookInfo.dat` — INI-style metadata (title, author, subject, keywords)
- `FreePic2Pdf.itf` — interface file the reference tool emits when
  producing per-layer images; records page width, layer mapping, bookmark
  tree, and section page numbering (cover/TOC/body segments).

## 6. Open questions for corpus analysis

Observed on the calibration corpus: the reference tool renders every page
of a book at one uniform width, sized as ``page_px * 72 / header_dpi``.
The engine uses valid image density and falls back to 300 dpi when density
is absent or nonsensical, which reproduces the known JPEG and PNG cases.
Proprietary container density fields remain a recovery target for uncommon
variants that carry no usable image density.

The exact byte layout of the proprietary header (per V1/V2 variant) is not
yet fully pinned down. It will be recovered by:

1. hex comparison across the sample corpus in `test-inbox/`
   (kept private; not part of this repository);
2. differential observation of the reference tool's per-file info output;
3. validating the self-developed decoder against the reference outputs
   until byte-identical page images are produced.

## 6b. V2 containers (recovered)

The container starts with `HH`. The original payload type is at `0x0E` and
the encryption family is at `0x0F`. The base payload offset and length are
little-endian u32 values at `0x18` and `0x1C`; page dimensions are u16 values
at `0x10` and `0x12`.

### Bitonal TIFF payloads

The native decoder reads the first TIFF directory and supports single-page,
single-channel, 1-bit images compressed with CCITT G4. Each strip is decoded
with a fresh reference row, the two photometric interpretations are normalized,
and row padding is discarded before the page is encoded into PDF. Other TIFF
compression schemes remain fallback cases.

### AA payloads

AA uses a fixed-key, 128-bit-block DEAL construction with DES as its round
function. Only the first 544 payload bytes are transformed: within each
32-byte group, the first 16 bytes are decrypted and the second 16 bytes are
left unchanged. A header marked with auxiliary type `0x86` requires an
additional fixed-key DEAL pass before the AA pass and a 49-pixel width
correction. JPEG data after the encrypted prefix remains byte-for-byte intact.
AA containers with payload tag `0x44` instead carry DjVu documents after the
same recovery; the tag keeps them out of the CCITT bitonal path. DjVu pages are
then decoded by DjVuLibre and bitonal masks are encoded as G4.

### AB payloads

AB derives a per-book DEAL-128 key by XORing header bytes `0x0C:0x1C` with
the fixed AA key. The dimensions are exchanged before key derivation. When
auxiliary type `0x86` is present, 49 is subtracted from the original width
before that exchange. The auxiliary layer is removed before the AB layer;
the same 544-byte prefix coverage as AA applies. AB samples carry JPEG or
DjVu payloads.

### 03/04/05 TEA payloads

The 03, 04 and 05 variants use the same block transform as 02, but XOR the
first eight bytes of the MD5 digest with a variant-specific constant before
creating the four key words. The 03 samples recover either complete JPEG
streams or black-first CCITT pages with optional JPEG layers. The 04 samples
recover JPEG streams, and the 05 samples recover single-page DjVu documents.
A base payload that already starts with `AT&TFORM` is passed through without
the TEA transform. This covers short, unencrypted DjVu pages even when the
family tag is 05.

Direct and 05 DjVu pages are rasterized with DjVuLibre. Its PNM output retains
bitonal, grayscale and RGB page types; bitonal rows are then encoded as G4 and
the other types are compressed without changing their samples. DjVu INFO
supplies the page density. JPEG layer records on a DjVu container are retained
as separate PDF images over the rasterized base.

### 00 and 02 bitonal payloads

The 00 variant applies no payload transform. Its bitonal stream uses the same
black-first CCITT representation described below; 00 containers with a JPEG
payload instead contain a complete JPEG stream at the declared payload offset.

The 02 bitonal variant derives a 128-bit key from MD5 of the 48-byte KeyData
field at `0x40`. Its 16-round, four-word TEA-like transform is applied to
consecutive 16-byte blocks; a final partial block is unchanged. The resulting
stream uses standard T.4 run codes and T.6 mode codes, but its line state is
not interchangeable with an ordinary PDF G4 stream: decoding starts with a
black run and a zero-based reference array. Decoded pixels are therefore
re-encoded with the project's validated G4 encoder.

### 11 bitonal payloads

The 11 variant applies two position-dependent byte substitutions before CCITT
decoding. Their positions are derived from the width, height, base payload
length and the unsigned 16-bit field at `0x5E`. All additions and multiplications
below use unbounded integers until the final modulo operation:

```text
p = (width * height) mod 256
h = ((length >> 8) * width) mod 256
l = (length >> 8) mod 256
u = (width | height) mod 256
t = (width + height + length) mod 256
d = (width - height) mod 256
s = (p * (width mod 256) + seed) mod 256
a = (250 + s + h*l + p*u - t*d) mod 512
b = (250 + u*u + t*d*p - s*h) mod 512
```

Sort `a` and `b` into `low` and `high`. Equal positions leave the payload
unchanged. Otherwise the stride is 19 when the positions differ by 17, or 17
for every other distance. In the original payload, set `low` to
`old[high] XOR old[high+stride]` and `high` to
`old[low] XOR old[low+stride]`. Reads beyond the declared payload are rejected.
The resulting stream uses the same black-first CCITT variant as 02.

### 1A Flate-compressed PDF fragments

A container with payload tag `0x46` and family `0x1A` holds a zlib stream. Its
recovery changes one byte at a position derived from the compressed length and
two fixed lookup sequences. If `p` is that position and `a` is the adjustment,
the reference position is `p//2 + a//2`. Unless both positions are equal, the
byte at `p` is XORed with the byte at the reference position; `a` is then
subtracted from it modulo 256. Out-of-range positions are rejected.

Inflating the recovered stream produces a complete PDF document, often with
multiple pages. Fragment filenames determine reading order. The native engine
uses pypdf to append these pages without rasterization, preserving page boxes
and content streams and importing fragment outlines. A BookInfo appendix, when
present, uses the first fragment's page dimensions. Mixing PDF fragments and
ordinary image pages in one book remains unsupported.

### Multilayer pages

The number of additional image layers is at `0x15`. Layer records begin at
`0x8C` and contain 20 bytes each: a type word, four u16 rectangle coordinates
(`x`, `y`, `right`, `bottom`), and u32 payload offset/length fields. Observed
type-1 layers contain complete JPEG streams. The PDF writer retains the base
image and places each JPEG over it using the recorded top-left-origin
rectangle; no JPEG layer is rasterized or recompressed.

Unseen encryption families still raise a fallback signal. Machine/account-
bound 6x and DRM variants are not implemented.

Related output rules: the reference emits section bookmarks and body-page
bookmarks, moves `cov002` to the end when it acts as a back cover, and appends
BookInfo.dat as a text page set in STSong-Light (UniGB-UCS2-H with UTF-16BE
character codes, Tm-per-line, first baseline height-79.2, 14 pt leading).

## 7. Scope notes

- Encrypted/DRM-protected PDG (unsupported by the reference tool as well).
- OCR is a separate processing step implemented with Tesseract; it is not
  part of the PDG container format.
