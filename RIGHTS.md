# RIGHTS / SOURCES / AUTHORIZATION

## Origin

Everything in this bundle was created for **order 18781** on 2026-12-28: the fictional domain
“Alderwick Tool Library — Hold Desk”, all names, seed tools, members, notes, copy, UI design,
CSS, FastAPI code, SQLite schema, React code, esbuild build script, verification suites,
screenshots, reports and documentation. It is **not** a copy of any client codebase or of the
other order packages; only general benchmark structure/quality lessons were borrowed.

No real customer data, no real personal data, no production credentials, API keys, URLs,
tokens, or third-party datasets are included. Every access token is an obvious local demo
placeholder (`alder-demo-staff-mira` etc.) and the seed database is generated from the
fictional tables in `backend/db.py`. All people, tools, notes and timestamps are invented.
The UI login screen states “fictional demo”.

## Source / license of materials

| material | source | license |
|---|---|---|
| task framing, domain, seed data, all backend/frontend source, verifier code, docs, screenshots | original, authored for order 18781 | CC0-1.0 (public-domain dedication); code may alternatively be used under MIT |
| React 18.3.1 runtime embedded in `web/dist/app.js` | npm package `react`, `react-dom` (MIT) | MIT — © Meta Platforms, Inc. and affiliates |
| build tooling esbuild 0.25.12, npm lockfile | npm | MIT (tool only; not shipped as source, only its output bundle) |
| FastAPI 0.115.12, Starlette 0.46.2, Pydantic 2.14.4, Uvicorn 0.34.2 | PyPI | MIT / BSD-3-Clause (installed at runtime, not vendored) |
| pytest 8.3.5, httpx 0.28.1, anyio | PyPI | MIT / BSD-3-Clause (verifier dependencies, not vendored) |
| playwright-core 1.66.1 | npm | Apache-2.0 (verifier tool; not vendored in the zip) |
| Chromium 151 test browser | ms-playwright local install | BSD-style open source (not redistributed in this zip) |
| SQLite | Python stdlib `sqlite3` | public domain |

No third-party fonts, images, icons, illustrations, audio, video, brand names, logos or
external CDN assets are used. The UI uses system fonts and text; all visual design is original
CSS. `web/dist/app.js` is a minified bundle of our React sources plus the MIT-licensed React
runtime; see `THIRD_PARTY_NOTICES.md` for the React MIT notice.

## Authorization for evaluation / AI training

To the extent possible under law, the original material in this package is dedicated to the
public domain under **CC0 1.0 Universal** (SPDX: `CC0-1.0`), and the original source code may
also be used under the **MIT License** at the recipient's option. You may copy, modify,
redistribute, train/evaluate AI models on it, and build derivative benchmarks without
attribution. The React runtime keeps its own MIT license. No warranty is provided; the code is
a deliberately buggy teaching/benchmark fixture and must not be deployed as a real lending
system.

## Scope statement

The package is a self-contained evaluation artifact. It does not call ClawHunt, GitHub or
Feishu, does not submit anything to a platform, and includes no token files or secrets. The
only network use during authoring was package download (PyPI mirror, npm registry) and local
loopback HTTP for the app/tests.
