/* Auto-generated from knowledge_base/*.md by knowledge_rag.py -- do not edit by hand */
window.MILO_KNOWLEDGE_DOCS = [
  {
    "doc": "austin_san_antonio_corridor.md",
    "title": "Austin–San Antonio I-35 Corridor Planning",
    "chunk_count": 4,
    "sections": [
      "Corridor Overview & Supercharger Stops",
      "Highway Speed & Aerodynamic Drag",
      "12-Hour Shift Commute Planning"
    ],
    "content": "# Austin–San Antonio I-35 Corridor Planning\n\n## Corridor Overview & Supercharger Stops\n- The **I-35 Austin–San Antonio corridor** spans roughly **80 miles** city-to-city (160 miles round trip).\n- Key Supercharger staging stops along I-35 include **Buda**, **San Marcos**, and **New Braunfels**, giving reliable top-up coverage even during heavy traffic or detours.\n- Target arriving at your destination or next charger with a **15%–20% range buffer** (~35–50 miles) to absorb I-35 congestion, weather shifts, or unexpected errands.\n\n## Highway Speed & Aerodynamic Drag\n- Aerodynamic drag scales with the **square of speed** (power scales with the cube). Cruising at **75–80 mph** on I-35 or SH-130 consumes roughly **20%–30% more energy per mile** than cruising at **65–70 mph**.\n- If battery margin is tight, dropping cruise speed by **5–8 mph** recovers meaningful range immediately without needing an extra charging stop.\n\n## 12-Hour Shift Commute Planning\n- Before a **12-hour shift**, verify Milo's charge limit is set to **80%** overnight on Level 2 home charging so you start with full commuter buffer.\n- Account for parked drain during a 12-hour shift (Sentry Mode + hot cabin overheat protection can consume **5%–10%** over 12 hours). If starting the shift below 50%, plan a quick 10-minute Supercharger splash in San Marcos or New Braunfels on the drive home.\n"
  },
  {
    "doc": "autopilot_fsd_safety.md",
    "title": "Autopilot & FSD Safety Guidelines",
    "chunk_count": 3,
    "sections": [
      "Driver Supervision Requirements",
      "Weather, Glare & Construction Zone Limits",
      "Speed Offset & Lane-Change Behavior"
    ],
    "content": "# Autopilot & FSD Safety Guidelines\n\n## Driver Supervision Requirements\n- Autopilot and Full Self-Driving (Supervised) are **Level 2 driver-assistance systems**, not autonomous driving. The driver remains legally responsible at all times.\n- Keep your eyes on the road and hands ready to take over immediately; the cabin camera monitors attention and issues visual/audible alerts (and strikeouts) if driver attention lapses.\n\n## Weather, Glare & Construction Zone Limits\n- Tesla Vision relies exclusively on exterior cameras. Heavy rain, road spray, low sun glare, fog, or faded lane markings can degrade lane tracking or cause conservative speed slowdowns.\n- In active **I-35 construction zones**, shifted cones, sudden merges, and temporary lane paint frequently confuse driver-assist planners — disengage early and drive manually through work zones.\n\n## Speed Offset & Lane-Change Behavior\n- Configure a sensible **speed offset** and choose between **Chill**, **Average**, or **Assertive** lane-change profiles to match traffic density.\n- Never rely on driver-assist to react to stationary emergency vehicles, road debris, or sudden cut-ins without active supervision.\n"
  },
  {
    "doc": "charging_battery_health.md",
    "title": "Charging & Battery Health Guide",
    "chunk_count": 6,
    "sections": [
      "Daily Charge Limits (LFP vs. NMC)",
      "Supercharging Taper Curve & Preconditioning",
      "Cold-Weather Range & Efficiency Metrics"
    ],
    "content": "# Charging & Battery Health Guide\n\n## Daily Charge Limits (LFP vs. NMC)\n- **NMC / NCA packs (Long Range & Performance):** Set daily charge limit to **80%** for regular commuting to minimize calendar aging and lithium plating. Reserve **90%–100%** for road trips and start driving soon after reaching 100%.\n- **LFP packs (Standard Range RWD):** Tesla recommends charging to **100% at least once per week** so the Battery Management System (BMS) stays calibrated for accurate state-of-charge (SoC) estimates.\n- Avoid leaving the pack sitting below **10%** or at **100%** for multi-day periods, especially in high Texas summer heat.\n\n## Supercharging Taper Curve & Preconditioning\n- DC fast charging peaks earliest at low SoC (**10%–25%**, up to **250 kW** on V3/V4 Superchargers) and tapers sharply above **80%** to protect cell chemistry.\n- For the fastest road-trip cadence, charge from **10% to 70%–80%** rather than waiting for 95%–100%.\n- Always route to the Supercharger in Tesla Navigation so Milo automatically triggers **battery preconditioning**, warming the pack to optimal DC fast-charge temperature before arrival.\n\n## Cold-Weather Range & Efficiency Metrics\n- Cold ambient temperatures (< 45°F) increase internal battery resistance, reduce regenerative braking until the pack warms, and add cabin heating load — typically causing a **15%–30% range reduction**.\n- Track efficiency in **Wh/mi** (watt-hours per mile) or **mi/kWh**: a Model 3 typically averages **230–270 Wh/mi** (~3.7–4.3 mi/kWh) at moderate speeds. Preconditioning while plugged in uses wall power instead of battery range.\n"
  },
  {
    "doc": "climate_cabin_comfort.md",
    "title": "Climate & Cabin Comfort Guide",
    "chunk_count": 3,
    "sections": [
      "Weather-Aware Cabin Preconditioning",
      "Heat Pump Efficiency & Defrost Power Budget",
      "Dog Mode, Camp Mode & Keep Climate On"
    ],
    "content": "# Climate & Cabin Comfort Guide\n\n## Weather-Aware Cabin Preconditioning\n- Start cabin preconditioning **10–15 minutes before departure** so seats, steering wheel, and interior air reach target comfort (safe lab bounds: **60°F–82°F**).\n- When plugged in at home, preconditioning draws from shore power rather than the traction battery, preserving full trip range.\n\n## Heat Pump Efficiency & Defrost Power Budget\n- Modern Tesla vehicles use an **Octovalve heat pump**, which is roughly **2x–3x more efficient** than legacy resistive PTC heaters in mild-to-cool weather (30°F–60°F).\n- Full **Max Defrost** peaks at **3–6 kW** of electrical draw (roughly 10–20 miles of rated range per hour if unplugged). Run defrost briefly to clear glass, then switch to Auto climate to conserve battery.\n\n## Dog Mode, Camp Mode & Keep Climate On\n- **Keep Climate On** maintains cabin temperature during quick errands; **Dog Mode** displays cabin temperature on the center screen; **Camp Mode** keeps climate, USB ports, and 12V power active overnight (disables Sentry and walk-away lock).\n- All three modes automatically shut off if the battery drops to **20% SoC** and send a phone alert — always verify sufficient battery before enabling them.\n"
  },
  {
    "doc": "sentry_security_privacy.md",
    "title": "Sentry Mode, Security & Privacy Guide",
    "chunk_count": 4,
    "sections": [
      "Sentry Mode Phantom Drain",
      "PIN to Drive & Valet Mode",
      "Virtual Key Least-Privilege Scopes"
    ],
    "content": "# Sentry Mode, Security & Privacy Guide\n\n## Sentry Mode Phantom Drain\n- **Sentry Mode** keeps the vehicle's main computer and exterior cameras awake to record motion events, drawing roughly **250–300 watts** continuously — equivalent to about **1% battery drain every 1–2 hours** (or **6%–12% overnight / per 12-hour shift**).\n- Sentry Mode automatically disables itself at **20% battery** to protect remaining driving range. Exclude trusted locations (Home, Work, Favorites) if you want to minimize standby drain.\n\n## PIN to Drive & Valet Mode\n- **PIN to Drive** requires a 4-digit code on the touchscreen before shifting out of Park, adding strong protection against relay attacks or stolen phone keys.\n- **Valet Mode** caps maximum speed (70 mph), limits acceleration, locks the glovebox and frunk, hides navigation home/work favorites, and restricts profile edits.\n\n## Virtual Key Least-Privilege Scopes\n- Follow **least-privilege design** when pairing third-party apps or AI agents with Milo: grant read-only telemetry scopes by default, gate reversible convenience actions (cabin prep, nav) behind explicit confirmation, and isolate high-risk security actions behind separate sensitive-action approval.\n"
  },
  {
    "doc": "tesla_fleet_api_architecture.md",
    "title": "Tesla Fleet API & Agent Architecture Guide",
    "chunk_count": 4,
    "sections": [
      "ECDSA P-256 Virtual Keys & Signed Commands",
      "Vehicle Wake Budgets & Sleep Preservation",
      "Command Risk Tiers & Deterministic Guardrails"
    ],
    "content": "# Tesla Fleet API & Agent Architecture Guide\n\n## ECDSA P-256 Virtual Keys & Signed Commands\n- Modern Tesla vehicles enforce the **Vehicle Command Protocol (VCP)**: commands are cryptographically signed using an **ECDSA P-256** private key paired as a virtual key on the vehicle.\n- Keep private keys out of source repositories and prompts; sign commands only inside a dedicated, least-privilege execution layer after deterministic policy checks pass.\n\n## Vehicle Wake Budgets & Sleep Preservation\n- Polling live vehicle data with a forced wake brings computers online for **10–15 minutes** (~200–300W draw) and consumes paid API wake quota.\n- Read cached or logged telemetry first whenever Milo is asleep, and enforce a **daily wake budget cap** (e.g., 10 live wakes/day) so runaway loops cannot drain the battery or exhaust API credits.\n\n## Command Risk Tiers & Deterministic Guardrails\n- Classify every agent tool into three tiers: **read** (telemetry, efficiency logs, knowledge search — no confirmation needed), **write_reversible** (cabin prep, nav, charge target — requires dry-run preview or explicit human confirmation), and **write_sensitive** (security state changes — requires both confirmation and a separate sensitive-action flag).\n- Never rely solely on LLM prompts for safety: pair prompt-injection scanning, tool allow-lists, strict JSON Schema bounds, confirmation gates, and wake budgets in code.\n"
  },
  {
    "doc": "tires_tpms_maintenance.md",
    "title": "Tires, TPMS & Routine Maintenance Guide",
    "chunk_count": 4,
    "sections": [
      "Cold Tire Pressure & Low-PSI Penalties",
      "Tire Rotation & Routine Service Intervals"
    ],
    "content": "# Tires, TPMS & Routine Maintenance Guide\n\n## Cold Tire Pressure & Low-PSI Penalties\n- Tesla recommends **42 PSI (cold)** for most Model 3 and Model Y wheel packages (always verify the driver-side B-pillar door jamb placard).\n- Running under-inflated tires at **33–35 PSI** increases rolling resistance (costing **3%–5% range**), accelerates uneven outer-shoulder tread wear, raises tire heat buildup at highway speeds, and triggers a **TPMS low-pressure alert** (~20% below placard).\n- Check tire pressures **cold** (before driving or after parked 3+ hours), especially during sudden Texas cold fronts where every **10°F drop** lowers tire pressure by roughly **1 PSI**.\n\n## Tire Rotation & Routine Service Intervals\n- **Tire rotation:** Every **6,250 miles** (or when tread depth difference exceeds 2/32 in / 1.5 mm) to counter EV torque wear.\n- **Cabin air filter:** Replace every **2 years** (or annually in dusty Central Texas corridors) to maintain HVAC airflow and prevent musty odor.\n- **Brake fluid health check:** Test every **4 years** and replace if moisture content is elevated; clean and lubricate brake calipers annually in wet or salted climates since regenerative braking reduces mechanical pad use.\n- **Wiper blades & washer fluid:** Inspect blades every 6–12 months and keep non-silicone washer fluid topped off for clear Autopilot camera visibility.\n"
  },
  {
    "doc": "troubleshooting_alerts.md",
    "title": "Troubleshooting & Common Alerts Guide",
    "chunk_count": 4,
    "sections": [
      "MCU Touchscreen Dual-Scroll-Wheel Reboot",
      "Manual Charge-Port Latch Release",
      "12V / 16V Low-Voltage Battery & Phone Key BLE"
    ],
    "content": "# Troubleshooting & Common Alerts Guide\n\n## MCU Touchscreen Dual-Scroll-Wheel Reboot\n- If the center touchscreen freezes, lags, or loses audio/cellular connectivity, perform a **soft MCU reboot**: press and hold **both steering-wheel scroll wheels simultaneously for ~10 seconds** until the screen goes black and the Tesla \"T\" logo appears.\n- A soft reboot restarts the infotainment computer without affecting the high-voltage drive inverter, though it is safest to perform while **parked**.\n\n## Manual Charge-Port Latch Release\n- If a charge handle is stuck and the app or touchscreen will not release it, open the rear trunk and pull the **manual charge-port release cable** located behind the left-side interior trunk trim panel.\n- Verify the vehicle is unlocked and charging has stopped before pulling the latch cable gently.\n\n## 12V / 16V Low-Voltage Battery & Phone Key BLE\n- A **Low-Voltage (12V/16V) battery warning** means the auxiliary battery powering locks, computers, and contactors is degrading; schedule replacement immediately before the car becomes unresponsive and cannot close HV contactors.\n- If **Phone Key (BLE)** fails to connect: toggle phone Bluetooth off/on, verify the Tesla app has background location/Bluetooth permissions, avoid battery-saver killing the app, and always carry a physical **NFC Key Card** as backup.\n"
  }
];
