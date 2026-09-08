"""Download the front-end assets the portal serves locally.

The deployment server has no public internet access, so Bootstrap and Chart.js
are vendored into static/vendor/ and served from the app itself rather than a
CDN. Run this ONCE from a machine that does have internet (your workstation),
then commit the downloaded files.

    python scripts/fetch_vendor.py

The files are then part of the app folder and deploy with it.
"""
from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

VENDOR_DIR = Path(__file__).resolve().parents[1] / "m365insights" / "static" / "vendor"

ASSETS = {
    "bootstrap.min.css":
        "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css",
    "bootstrap.bundle.min.js":
        "https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js",
    "chart.umd.min.js":
        "https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js",
}

# Minimum plausible size for each asset, guarding against a proxy error page
# being saved in place of the real file.
MIN_BYTES = 20_000


def download(only: list[str] | None = None, *, timeout: int = 60,
             quiet: bool = False) -> list[str]:
    """Download the vendored assets. Returns a list of failure descriptions.

    Importable so the application can reuse it on startup rather than
    duplicating the URLs and the size guard.
    """
    VENDOR_DIR.mkdir(parents=True, exist_ok=True)
    failures = []
    wanted = {k: v for k, v in ASSETS.items() if only is None or k in only}

    for filename, url in wanted.items():
        target = VENDOR_DIR / filename
        try:
            if not quiet:
                print(f"Downloading {filename} ...", end=" ", flush=True)
            with urllib.request.urlopen(url, timeout=timeout) as response:
                content = response.read()
            if len(content) < MIN_BYTES:
                raise ValueError(
                    f"only {len(content)} bytes - looks like an error page, "
                    f"not the real asset")
            target.write_bytes(content)
            if not quiet:
                print(f"OK ({len(content) // 1024} KB)")
        except Exception as exc:
            if not quiet:
                print("FAILED")
            failures.append(f"  {filename}: {exc}")
    return failures


def main() -> int:
    failures = download()
    if failures:
        print("\nSome assets could not be downloaded:")
        print("\n".join(failures))
        print("\nIf your network blocks the CDN, download these URLs manually")
        print(f"in a browser and save them into:\n  {VENDOR_DIR}")
        for filename, url in ASSETS.items():
            print(f"  {filename}\n    {url}")
        return 1

    print(f"\nAll assets saved to {VENDOR_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
