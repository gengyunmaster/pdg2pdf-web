# Phase A image: Debian + Wine32 + Xvfb + the web service.
#
# The Pdg2Pic binary is NOT shipped in this repository (BYOB). Place
# Pdg2Pic.exe (obtain it from the author's page, see README.md) into
# vendor/ before building, or mount it at runtime.

FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    WINEDEBUG=-1

# Wine32 (the app is a 32-bit PE), Xvfb for headless GUI, 7z for archives
# (p7zip-rar lives in non-free), MinGW to cross-compile the Win32 driver.
RUN dpkg --add-architecture i386 \
 && sed -i 's/^Components: main$/Components: main contrib non-free non-free-firmware/' \
        /etc/apt/sources.list.d/debian.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
        wine wine32 xvfb xauth p7zip-full p7zip-rar \
        tesseract-ocr tesseract-ocr-chi-sim poppler-utils poppler-data \
        djvulibre-bin \
        python3 python3-pip \
        gcc-mingw-w64-i686 make \
        ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /srv

# Python dependencies
COPY requirements.txt ./
RUN pip3 install --break-system-packages --no-cache-dir -r requirements.txt

# Application + driver build + bundled archive-password word list
COPY app ./app
COPY driver ./driver
COPY engine ./engine
COPY wordlists ./wordlists
RUN make -C driver \
 && rm -rf driver/*.o

# Initialize a Wine prefix at build time so first boot is fast.
# BYOB: place Pdg2Pic.exe in vendor/ before building; the whole
# directory is copied (an empty vendor/ still builds fine).
COPY vendor/ /srv/vendor/
RUN mkdir -p /srv/vendor \
 && WINEPREFIX=/srv/.wine xvfb-run -a wine wineboot --init \
 && WINEPREFIX=/srv/.wine wineserver -w

COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENV PDG2PDF_CONVERTER=auto \
    PDG2PIC_EXE=/srv/vendor/Pdg2Pic.exe \
    PDG2PDF_DATA_DIR=/srv/data \
    WINEPREFIX=/srv/.wine

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/ >/dev/null || exit 1
CMD ["/entrypoint.sh"]
