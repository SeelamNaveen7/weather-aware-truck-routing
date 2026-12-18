# Weather-Aware Truck Routing

## Live Demo

- **Hosted Application:** https://weather-aware-truck-routing-1vb8.onrender.com/
- **GitHub Repository:** https://github.com/SeelamNaveen7/weather-aware-truck-routing

> Note: Render free-tier hosting may take 50 seconds or more to start. Live weather data depends on Open-Meteo API availability and rate limits.
A full-stack logistics dashboard that calculates Heavy Goods Vehicle (HGV) truck routes using **OpenRouteService**, evaluates ETA-based weather hazards along each route using **Open-Meteo**, recommends the safest route, and visualizes a **0–48 hour regional weather risk heatmap** on an interactive **React Leaflet** map.

---

## Features

- **HGV Truck Routing (Up to 3 Alternative Routes)**:
  - Accepts place names/addresses or `lat, lng` coordinates for origin and destination.
  - Separates **Cargo Load Weight** (used for weather wind-load rules) from **Gross Vehicle Weight (GVW)** (used for OpenRouteService `driving-hgv` road/bridge restrictions).
  - Automatically falls back to the primary route with a warning banner when long-distance trips exceed OpenRouteService's public alternative-route distance limit, and clearly states when only 1 route is available.
- **ETA-Based Weather Checkpoints (Every 10 / 25 / 50 Miles)**:
  - Samples checkpoints along each route polyline and calculates each checkpoint's estimated arrival time (ETA) from the departure date and time.
  - Queries Open-Meteo hourly forecasts (`temperature_2m`, `rain`, `precipitation`, `snowfall`, `visibility`, `wind_speed_10m`, `wind_gusts_10m`) in UTC.
- **Assessment Weather Risk Scoring & Safest Route Recommendation**:
  - Evaluates Wind (mph), Rain (in/hr), Snow (in/hr), and cargo load rules (`> 30,000 lbs` at `45–54 mph`, `> 40,000 lbs` at `35–44 mph`, `>= 55 mph` for any load) across **5 risk categories**: **Low**, **Moderate**, **High**, **Severe**, and **No Travel** (plus **Unknown** when forecasts are unavailable).
  - Computes distance-weighted risk miles per route and recommends the safest route by exact priority: **1) Exclude No Travel**, **2) Fewest Severe miles**, **3) Fewest High miles**, **4) Lowest average risk**, **5) Shortest travel time**.
  - Highlights freezing temperatures (`<= 0 °C`) / potential black ice advisories, clearly distinguishes unavailable weather data from Low risk, and notes that risk scores are forecast-based estimates.
- **Interactive Map & 0–48 Hour Corridor Forecast Heatmap**:
  - Renders routes in distinct colors on OpenStreetMap via React Leaflet with interactive checkpoint markers and detailed weather popups.
  - Provides a **0–48 hour forecast slider** (`+0h` to `+48h`), heatmap visibility toggle, and 5-category color-coded risk legend backed by a single batched Open-Meteo corridor request.

---

## Tech Stack

