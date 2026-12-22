# Test fixtures

Real responses, recorded from the live services.

| File | Source |
|---|---|
| `meteo_france_*.json` | Météo-France, vigilance map (`CDP_CARTE_EXTERNE.json`), archived on [data.gouv.fr](https://files.data.gouv.fr/meteofrance/data/vigilance/metropole/2026/). Licence Ouverte / Open Licence (Etalab). Modified: only a few entries of `domain_ids` are kept, the structure is unchanged. |
| `geo_api_*.json` | [geo.api.gouv.fr](https://geo.api.gouv.fr), queried with town centre coordinates. Licence Ouverte / Open Licence (Etalab). |
| `overpass_error.html` | Error page returned with HTTP 200 by a public Overpass server. |
