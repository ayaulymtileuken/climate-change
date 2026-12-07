import pandas as pd
import requests
from countries import ASIA_COUNTRIES, COUNTRY_BY_ISO3
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
WB_URL = "https://api.worldbank.org/v2/country/all/indicator/ER.H2O.FWST.ZS"
# open-meteo name - our column name
DAILY_VARS = {
    "precipitation_sum": "precipitation_mm",
    "temperature_2m_mean": "temperature_mean_c",
    "temperature_2m_max": "temperature_max_c",
    "et0_fao_evapotranspiration": "et0_mm",
}
class DataProviderError(RuntimeError):
    pass
def _get_json(url, params, timeout, what):
    try:
        resp = requests.get(url, params=params, timeout=timeout)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise DataProviderError(f"{what} request failed: {exc}") from exc
def _archive_params(lats, lons, start, end):
    return {
        "latitude": lats, "longitude": lons,
        "start_date": start, "end_date": end,
        "daily": ",".join(DAILY_VARS),
        "timezone": "UTC",
        "models": "era5_seamless",  # plain ERA5-Land has no precipitation
    }
def _to_frame(item):
    daily = item.get("daily") or {}
    dates = daily.get("time") or []
    frame = pd.DataFrame({"date": pd.to_datetime(dates)})
    for api_name, col in DAILY_VARS.items():
        values = daily.get(api_name)
        ok = isinstance(values, list) and len(values) == len(dates)
        frame[col] = pd.to_numeric(pd.Series(values if ok else [None] * len(dates)), errors="coerce")
    return frame
def fetch_asia_climate(year):
    frames = []
    for i in range(0, len(ASIA_COUNTRIES), 10):  # the API takes several points per call
        batch = ASIA_COUNTRIES[i:i + 10]
        params = _archive_params(",".join(str(c["lat"]) for c in batch),
                                 ",".join(str(c["lon"]) for c in batch),
                                 f"{year}-01-01", f"{year}-12-31")
        payload = _get_json(ARCHIVE_URL, params, 90, "Open-Meteo")
        items = payload if isinstance(payload, list) else [payload]
        if len(items) != len(batch):
            raise DataProviderError(f"Open-Meteo returned {len(items)} records for {len(batch)} locations.")
        for item, c in zip(items, batch):
            frame = _to_frame(item)
            if not frame.empty:
                frames.append(frame.assign(country=c["name"], iso3=c["iso3"], subregion=c["subregion"]))

    if not frames:
        raise DataProviderError("Open-Meteo returned no daily climate records.")
    result = pd.concat(frames, ignore_index=True)
    if result["precipitation_mm"].notna().sum() == 0:
        raise DataProviderError("Open-Meteo returned dates but no precipitation values.")
    return result


def fetch_country_history(lat, lon, start_year, end_year):
    params = _archive_params(lat, lon, f"{start_year}-01-01", f"{end_year}-12-31")
    frame = _to_frame(_get_json(ARCHIVE_URL, params, 90, "Open-Meteo history"))
    if frame["precipitation_mm"].notna().sum() == 0:
        raise DataProviderError("No historical precipitation returned for this point.")
    return frame


def fetch_world_bank_water_stress():
    payload = _get_json(WB_URL, {"format": "json", "per_page": 20000, "date": "2000:2025"}, 60, "World Bank")
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        raise DataProviderError("Unexpected response from the World Bank API.")

    rows = [
        {"iso3": r["countryiso3code"], "water_stress_pct": float(r["value"]), "water_stress_year": int(r["date"])}
        for r in payload[1]
        if r.get("countryiso3code") in COUNTRY_BY_ISO3 and r.get("value") is not None
    ]
    frame = pd.DataFrame(rows, columns=["iso3", "water_stress_pct", "water_stress_year"])
    # keep only the latest year per country
    return frame.sort_values("water_stress_year").drop_duplicates("iso3", keep="last").reset_index(drop=True)
