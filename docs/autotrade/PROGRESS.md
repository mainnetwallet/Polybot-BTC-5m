# Auto Trade progress
Branch: feature/auto-trade | PR: https://github.com/mainnetwallet/Polybot-BTC-5m/compare/main...feature/auto-trade

## Milestones
- [ ] M0 recon + docs (SPEC written)
- [ ] M1 config
- [ ] M2 pure engine + tests
- [ ] M3 bot integration
- [ ] M3b feature log + report
- [ ] M4 API/WS/analytics
- [ ] M5 web
- [ ] M6 desktop
- [ ] M7 Android
- [ ] M8 docs
- [ ] M9 regression

## Last completed step
SPEC.md written.
## Next step
Recon of settings/runtime/bot.py, then M1.
## Decisions & open questions
See SPEC.md.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
none
