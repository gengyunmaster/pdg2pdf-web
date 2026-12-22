# pdg2pdf-web

Convert PDG e-books to PDF through a browser. Upload an archive (zip / rar /
7z / uvz) that contains a book's PDG page files, get a single PDF back — with
optional OCR text search. All processing happens server-side in a headless
Linux Docker container; users only need a browser.

## Features

- **Drag & drop upload** of zip/rar/7z/uvz archives; nested folders and
  password-protected archives (tried against a bundled word list) are handled.
  Member paths, file counts and expanded sizes are validated before extraction.
- **Self-developed conversion engine by default** (`engine/`, standard-library
  Python plus DjVuLibre for DjVu rasterization and pypdf for PDF fragment
  merging): PDG payload sniffing,
  reading-order sorting, JPEG pass-through (including grayscale JPEG), PNG
  decoding (gray/RGB/palette, including low-bit-depth images), bitonal CCITT G4
  TIFF decoding, CCITT G4 bitonal encoding, uniform page width, nested PDF
  bookmarks, BookInfo appendix page, CJK text rendering.
- **Per-book backend selection** in the UI: automatic mode, the self-developed
  native engine, or the Windows Pdg2Pic program under Wine. The selected
  backend is persisted with the job and shown in its status.
- **Automatic fallback** to the Wine wrapper for payload or encryption
  variants the native engine does not support. Native decoding covers the
  observed 00/02/03/11/AA bitonal pages (including JPEG overlays), 00/03/04
  JPEG, 05 DjVu (including JPEG overlays), AA JPEG/DjVu, AB JPEG/DjVu, and 1A
  Flate-compressed PDF fragments (see `docs/FORMAT.md`).
- **Optional OCR text layer for every user-selectable backend** (Tesseract,
  `chi_sim` + `eng`): the per-book checkbox adds selectable, searchable hidden
  text. Native conversions and the native CLI also honor `PDG2PDF_OCR=1`.
  Native pages are OCR'd during conversion; Pdg2Pic output and existing PDFs
  on the auto/Wine path are rendered and overlaid afterward, preserving their
  original image streams and bookmarks. Slower — roughly 5–15 s per page.
- Self-hosted single container; jobs are queued one at a time and survive
  restarts.

## Architecture

```
Browser ──upload archive──▶ FastAPI ──job queue──▶ Worker ──▶ PDF
                              │                        │
                              └── job status / download ◀┘
```

Backends (`PDG2PDF_CONVERTER` sets the server-wide default, initially `auto`):

- `auto` — run the native engine; if any page uses an unsupported payload or
  image encoding, fall back to the Wine wrapper for that book.
- `native` — the self-developed engine only. Unsupported books fail with a
  clear error instead of invoking Wine.
- `wine_pdg2pic` — the wrapper only (see "Wine wrapper backend" below).
- `echo` — self-test backend that emits a tiny blank PDF (no Wine, no
  engine; useful for development).

The upload form's **Backend** selector overrides the default per book with
`auto`, `native`, or `wine_pdg2pic`. **Server default** preserves the
configured backend (including `echo` during development). Native-only jobs
fail instead of silently falling back. OCR can be enabled with every
user-selectable backend: the native engine adds text during conversion, while
Pdg2Pic output and existing PDFs on the auto/Wine path are post-processed with
Poppler, Tesseract and pypdf. The API accepts the backend selection as a
multipart form field, for example:

```bash
curl -F 'file=@book.zip' -F 'backend=native' http://localhost:8000/api/jobs
```

`GET /api/config` reports the default backend and whether the BYOB Pdg2Pic
executable is available. Invalid user-supplied backend names are rejected;
`echo` is only available as an operator-configured default.

Repository layout:

