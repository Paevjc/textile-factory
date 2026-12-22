# Engineering instructions
- Maintain standalone project boundaries; never add personal details, real images, credentials, inventory databases or external project dependencies.
- Product priority: cloud GPT-6.3 Astra vision + structured action proposals, persistent inventory, review, outfit customizer, dated plans and confirmed wear history. Retain offline demo/manual mode for tests; no WAN calls during tests.
- Treat model results as untrusted; preserve chronology and keep wear, availability, location and calendar semantics separate. Never infer removal from absence alone.
- Default to localhost, no telemetry; enable cloud only explicitly at runtime. Test via synthetic fixtures and mock transport.
- Run `python -m unittest discover -s tests -v`,  `python -m compileall -q textile tests`, `node --check static/app.js` and `node tests/frontend_camera.cjs` before pushing. Document untested integrations; do not claim real detection from scripted fixtures.

- Live camera: only literal private IPv4 and fixed CameraWebServer ports. Never send live previews to the cloud or persist camera addresses; explicit snapshots reuse the existing capture pipeline.
