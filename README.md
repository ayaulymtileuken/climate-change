# Asia Water Intelligence (Streamlit)

It is a Streamlit prototype for exploring climate-related water pressure across East, Southeast, South, Central, West, and North Asia.

## Features

- Asia-wide interactive choropleth and country selection.
- Official country-level water-stress indicator (SDG 6.4.2 / World Bank WDI `ER.H2O.FWST.ZS`, sourced from FAO AQUASTAT).
- Daily historical climate values from Open-Meteo Historical Weather API using ERA5-Seamless: precipitation, mean/max temperature, and reference evapotranspiration (ET₀).
- Longest dry spell calculated from consecutive days with daily precipitation below 1 mm.
- Transparent environmental pressure screening index with factor breakdown and explicit missing-data handling.
- What-if scenario calculator for precipitation, temperature, water demand, and water-storage assumptions.
- Historical trend charts for a selected country.
- OpenRouter-powered contextual AI assistant, defaulting to the free-model router.

## Run locally

Python 3.10+ is recommended.

## Enable the AI assistant with OpenRouter

1. Create an account and an API key at [OpenRouter](https://openrouter.ai/).
2. Free model variants are available without purchasing credits, subject to OpenRouter's current free-tier limits.
3. Create the Streamlit secrets file

## Public data providers

1. **Climate:** [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api), using the **ERA5-Seamless** model. Open-Meteo documents this as a combined ERA5 / ERA5-Land source that enables the derived ET₀ variable while retaining the precipitation coverage needed by the app. The app requests daily precipitation (mm), 2 m mean and maximum temperature (°C), and reference evapotranspiration ET₀ (mm). Values are sampled at one representative point per country, not an area-weighted national average.
2. **National water stress:** [World Bank WDI indicator ER.H2O.FWST.ZS](https://data.worldbank.org/indicator/ER.H2O.FWST.ZS), whose source is FAO AQUASTAT. This is SDG indicator 6.4.2. The latest observation year differs across countries.
3. **Indicator definition and categories:** [UN SDG 6 Data — indicator 6.4.2](https://www.sdg6data.org/en/indicator/6.4.2).

## Important interpretation limits

- ERA5-Seamless is reanalysis, not a live sensor feed or a direct station observation.
- The climate screening index is a prototype analytical measure, not an official water-scarcity measure, probability, or operational warning.
- It uses a representative point per country, so it cannot describe within-country variation.
- Missing observations remain missing; they are never replaced with zero.
- The longest dry spell is computed from consecutive daily precipitation values below 1 mm. Missing precipitation values break a dry-spell run.
- Water-stress reporting is a national indicator, while climate values are point-based reanalysis. They have different geographic meanings.
- The scenario simulator is an illustrative sensitivity tool, not a validated forecast
- OpenRouter free-model availability and rate limits are controlled by OpenRouter and upstream model providers. Free models may be temporarily unavailable or slower.
- AI responses are grounded in the country context passed by the app. They are not a substitute for official water-resource advice!