```
app/            FastAPI service: upload API, job queue, static web UI
app/workers/    converter backends (auto / native / wine_pdg2pic / echo)
engine/         self-developed engine (spec in docs/FORMAT.md)
  pdgspec.py      payload sniffing, reading order, bookmark rules
  imgdec.py       PNG decoding (gray/RGB/1-bit/palette), JPEG info
  pdgdeal.py      fixed-key AA and derived-key AB DEAL decoding
  pdgccitt.py     V2 TEA decryption and 00/02/03/11/AA bitonal/multilayer decoding
  pdgfrag.py      V2 1A Flate-compressed PDF fragment recovery
  ccitt.py        CCITT T.6 (G4) encoder + decoder
  djvu.py         DjVuLibre decoding and PNM normalization
  pdfdoc.py       minimal PDF writer (images, text pages, outlines)
  ocr.py          Tesseract hidden-text layer
  convert.py      orchestration + `python -m engine.convert <dir> <out.pdf>`
driver/         Win32 C tools: the Wine message-level driver (pdrive_main.c
                -> pdgdrive.exe) and the window recon tools used to build it
docker/         Dockerfile (runtime image) + entrypoint
scripts/        e2e_test.sh, diff_corpus.py, pdfimg.py, recon.sh,
                analyze_corpus.py
wordlists/      bundled archive-password list (see below)
docs/FORMAT.md  clean-room PDG format notes recovered by this project
tests/          stdlib-only unit tests
```

## Quick start (from a clean clone)

Prerequisites: Docker with the Compose plugin (v2). Linux x86_64 host (the
Wine fallback needs 32-bit userland support, which the image handles itself).

```bash
# 1. Clone
git clone https://github.com/gengyunmaster/pdg2pdf-web.git
cd pdg2pdf-web

# 2. (Recommended) provide the Pdg2Pic executable (BYOB — not redistributed
#    here). Obtain it from the author's page and place it in vendor/:
#    https://www.cnblogs.com/stronghorse/  ("Pdg2Pic" section / linked netdisk)
mkdir -p vendor
cp /path/to/Pdg2Pic.exe vendor/

# 3. Build and start
docker compose up --build

# 4. Open http://localhost:8000 and upload a book archive.
```

Notes:

- Without `vendor/Pdg2Pic.exe` the image still builds and runs; the observed
  native V2 combinations listed above convert without Wine. Only unsupported
  variants and payloads need the Wine fallback and will fail clearly if the
  executable is absent.
- The archive password word list is bundled — nothing else to prepare.
- Choose **Backend** per upload: automatic, native-only, or Windows Pdg2Pic.
  Pdg2Pic requires the BYOB executable described above.
- Check **"OCR text layer"** with any user-selectable backend when you want
  selectable or searchable text. This also covers automatic Wine fallbacks;
  expect the conversion to take much longer.

## Offline deployment (export / import)

Once the image is built, **the machine running the container no longer needs
internet access**. End users only need network reachability to the host that
serves the web UI (e.g. `http://<host>:8000`); the service depends on no
other network service.

Export the image on the machine that built it (the archive is ~1–2 GB):

```bash
docker compose build
docker save pdg2pdf-web:latest | gzip > pdg2pdf-web.tar.gz
```

Copy `pdg2pdf-web.tar.gz` to the target machine by any means (USB, scp …).
The target machine only needs Docker installed — it does **not** need to be
online, and it does **not** need the source tree.

Import and run on the target machine (works fully offline):

```bash
gunzip -c pdg2pdf-web.tar.gz | docker load

docker run -d --name pdg2pdf --restart unless-stopped   -p 8000:8000   -v pdg2pdf-data:/srv/data   -e PDG2PDF_CONVERTER=auto   pdg2pdf-web:latest
```

Open `http://<host>:8000`.

Two optional mounts for the target machine:

- `-v /path/to/Pdg2Pic.exe:/srv/vendor/Pdg2Pic.exe:ro` — provide the BYOB
  binary for unsupported variants that still need the Wine wrapper.
- `-v /path/to/my-wordlist.txt:/srv/vendor/passwords.txt:ro` plus
  `-e PDG2PDF_PASSWORD_LIST=/srv/vendor/passwords.txt` — use your own
  archive password list.

## Configuration

Environment variables (set them in `docker-compose.yml` or via `-e`):

