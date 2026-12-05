# RecoverReady Field Report

Field Report uses Next.js App Router and React. The existing FastAPI simulator
provides the catalog, plans, and exercise evidence.

## Windows launch

Double-click `Start Field Report.bat`. The launcher starts the simulator on
port 8080 and Next.js on port 3000 by default. It picks an available port
when the preferred one is occupied and prints the resulting address. It installs frontend dependencies on the
first run. Python dependencies are listed in the repository's `code/requirements.txt`.

## Manual launch

Start the existing FastAPI simulator on port 8080. Inside this UI directory,
copy `.env.example` to `.env.local` and set `NEXT_PUBLIC_API_BASE_URL` to the
simulator address. Then run:

```sh
npm install
npm run dev
```

Open `http://localhost:3000/` for Field Report. The component gallery at `/design` is only available in development. For the production launch use `docker compose up --build` from the repository root. Saved links at `/console?run=…` redirect to Field Report.

## Live integration tests

See [the API contract](INTEGRATION.md) for endpoint mappings and service setup.
After building the UI, run the following in PowerShell from the repository root.
The tests start both services with temporary SQLite state and use the real API.

```powershell
python -m pip install playwright
python -m playwright install chromium
$env:RR_RUN_FULL_STACK = '1'
python -m pytest code/test/test_full_stack.py -q
```

Set `RR_TEST_BROWSER` to an installed Chromium or Chrome executable to use it instead.
