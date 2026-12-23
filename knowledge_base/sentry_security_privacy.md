# Sentry Mode, Security & Privacy Guide

## Sentry Mode Phantom Drain
- **Sentry Mode** keeps the vehicle's main computer and exterior cameras awake to record motion events, drawing roughly **250–300 watts** continuously — equivalent to about **1% battery drain every 1–2 hours** (or **6%–12% overnight / per 12-hour shift**).
- Sentry Mode automatically disables itself at **20% battery** to protect remaining driving range. Exclude trusted locations (Home, Work, Favorites) if you want to minimize standby drain.

## PIN to Drive & Valet Mode
- **PIN to Drive** requires a 4-digit code on the touchscreen before shifting out of Park, adding strong protection against relay attacks or stolen phone keys.
- **Valet Mode** caps maximum speed (70 mph), limits acceleration, locks the glovebox and frunk, hides navigation home/work favorites, and restricts profile edits.

## Virtual Key Least-Privilege Scopes
- Follow **least-privilege design** when pairing third-party apps or AI agents with Milo: grant read-only telemetry scopes by default, gate reversible convenience actions (cabin prep, nav) behind explicit confirmation, and isolate high-risk security actions behind separate sensitive-action approval.