| Variable | Default | Meaning |
|---|---|---|
| `PDG2PDF_CONVERTER` | `auto` | Default backend: `auto`, `native`, `wine_pdg2pic`, `echo`; users can override per book except `echo`. |
| `PDG2PIC_EXE` | `/srv/vendor/Pdg2Pic.exe` | Path to the deployer-provided binary (BYOB). |
| `PDG2PDF_OCR` | off | Enable OCR for native conversions and the native CLI when the per-book checkbox is not selected. Wine and echo do not read this variable. |
| `PDG2PDF_PASSWORD_LIST` | bundled `wordlists/archive-passwords.txt` | One archive password per line, tried in order for encrypted archives. |
| `PDG2PDF_DATA_DIR` | `data/` under the project root; `/srv/data` in the image | Uploads, job state, results. Compose mounts the `pdg2pdf-data` volume at `/srv/data`. |
| `PDG2PDF_MAX_UPLOAD_MB` | `2048` | Upload size limit. |
| `PDG2PDF_MAX_EXTRACTED_MB` | `8192` | Maximum total expanded size of archive files. |
| `PDG2PDF_MAX_ARCHIVE_FILES` | `20000` | Maximum number of files in one archive. |
| `PDG2PDF_CONVERT_TIMEOUT` | `1800` | Wine/Pdg2Pic execution timeout (seconds). It does not limit native conversion, archive extraction, or OCR. |
| `PDG2PDF_RETENTION_HOURS` | `24` | Uploaded archives, result PDFs and job records older than this are deleted automatically (`0` = keep forever). |

## Storage retention

Uploaded archives, converted PDFs and job metadata live under
`PDG2PDF_DATA_DIR` (by default, Compose mounts `pdg2pdf-data` at `/srv/data`)
and would otherwise grow without bound. A built-in sweeper runs every 30
minutes and deletes a job's upload, result PDF and record once it finished more than
`PDG2PDF_RETENTION_HOURS` ago (default **24 hours**; set `0` to keep
everything). In-flight jobs are never touched, and leftover orphan files and
expired working directories left by a crash are swept too. Temporary working
directories are removed after each job regardless.

## The bundled word list

`wordlists/archive-passwords.txt` (315 entries) is a community-collected
list of passwords historically used on e-book sharing archives (zip/rar/7z
attachment passwords), gathered from public sources. It is redistributed
under this project's license. These passwords open **archive files only**;
PDG-level encryption is a separate matter (see Legal notes). Provide your own
list via `PDG2PDF_PASSWORD_LIST`.

## Native engine details

The default engine is written from our own format analysis
(`docs/FORMAT.md`). It uses the Python standard library for container and
image processing, DjVuLibre for DjVu rasterization, and pypdf for PDF fragment
merging:

- Complete JPEG, PNG, bitonal TIFF and DjVu payloads are handled natively.
  JPEGs are embedded byte-for-byte the way the reference tool does (modulo the
  Adobe APP14 segment, which the reference adds or removes); bitonal pages are
  re-encoded as CCITT G4 with our own T.6 encoder (validated with an
  independent renderer).
- Every page of a book is normalized to one width; bookmarks follow the
  reference rules (section first pages + body page numbers, `cov002` as back
  cover); `BookInfo.dat` becomes a searchable text page.
- V2 00 containers expose their payload directly; 02 and 03 bitonal pages use
  the recovered MD5/TEA and CCITT variant. 11 uses its recovered two-byte
  payload restoration. AA pages use fixed-key DEAL and AB pages derive a DEAL
  key from the header, including the auxiliary 0x86 layer. Multilayer pages
  preserve the base image and place JPEG layers at their original rectangles.
  V2 1A fragments are restored, inflated and merged with pypdf without
  rasterizing their original PDF content. Unsupported containers raise a
  fallback signal for `auto` rather than producing a partial PDF.

The private calibration corpus currently contains 48 valid books. Native
checks cover page counts, image streams and complete Poppler rendering.
Reference-tool differential results are tracked separately from native
validation. JPEG streams are normally byte-identical after APP14 normalization.
Intentional differences are reported rather than hidden: when the reference
emits inverted or blank pages from valid source images, the native engine
preserves the source pixels instead of reproducing that bug.

## Wine wrapper backend (BYOB)

For unsupported container variants, conversion can be performed by the original
freeware `Pdg2Pic` (by Jian Ma / strnghrs) running under Wine/Xvfb, driven
by a small Win32 message-level automation program (`driver/pdrive_main.c`,
cross-compiled with MinGW at image build time — no Windows machine needed).
It clicks the real UI: source folder picker (with a tree walk to a staging
directory), start button, auto-dismisses the statistics dialog, and collects
the produced PDF. **The Pdg2Pic binary is NOT part of this repository** —
each deployer provides their own copy in `vendor/`.

