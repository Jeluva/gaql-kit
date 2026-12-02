# gaql-kit

CLI chica en Python (solo biblioteca estándar) para trabajar con consultas **GAQL** de la Google Ads API.
**Es un proyecto de práctica** para mi portfolio, no un producto.

## Qué hace

- `build`: arma una consulta GAQL desde flags (recurso, campos, `WHERE`, `DURING`, `ORDER BY`, `LIMIT`).
- `lint`: revisa una consulta con chequeos heurísticos (sintaxis básica, campos mal formados, rangos `DURING`
  inválidos, métricas sin filtro de fecha, `cost_micros` con decimales, comillas dobles). No reemplaza la validación de la API.
- `report`: toma un JSON de respuesta (`search`/`searchStream`) y lo muestra como tabla o CSV, convirtiendo
  `costMicros` a moneda y calculando CTR, CPC y CPA.
- `run`: ejecuta la consulta contra la API REST (`googleAds:searchStream`) y aplica `report` al resultado.

## Cómo correrlo

Requiere Python 3.9+.

```bash
python3 gaql_kit.py build campaign -f campaign.name -f metrics.clicks --during LAST_7_DAYS --order-by metrics.clicks --desc --limit 5
python3 gaql_kit.py lint examples/consulta.gaql
python3 gaql_kit.py report examples/respuesta.json            # o --format csv
python3 -m unittest discover -s tests
```

Para `run` hacen falta credenciales propias de Google Ads (token de desarrollador y OAuth):

```bash
export GOOGLE_ADS_DEVELOPER_TOKEN=... GOOGLE_ADS_CUSTOMER_ID=123-456-7890
export GOOGLE_ADS_ACCESS_TOKEN=...      # o GOOGLE_ADS_CLIENT_ID / CLIENT_SECRET / REFRESH_TOKEN
# opcionales: GOOGLE_ADS_LOGIN_CUSTOMER_ID, GOOGLE_ADS_API_VERSION (default v22)
python3 gaql_kit.py run examples/consulta.gaql --format csv
```

## Qué está probado y qué no

- `build`, `lint` y `report` se corrieron con los ejemplos de `examples/` (datos inventados).
- `run` se probó solo contra un servidor HTTP local simulado (test): verifica URL, headers y cuerpo.
  **No lo probé contra la API real de Google** porque requiere un token de desarrollador aprobado.
  La versión de la API por defecto puede quedar vieja; se cambia con `GOOGLE_ADS_API_VERSION`.
