# Third-party notices (tools / runtime dependencies)

The original content of this bundle is CC0-1.0 (code also MIT at your option), see `RIGHTS.md`.
The following third-party components are referenced/installed via package managers and keep
their own licenses. Nothing here is a claim of ownership over them.

## React (runtime embedded in web/dist/app.js)

Copyright (c) Facebook, Inc. and its affiliates.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software
and associated documentation files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING
BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Tools and libraries (not redistributed as source in this zip)

- **esbuild** — MIT, © Evan Wallace. Used at build time.
- **FastAPI** — MIT, © Sebastián Ramírez and contributors. Runtime dependency installed via pip.
- **Starlette** — BSD-3-Clause, © Encode OSS Ltd.
- **Pydantic / pydantic-core** — MIT, © Samuel Colvin and contributors.
- **Uvicorn** — BSD-3-Clause, © Encode OSS Ltd.
- **httpx** — BSD-3-Clause, © Encode OSS Ltd.
- **anyio** — MIT, © Alex Grönholm.
- **pytest** — MIT, © Holger Krekel and contributors.
- **playwright-core** — Apache-2.0, © Microsoft Corporation. Used only by the UI verifier.
- **Chromium** — BSD-style, The Chromium Authors. Installed separately via ms-playwright; not
  included in this archive.
- **SQLite** — public domain, D. Richard Hipp and contributors; used via Python's stdlib.

Installed versions and lockfiles: `solution/workspace/requirements*.txt`,
`solution/workspace/web/package-lock.json`, `verifier/requirements.txt`,
`verifier/package-lock.json`. `node_modules/` and `.venv/` are excluded from the zip as
required by the delivery convention.