## Development

Local run without Docker (echo backend, no Wine needed):

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
PDG2PDF_CONVERTER=echo uvicorn app.main:app --reload
```

Tests use the Python standard library for unit coverage. Optional integration
tests run when Poppler, DjVuLibre, Tesseract and/or pypdf are available (all
are included in the Docker image) and are skipped when those tools are absent:

```bash
python3 -m unittest discover -s tests
```

End-to-end smoke test inside the built image (requires the BYOB exe and a
sample archive):

```bash
cp /path/to/Pdg2Pic.exe vendor/
docker compose build
docker run --rm -v "$PWD/vendor:/opt/orig:ro" \
  -v /path/to/sample.zip:/opt/fake/sample.zip:ro \
  -v "$PWD/scripts:/srv/scripts:ro" \
  pdg2pdf-web sh -c \
  'cp /opt/orig/Pdg2Pic.exe /srv/vendor/ && cp /opt/fake/sample.zip /tmp/ && BOOK_ZIP=/tmp/sample.zip sh /srv/scripts/e2e_test.sh'
```

Differential testing against reference outputs (used during development):

```bash
python3 -m scripts.diff_corpus <inbox_dir> <oracle_pdf_dir> <map.json>
```

The `driver/` directory also contains the recon tools (`windowdump`,
`clickdump`) used to discover the UI layout; see `driver/README.md` and
`scripts/recon.sh`.

## Known limitations

- Only the observed V2 combinations listed above are supported natively.
  Other encryption families (including machine/account-bound 6x and DRM) and
  unseen variants remain outside the native decoder and may require the BYOB
  wrapper.
- JPEG2000 payloads: not present in our calibration corpus; the engine raises
  `UnsupportedPayload` and the `auto` backend falls back.
- OCR quality depends on Tesseract (`chi_sim`); weak on old prints and
  handwriting. Post-processing large Pdg2Pic PDFs is CPU-intensive because
  every page is rendered and recognized; blank pages may have no text layer.
- Page width follows supported image density metadata, with a 300 DPI fallback
  when density is missing or invalid. Unrecovered proprietary header fields
  may still affect scaling on uncommon variants (see `docs/FORMAT.md` §6).
- One job runs at a time by design; scale by running more containers.

## Deployment security

The application has no built-in authentication or per-user job isolation.
Anyone who can reach the web port can list jobs and download their PDFs. For
an Internet-facing or shared deployment, put it behind an authenticated
reverse proxy and apply appropriate request-size and rate limits there. Keep
the container port private on trusted-only installations.

## Legal notes

- `Pdg2Pic` is freeware by Jian Ma (strnghrs), distributed from his blog.
  This project does not redistribute his binary or documentation. The author
  has given personal consent for a CLI/Web port; every deployer should
  obtain the program from the author's own distribution channels.
- This tool is for converting PDG files you are legally entitled to use, for
  personal reading. Encrypted/DRM-protected PDG is out of scope.
- Archive password guessing is limited to the bundled word list (or a
  user-supplied one) and exists solely to open archives you own.

## Roadmap

- [x] Project skeleton: FastAPI app, job queue, archive extraction
- [x] Wine wrapper backend (Win32 driver) + Dockerfile
- [x] Self-developed engine as the default backend (auto-fallback)
- [x] Web UI: drag & drop, inline errors, per-job metadata
- [x] Bookmarks, BookInfo text page, CJK appendix
- [x] CCITT G4 encoding for bitonal pages
- [x] OCR text layer (Tesseract), per-book option
- [x] End-to-end and differential testing
- [x] Observed V2 00/02/03/04/05/11/1A/AA/AB container combinations,
      bitonal layers, JPEG overlays, and PDF fragment merging
      (implementation and format notes in `engine/pdgdeal.py`,
      `engine/pdgccitt.py`, and `docs/FORMAT.md`)
- [x] Direct and V2 05 DjVu payload support through DjVuLibre
- [ ] JPEG2000 payload support (needs sample books)
- [x] Storage retention (auto-delete uploads/PDFs/records after 24 h by default)
- [ ] First release

## License

Apache-2.0. See [LICENSE](LICENSE).
