#!/usr/bin/env bash
# Prints the wild invoices from their sources on macOS. The PDFs are committed and pinned in
# digests.json; CI never runs this, because a new Chrome or macOS would change the bytes.
# Run it only to add or replace an invoice, then update digests.json and the labels.
set -euo pipefail
cd "$(dirname "$0")"
chrome="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# LibreOffice is not installed on the Mac, so it runs from this image, pinned by digest.
libreoffice="linuxserver/libreoffice@sha256:2c7371433a759d1e76e785e57c7aa4b8230fa9b6b46e42e9318b158cd81a93d1"

for name in "$@"; do
  case "$name" in
    chrome-*)
      # --no-pdf-header-footer keeps the file path and print date off the page.
      "$chrome" --headless --disable-gpu --no-pdf-header-footer \
        --print-to-pdf="$PWD/$name.pdf" "file://$PWD/$name.html" 2>/dev/null
      ;;
    quartz-1)
      # cupsfilter prints plain text through cgtexttopdf, Quartz's text filter.
      /usr/sbin/cupsfilter -t "Invoice" "$name.txt" > "$name.pdf" 2>/dev/null
      ;;
    quartz-*)
      swift rtf2pdf.swift "$name.rtf" "$PWD/$name.pdf"
      ;;
    libreoffice-*)
      # The source is a flat ODF text (.fodt) or a .docx. --rm removes the container when
      # soffice exits.
      source="$name.fodt"
      [[ -f "$source" ]] || source="$name.docx"
      docker run --rm --name "docket-wild-$name" -e HOME=/tmp -v "$PWD:/work" -w /work \
        --entrypoint soffice "$libreoffice" --headless --convert-to pdf "$source" >/dev/null
      ;;
    *)
      echo "unknown invoice: $name" >&2
      exit 2
      ;;
  esac
  shasum -a 256 "$name.pdf"
done