- **Frontend**: React 19, Vite 7 (`@rollup/wasm-node` override for Windows Application Control compatibility), React Leaflet 5, Leaflet 1.9
- **Backend**: Python 3.12, Django 6.1, Django REST Framework, `django-cors-headers`, `python-dotenv`
- **External APIs**:
  - [OpenRouteService / HeiGIT](https://openrouteservice.org/) (`api.heigit.org/openrouteservice` & `api.heigit.org/pelias/v1`)
  - [Open-Meteo](https://open-meteo.com/) (`api.open-meteo.com/v1/forecast`, primary weather provider, no API key required)
  - [MET Norway Locationforecast 2.0](https://api.met.no/weatherapi/locationforecast/2.0/documentation) (`api.met.no`, automatic keyless fallback when Open-Meteo is rate-limited, requires `User-Agent` attribution)

---

## Project Structure

```text
weather-aware-truck-routing/
├── backend/
│   ├── api/
│   │   ├── services/
│   │   │   ├── metnorway.py          # Keyless MET Norway fallback client & normalizer
│   │   │   ├── openmeteo.py          # Per-cell cached Open-Meteo client & 429 fallback
│   │   │   ├── openrouteservice.py   # HeiGIT ORS geocoding & HGV directions client
│   │   │   ├── route_sampling.py     # Haversine checkpoint sampling & ETA calculator
│   │   │   ├── weather_heatmap.py    # Corridor-aligned 0-48h weather risk grid builder
│   │   │   ├── weather_risk.py       # 5-level risk scoring, load rules & priority order
│   │   │   └── weather_routing.py    # Orchestrates route weather enrichment
│   │   ├── serializers.py            # DRF input validation & weight conversion
│   │   ├── tests.py                  # Unit & API tests (mocked upstream APIs)
│   │   ├── urls.py                   # /api/health/, /api/routes/, /api/weather-heatmap/
│   │   └── views.py                  # DRF API endpoints
│   ├── config/
│   │   ├── settings.py               # Environment-driven Django & CORS/CSRF settings
│   │   └── urls.py
│   ├── .env.example                  # Backend environment variable template
│   ├── manage.py
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   │   ├── CheckpointList.jsx    # Selected route checkpoint table
│   │   │   ├── ForecastSliderBar.jsx # 0-48h forecast slider, toggle & summary strip
│   │   │   ├── RouteComparisonCards.jsx # Route cards, recommendations & ice warnings
│   │   │   ├── RouteForm.jsx         # Trip form & client-side validation
│   │   │   ├── RouteMap.jsx          # Leaflet map, polylines & checkpoint markers
│   │   │   └── WeatherHeatmapLayer.jsx # Canvas heatmap overlay & grid cell popups
│   │   ├── utils/
│   │   │   └── weatherFormatters.js  # Formatting, color mapping & coordinate parsing
│   │   ├── App.css
│   │   ├── App.jsx
│   │   ├── index.css
│   │   └── main.jsx
│   ├── .env.example                  # Frontend environment variable template
│   ├── index.html
│   ├── package.json
│   └── vite.config.js
├── .gitignore
└── README.md
```

---

## Setup Instructions

### 1. Backend Setup (Django)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `backend/.env` and set:
- `DJANGO_SECRET_KEY`: A long random secret key.
- `OPENROUTESERVICE_API_KEY`: Your OpenRouteService / HeiGIT API key.

Run migrations and start the backend server:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

### 2. Frontend Setup (React + Vite)

```powershell
cd frontend
Copy-Item .env.example .env
npm.cmd install
npm.cmd run dev
```

Open `http://localhost:5173` in your browser.

---

## API Endpoints

- `GET /api/health/` — Returns backend health status, service name, environment, and UTC timestamp.
- `POST /api/routes/` — Resolves origin/destination, fetches up to 3 HGV routes, samples weather checkpoints at `10`, `25`, or `50` mile intervals, computes ETA-based risk scores, and recommends the safest route.
- `POST /api/weather-heatmap/` — Returns a corridor-aligned grid (up to 25 points) across `0–48` hourly forecast frames from `reference_datetime`.

---

## Architecture

1. **Client (`frontend/`)**: React + Vite SPA renders the trip input form, React Leaflet map, `0–48` hour forecast slider, route comparison cards, and checkpoint table. It communicates only with the Django backend (`VITE_API_BASE_URL`) and never holds external API keys.
2. **API & Routing (`backend/api/services/openrouteservice.py`)**: Django REST Framework validates inputs, geocodes place names via HeiGIT Pelias (`/pelias/v1/search`), and fetches up to 3 `driving-hgv` GeoJSON routes using Gross Vehicle Weight restrictions.
3. **Checkpoint Sampling & Weather (`route_sampling.py`, `openmeteo.py`)**: Samples checkpoints every `10`, `25`, or `50` miles along each route, interpolates each checkpoint's ETA from `departure_datetime`, and batch-fetches Open-Meteo hourly forecasts.
4. **Risk Engine & Heatmap (`weather_risk.py`, `weather_heatmap.py`)**: Scores each checkpoint across the 5 assessment categories, computes distance-weighted risk miles, selects the safest route by priority order, and builds the 49-frame (`0–48h`) corridor heatmap in a single Open-Meteo batch call.

---

## Risk Calculation Logic

Open-Meteo metric values are converted to imperial units (`km/h → mph`, `mm → in/hr`, `cm → in/hr`) and evaluated per checkpoint using the highest severity across Wind (`max(wind_speed, wind_gusts)`), Rain, Snow, and Cargo Load rules:

| Risk Category | Wind (mph) | Rain (in/hr) | Snow (in/hr) | Cargo Load Rules |
|---|---|---|---|---|
| **Low** | `< 25` | `< 0.10` | `< 0.5` | — |
| **Moderate** | `25 – 34.99` | `0.10 – 0.24` | `0.5 – 0.99` | — |
| **High** | `35 – 44.99` | `0.25 – 0.49` | `1.0 – 1.99` | — |
| **Severe** | `45 – 54.99` | `0.50 – 1.00` | `2.0 – 3.0` | Wind `35–44 mph` & Cargo `> 40,000 lbs` → **Severe** |
| **No Travel** | `>= 55` | `> 1.00` | `> 3.0` | Wind `>= 55 mph` (any load) or `45–54 mph` & Cargo `> 30,000 lbs` → **No Travel** |

- **Distance-Weighted Risk Miles**: Each checkpoint covers a Voronoi midpoint segment along the route so category miles sum to total route distance.
- **Route Recommendation Priority**:
  1. Exclude any route with **No Travel** conditions (if all routes are `No Travel`, no route is recommended).
  2. Fewest **Severe** miles.
  3. Fewest **High** miles.
  4. Lowest distance-weighted **average risk score**.
  5. Shortest **travel duration** (tie-breaker).
- **Missing Data & Advisories**: Missing/out-of-window forecasts are marked `Unknown` (`Weather Unavailable`) and never treated as `Low`. Freezing temperatures (`<= 0 °C`) and low visibility (`< 1000 m`) are flagged as advisory warnings.

---

## Testing & Verification

### Backend Tests
```powershell
backend\.venv\Scripts\python.exe backend\manage.py check
backend\.venv\Scripts\python.exe backend\manage.py test api -v 2
```

### Frontend Lint & Production Build
```powershell
cd frontend
npm.cmd run lint
npm.cmd run build
```

---

## Known Limitations

- **Alternative Routes on Long Trips**: OpenRouteService's public API restricts `alternative_routes` on long-distance routes (typically > 100 km). When that occurs, the backend automatically falls back to returning the primary route with a `warning` banner.
- **Forecast Horizon**: The application currently requests 3 days of hourly weather forecasts to reduce API usage. Forecasts outside the available window are marked as unavailable.
- **Heatmap Grid Resolution**: The regional heatmap uses corridor-based sampling or a 3x3 fallback grid.
- **API Rate Limits**: Weather forecasts are cached in 10-minute time buckets. If Open-Meteo returns HTTP 429, weather data is marked as unavailable rather than safe.
- **Heatmap Grid Resolution**: The regional heatmap uses a `5 × 5` (`25`-point) grid so the entire 48-hour regional forecast can be fetched in a single Open-Meteo batch request.
- **Windows PowerShell Note**: If PowerShell script execution is `Restricted`, use `npm.cmd` instead of `npm`.
