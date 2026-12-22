# Baseline verification

Verified locally before repository push (Python 3.12):

- 18 automated tests passed: synthetic setup and rescan, duplicate prevention, rail removal and empty hanger, bulk return, hidden folded items, ambiguous counts and individual review, cross-area move, stale observations, delayed wear confirmation, independent favorites/calendar/history, retries, camera and phone HTTP ingestion, restart persistence, model confidence gate, malformed ranking fallback, unknown model ID rejection, and mock Astra structured response contract.
- Python byte-compilation, JavaScript syntax check, dependency consistency, and Git diff whitespace check passed.
- Real Uvicorn HTTP smoke test passed for health, app HTML/JS/CSS, OpenAPI, synthetic catalog, saved image serving and recommendations.
- Browser end-to-end interaction test could not run because Chromium's executable was absent; visual/interactive UI verification remains outstanding.
- Arduino CLI was unavailable; ESP32 sketch is an uncompiled integration reference. Physical XIAO connection and wardrobe views are untested.
- No actual cloud request or personal photos were used. The Astra transport is tested against a mocked response; live access, schema compatibility, confidence calibration, garment-level accuracy and cost remain outstanding.

Run the local application, use the synthetic demo, then test real photos with a privately configured authorized cloud account. Keep cloud automatic updates off until a held-out wardrobe trial establishes a threshold. Never commit runtime data or secrets.
