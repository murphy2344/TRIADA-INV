# TRIADA-INV Mini App

Mobile-first Telegram Mini App frontend foundation.

## Local verification

The legacy workspace currently contains an incomplete `artifacts/api-server` package with missing workspace dependencies. Until that separate scaffold is repaired, install and verify this package in isolation:

```bash
cd artifacts/miniapp
pnpm install --ignore-workspace
./node_modules/.bin/tsc -p tsconfig.json --noEmit
./node_modules/.bin/vite build
./node_modules/.bin/vite --host 0.0.0.0
```

Vite development mode enables the clearly labelled interface preview. A production build opened outside Telegram remains locked unless `?preview=1` is deliberately supplied.

For a separate static-site deployment, set `VITE_API_BASE` to the HTTPS origin of the TRIADA-INV Python service. The backend must set `MINIAPP_ORIGIN` to the exact static-site origin; wildcard CORS is intentionally unsupported.

## Safety state

- All visible market and portfolio figures are interface demo data and carry a persistent demo banner.
- No provider secret is used or bundled.
- Telegram `initData` is sent to `/api/miniapp/session` and must pass server-side HMAC and freshness validation before the interface unlocks.
- Do not deploy this foundation as a live financial-data surface until the authenticated API replaces demo data.

See `docs/mini_app_product_spec.md` for the consolidated product contract.
