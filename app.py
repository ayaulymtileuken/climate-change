#loading necessary datasets
import json
import os
from datetime import datetime, timezone
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st
from countries import ASIA_COUNTRIES, COUNTRY_BY_ISO3, COUNTRY_BY_NAME
from data_provider import fetch_asia_climate, fetch_country_history, fetch_world_bank_water_stress
from risk_engine import simulate_scenario, summarize_climate
#we are calling the streamlit for building the interface and page configurations, such as 
#.hero and .kpi that are responsible for margins, background, fonts etc
st.set_page_config(page_title="Climate Change", layout="wide") #sets the browser-tab title and wide page layout
st.markdown("""
<style>
.block-container { padding-top: 1.3rem; max-width: 1500px; }
[data-testid="stSidebar"] { background: #f4f7fa; }
.hero { padding: 1.1rem 1.35rem; border: 1px solid #dbe5ec; border-radius: 14px;
        background: linear-gradient(110deg, #f4f8fb, #edf5f6); margin-bottom: 1rem; }
.eyebrow { color: #2d7b83; text-transform: uppercase; letter-spacing: .12em; font-size: .72rem; font-weight: 700; }
.hero h1 { color: #10243a; font-size: 2rem; margin: .25rem 0 0 0; }
.kpi { border: 1px solid #dce5eb; border-radius: 12px; padding: .9rem 1rem; background: white; min-height: 112px; }
.kpi-label { color: #64748b; font-size: .78rem; font-weight: 650; text-transform: uppercase; }
.kpi-value { color: #10243a; font-size: 1.7rem; font-weight: 750; margin-top: .25rem; }
.kpi-note { color: #718096; font-size: .75rem; margin-top: .2rem; }
</style>
<div class="hero">
  <div class="eyebrow">Climate and water in Asia</div>
  <h1>Climate Change</h1>
</div>
""", unsafe_allow_html=True)

#Source references, map layers and scenario presets
SOURCES = {
    "Open-Meteo Historical Weather API (ERA5-Seamless)": "https://open-meteo.com/en/docs/historical-weather-api",
    "World Bank WDI / FAO AQUASTAT, ER.H2O.FWST.ZS": "https://data.worldbank.org/indicator/ER.H2O.FWST.ZS",
    "UN SDG 6 indicator 6.4.2": "https://www.sdg6data.org/en/indicator/6.4.2",
    "FAO water scarcity": "https://www.fao.org/land-water/water/water-scarcity/en/",
}
MAP_LAYERS = { #defines the metrics available on the map; each specifies the dataframe column, display label, unit and color scale
    "Official water stress (SDG 6.4.2)": ("water_stress_pct", "Water stress", "%", "YlOrRd"),
    "Climate screening index": ("climate_score", "Climate screening index", "score", "YlOrRd"),
    "Annual precipitation": ("annual_precip_mm", "Annual precipitation", "mm", "Blues"),
    "Mean temperature": ("mean_temp_c", "Mean air temperature", "°C", "OrRd"),
    "Longest dry spell": ("longest_dry_days", "Longest dry spell", "days", "YlOrBr"),
}
PRESETS = {  #scenario settings like rain cut %, temp rise °C, demand rise %, storage cut %
    "Custom": (0, 0.0, 0, 0),
    "Moderate drought": (15, 1.5, 10, 10),
    "Severe drought": (30, 3.0, 25, 25),
}


# openrouter configurations
def config(name, default=None):
    try:
        value = st.secrets.get(name)
    except Exception:
        value = None
    return value or os.getenv(name, default)

#sending the request to the language model
def ask_llm(api_key, model, messages):
    try:
        max_tokens = max(512, min(int(config("OPENROUTER_MAX_TOKENS", 2400)), 8192))
    except ValueError:
        max_tokens = 2400
    try:
        resp = requests.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "HTTP-Referer": "https://localhost",
                     "X-Title": "Climate Change Asia Dashboard"},
            json={"model": model, "messages": messages, "temperature": 0.25, "max_tokens": max_tokens},
            timeout=120,)
    except requests.RequestException as exc:
        raise RuntimeError(f"Could not reach OpenRouter: {exc}") from exc
    try:
        body = resp.json()
    except ValueError:
        raise RuntimeError(f"OpenRouter returned non-JSON data (HTTP {resp.status_code}).")
    choice = (body.get("choices") or [{}])[0]
    err = body.get("error") or choice.get("error")
    if not resp.ok or err:
        msg = err.get("message") if isinstance(err, dict) else err
        hint = {401: "Check your API key.", 403: "Check your API key.",
                402: "Check your credits and use a :free model.",
                429: "Rate limit hit, try again or pick another free model."}.get(resp.status_code, "")
        raise RuntimeError(f"OpenRouter error (HTTP {resp.status_code}): {msg or body}" + (f" ({hint})" if hint else ""))
    text = choice.get("message", {}).get("content")
    if isinstance(text, list):  
        text = "\n".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in text)
    if not (text or "").strip():
        raise RuntimeError(f"The model returned no text (finish_reason={choice.get('finish_reason')}, "
                           f"model={body.get('model')}). Try another free model or raise OPENROUTER_MAX_TOKENS.")
    return text.strip()


# caching and safe data loading 
cached_climate = st.cache_data(ttl=8 * 3600, show_spinner=False)(fetch_asia_climate) #caches data for 8 h
cached_water = st.cache_data(ttl=24 * 3600, show_spinner=False)(fetch_world_bank_water_stress) #caches data for 24 h
cached_history = st.cache_data(ttl=24 * 3600, show_spinner=False)(fetch_country_history) #caches data for 24h

def load(fn, *args): #a reusable wrapper
    try:
        return fn(*args), None
    except Exception as exc:
        return pd.DataFrame(), str(exc)
#building the combined country table (climate results + official water-stress indicator by country; iso3-3 letter country code)
def build_summary(climate, water):
    cols = ["annual_precip_mm", "mean_temp_c", "longest_dry_days"]
    rows = []
    for iso3, group in (climate.groupby("iso3") if not climate.empty else []):
        s = summarize_climate(group)
        rows.append({"iso3": iso3, **{c: s[c] for c in cols},
                     "climate_score": s["risk"]["score"], "climate_category": s["risk"]["category"]})
    out = pd.DataFrame(ASIA_COUNTRIES).merge(
        pd.DataFrame(rows, columns=["iso3", *cols, "climate_score", "climate_category"]), on="iso3", how="left")
    wcols = ["iso3", "water_stress_pct", "water_stress_year"]
    return out.merge(water[wcols] if not water.empty else pd.DataFrame(columns=wcols), on="iso3", how="left")

# helper functions for display and country selection
def fmt(value, digits=1, suffix=""):
    return "N/A" if value is None or pd.isna(value) else f"{value:,.{digits}f}{suffix}"
def kpi_row(items):
    for col, (label, value, note) in zip(st.columns(len(items)), items):
        col.markdown(f'<div class="kpi"><div class="kpi-label">{label}</div><div class="kpi-value">{value}</div>'
                     f'<div class="kpi-note">{note}</div></div>', unsafe_allow_html=True)
def water_label(v):
    # SDG 6.4.2 bands
    for limit, name in ((25, "No stress / low"), (50, "Low"), (75, "Medium")):
        if v < limit:
            return name
    return "High" if v <= 100 else "Critical"
def make_map(df, metric, label, unit, scale, year):
    df = df.assign(**{metric: pd.to_numeric(df[metric], errors="coerce")}).dropna(subset=[metric])
    if df.empty:
        return None
    years = df["water_stress_year"] if metric == "water_stress_pct" else year
    hover = (f"<b>%{{customdata[0]}}</b><br>%{{customdata[1]}}<br>{label}: %{{z:.2f}} {unit}"
             "<br>Year: %{customdata[2]}<extra></extra>")
    fig = go.Figure([
        go.Choropleth( #colors countries
            locations=df["iso3"], z=df[metric], locationmode="ISO-3", colorscale=scale,
            marker_line_color="#d8e0e8", marker_line_width=0.55,
            colorbar=dict(title=dict(text=f"{label}<br>{unit}", side="right"), thickness=14, len=0.72),
            customdata=df[["name", "subregion"]].assign(year=years).to_numpy(), hovertemplate=hover,
        ),
    ])
    fig.update_layout(
        height=570, margin=dict(l=0, r=0, t=8, b=0), paper_bgcolor="white", showlegend=False,
        geo=dict(scope="asia", projection_type="natural earth", showland=True, landcolor="#f1f4f6",
                 showocean=True, oceancolor="#eaf2f7", showcountries=True, countrycolor="#cbd5df",
                 showcoastlines=True, coastlinecolor="#cbd5df", showframe=False,
                 lataxis_range=(-15, 80), lonaxis_range=(25, 180)),
    )
    return fig
def clicked_iso3(state):
    for point in state.get("selection", {}).get("points", []):
        custom = point.get("customdata") or []
        if custom and custom[0] in COUNTRY_BY_ISO3:
            return custom[0]
def pick_country(label, key):
    idx = names.index(st.session_state.country) if st.session_state.country in names else 0
    st.session_state.country = st.selectbox(label, names, index=idx, key=key)
    return COUNTRY_BY_NAME[st.session_state.country]
def daily_for(country):
    return climate_df[climate_df["iso3"] == country["iso3"]] if not climate_df.empty else climate_df


# sidebar and data loading
with st.sidebar:
    st.markdown("### Climate Change")
    page = st.radio("Workspace", ["Dashboard", "Scenario Lab", "Historical Trends", "AI Assistant"],
                    label_visibility="collapsed")
    st.divider()
    year = st.selectbox("Climate observation year", list(range(2025, 2018, -1)))
    st.caption("Latest complete calendar years are used. ERA5 is reanalysis, not a live sensor.")
    region = st.selectbox("Geographic coverage", ["All Asia"] + sorted({c["subregion"] for c in ASIA_COUNTRIES}))
    st.divider()

with st.spinner("Loading.."):
    climate_df, climate_err = load(cached_climate, year)
    water_df, water_err = load(cached_water)
if climate_err:
    st.warning("Climate data could not be loaded " + climate_err)
if water_err:
    st.warning("Water-stress data could not be loaded " + water_err)

retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
summary_df = build_summary(climate_df, water_df)
if region != "All Asia":
    summary_df = summary_df[summary_df["subregion"] == region]
names = summary_df["name"].tolist()
if st.session_state.get("country") not in names:
    st.session_state.country = "Kazakhstan" if "Kazakhstan" in names else names[0]
#Detailed profile for a selected country
def country_detail(country):
    row = summary_df[summary_df["iso3"] == country["iso3"]].iloc[0]
    summary = summarize_climate(daily_for(country))
    st.subheader(country["name"])
    st.caption(f"{country['subregion']} · representative point (lat {country['lat']:.2f}, lon {country['lon']:.2f}). "
               f"Data retrieved {retrieved_at}.")

    if summary:
        risk = summary["risk"]
        kpi_row([
            ("Annual precipitation", fmt(summary["annual_precip_mm"], 0, " mm"), f"Open-Meteo · {year}"),
            ("Mean air temperature", fmt(summary["mean_temp_c"], 1, " °C"), f"Daily mean · {year}"),
            ("Longest dry spell", fmt(summary["longest_dry_days"], 0, " days"), "Daily precipitation < 1 mm"),
            ("Climate screening", fmt(risk["score"], 0, "/100"), risk["category"]),
        ])
    else:
        st.info("No climate observations for this point, so no climate score is calculated")

    st.markdown("#### Official national water-stress indicator")
    if pd.notna(row["water_stress_pct"]):
        st.metric("Level of water stress", f"{row['water_stress_pct']:.1f}%", water_label(row["water_stress_pct"]))
        st.caption(f"Observation year: {int(row['water_stress_year'])}. Freshwater withdrawals as a share of available "
                   "renewable freshwater, after environmental flow requirements. FAO AQUASTAT via World Bank "
                   "(ER.H2O.FWST.ZS).")
    else:
        st.info("No reported SDG 6.4.2 value for this country. Missing values are not replaced with zero.")

    if summary and summary["risk"]["components"]:
        st.markdown("#### Climate risk factor breakdown")
        comp = pd.DataFrame(summary["risk"]["components"])
        fig = px.bar(comp, x="score", y="factor", orientation="h", range_x=[0, 100], color="score",
                     color_continuous_scale="YlOrRd", labels={"score": "Normalized factor score (0–100)", "factor": ""})
        fig.update_layout(height=250, margin=dict(l=0, r=5, t=10, b=5), coloraxis_showscale=False)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        st.dataframe(comp.rename(columns={"factor": "Factor", "score": "Factor score",
                                          "weight": "Normalized weight", "evidence": "Observed evidence"}),
                     hide_index=True, width="stretch")
        st.caption("Weights: atmospheric water-balance pressure 50%, longest dry spell 30%, hot-day exposure 20% "
                   "Thresholds are illustrative and not independently validated")
    st.markdown("#### Evidence and limitations")
    st.markdown(
        "- **Climate data:** daily ERA5-Seamless reanalysis via Open-Meteo, one representative coordinate per country.\n"
        "- **Water stress:** national reporting from FAO AQUASTAT via World Bank WDI. Observation years vary.\n"
        "- **Interpretation:** the climate index is not a direct measure of water scarcity, household access, "
        "reservoir storage or the probability of a shortage."
    )
    slug = country["name"].lower().replace(" ", "-")
    st.markdown(
        f"- [World Bank climate knowledge portal](https://climateknowledgeportal.worldbank.org/country/{slug})\n"
        "- [World Bank SDG 6.4.2 indicator](https://data.worldbank.org/indicator/ER.H2O.FWST.ZS)\n"
        "- [UN SDG 6 Data, indicator 6.4.2](https://www.sdg6data.org/en/indicator/6.4.2)"
    )


# Dashboard page
if page == "Dashboard":
    st.markdown("### Asia overview")
    st.caption(f"Observation year: {year} · Coverage: {region}")
    if climate_df.empty:
        st.info("Climate overview cards will show up once the Open-Meteo API returns data.")
    else:
        kpi_row([
            ("Countries with climate data", str(summary_df["climate_score"].notna().sum()),
             f"of {len(summary_df)} in current filter"),
            ("Average screening index", fmt(summary_df["climate_score"].mean(), 0, "/100"), "Exploratory indicator"),
            ("High / critical screens", str(summary_df["climate_category"].isin(["High", "Critical"]).sum()),
             "Countries in current filter"),
            ("Average annual rainfall", fmt(summary_df["annual_precip_mm"].mean(), 0, " mm"),
             f"Representative points · {year}"),
        ])
    st.markdown("#### Water-stress and climate screening map")
    metric, label, unit, scale = MAP_LAYERS[st.selectbox("Map layer", list(MAP_LAYERS))]
    fig = make_map(summary_df, metric, label, unit, scale, year)
    if fig is None:
        st.warning("No values for this map layer. Countries with missing observations are left blank, not filled in.")
    else:
        state = st.plotly_chart(fig, width="stretch", on_select="rerun",
                                key="asia_map")
        if iso3 := clicked_iso3(state):
            st.session_state.country = COUNTRY_BY_ISO3[iso3]["name"]
        if metric == "water_stress_pct":
            st.caption("Source: World Bank WDI / FAO AQUASTAT SDG 6.4.2. "
                       "Countries without a value stay uncolored.")
        else:
            st.caption(f"Source: Open-Meteo ERA5-Seamless, {year}. One representative point per country "
                       " Click a country or use the selector below.")
    country_detail(pick_country("Inspect a country", "dash_country"))
#scenario page 
elif page == "Scenario Lab":
    st.markdown("### What-if scenario lab")
    st.caption("Change the indices to see how climate could change. "
               "Illustrative scenarios, not forecasts.")
    country = pick_country("Country", "scenario_country")
    daily = daily_for(country)
    if daily.empty:
        st.warning("No data.")
        st.stop()
    base = summarize_climate(daily)["risk"]
    preset = PRESETS[st.selectbox("Scenario preset", list(PRESETS))]
    left, right = st.columns(2)
    rain_cut = left.slider("Precipitation reduction (%)", 0, 60, preset[0])
    temp_rise = left.slider("Temperature increase (°C)", 0.0, 5.0, preset[1], 0.1)
    demand_rise = right.slider("Water-demand increase (%)", 0, 60, preset[2])
    storage_cut = right.slider("Available storage reduction (%)", 0, 60, preset[3])
    sim = simulate_scenario(daily, rain_cut, temp_rise, demand_rise, storage_cut)
    both = base["score"] is not None and sim["score"] is not None
    kpi_row([
        ("Baseline screening index", fmt(base["score"], 0, "/100"), base["category"]),
        ("Scenario screening index", fmt(sim["score"], 0, "/100"), sim["category"]),
        ("Change", fmt(sim["score"] - base["score"], 0, " points") if both else "N/A", "Scenario minus baseline"),
    ])
    fig = px.bar(pd.DataFrame({"Case": ["Baseline", "Scenario"], "Index": [base["score"], sim["score"]]}),
                 x="Case", y="Index", range_y=[0, 100], color="Index", color_continuous_scale="YlOrRd", text="Index")
    fig.update_traces(texttemplate="%{text:.0f}", textposition="outside")
    fig.update_layout(height=300, margin=dict(l=5, r=5, t=15, b=5), coloraxis_showscale=False,
                      yaxis_title="Illustrative index (0–100)")
    st.plotly_chart(fig, width="stretch")
    st.markdown("#### Calculation notes")
    st.markdown(
        f"- Precipitation is scaled down by **{rain_cut}%**.\n"
        f"- Daily maximum temperature is raised by **{temp_rise:.1f} °C**.\n"
        "- Reference ET₀ rises by an assumed **4% per °C**.\n"
        f"- Demand and storage add flat penalties of **{sim['demand_modifier']:.1f}** and "
        f"**{sim['storage_modifier']:.1f}** index points.\n"
        "- Dry spells and hot-day counts are recalculated from the adjusted daily series."
    )
#Historical trends
elif page == "Historical Trends":
    st.markdown("### Historical climate trends")
    country = pick_country("Country", "history_country")
    start, end = st.slider("Historical period", 2010, 2025, (2020, 2025))
    with st.spinner(f"Loading daily series for {country['name']}..."):
        history, err = load(cached_history, country["lat"], country["lon"], start, end)
    if err:
        st.error(f"Historical time series unavailable: {err}")
        st.stop()
    history["month"] = history["date"].dt.to_period("M").dt.to_timestamp()
    monthly = history.groupby("month", as_index=False).agg(
        precipitation_mm=("precipitation_mm", "sum"),
        temperature_mean_c=("temperature_mean_c", "mean"),
        et0_mm=("et0_mm", "sum"),
    )
    def trend(container, column, title, ylabel):
        fig = px.line(monthly, x="month", y=column, title=title, labels={"month": "Month", column: ylabel})
        fig.update_layout(height=320, margin=dict(l=5, r=5, t=45, b=5))
        container.plotly_chart(fig, width="stretch")
    a, b = st.columns(2)
    trend(a, "precipitation_mm", "Monthly precipitation", "Precipitation (mm)")
    trend(b, "temperature_mean_c", "Monthly mean temperature", "Temperature (°C)")
    trend(st, "et0_mm", "Monthly reference evapotranspiration (ET₀)", "ET₀ (mm)")
    st.caption("ERA5-Seamless reanalysis for one representative point, not a national spatial average. "
               "Reanalysis blends observations with a weather model, so it is not a station measurement.")

#AI assistant page
elif page == "AI Assistant":
    st.markdown("### Climate and Water Assistant")
    country = pick_country("Country context", "assistant_country")
    summary = summarize_climate(daily_for(country))
    row = summary_df[summary_df["iso3"] == country["iso3"]].iloc[0]
    has_stress = pd.notna(row["water_stress_pct"])
    context = {
        "country": country["name"],
        "subregion": country["subregion"],
        "observation_year": year,
        "climate_metrics": summary,
        "official_water_stress_percent": float(row["water_stress_pct"]) if has_stress else None,
        "official_water_stress_year": int(row["water_stress_year"]) if has_stress else None,
        "sources": [f"{name}: {url}" for name, url in SOURCES.items()],
    }
    st.caption("Answers are based on the selected country's available data and the sources listed in the context.")
    chat = st.session_state.setdefault("chat", [])
    for msg in chat:
        st.chat_message(msg["role"]).markdown(msg["content"])
    if prompt := st.chat_input("Ask about water stress, evidence, scenarios or practical actions."):
        chat.append({"role": "user", "content": prompt})
        st.chat_message("user").markdown(prompt)
        api_key = config("OPENROUTER_API_KEY")
        if api_key:
            system = (
                "You are a climate and water analyst. Answer clearly in accessible language. "
                "Use only the supplied country context for factual claims about measured conditions, and do not "
                "invent events, reservoir levels, local impacts, statistics or citations. Keep observed/reanalysis "
                "data, official national water-stress reporting, scenario assumptions and general advice clearly "
                "separate. Country climate values are representative points, not national averages. The screening "
                "index is an exploratory pressure index, not a probability or an official warning. Give practical, "
                "proportionate advice for personal actions, cite only the supplied URLs, and say so when data is "
                f"missing.\n\nCOUNTRY CONTEXT:\n{json.dumps(context, default=str)}"
            )
            try:
                answer = ask_llm(api_key, config("OPENROUTER_MODEL", "nvidia/nemotron-3-ultra-550b-a55b:free"),
                                 [{"role": "system", "content": system}, *chat[-10:]])
            except Exception as exc:
                answer = (f"**OpenRouter request failed**")
        else:
            score = summary.get("risk", {}).get("score") if summary else None
            score_txt = f"{score:.0f}/100 ({summary['risk']['category']})" if score is not None else "not available"
            stress_txt = f"{row['water_stress_pct']:.1f}% ({int(row['water_stress_year'])})" if has_stress else "not available"
            answer = (
                f"**{country['name']}: data snapshot**\n\n"
                f"Climate screening index for {year}: **{score_txt}**. Official national water stress: **{stress_txt}**. "
                "These measure different things: the index uses one representative point, while SDG 6.4.2 is a "
                "national withdrawal indicator.\n\n"
                "**What an individual can do**\n"
                "- Fix leaks and use efficient fixtures.\n"
                "- Where allowed, collect rainwater for the garden.\n"
                "- Water plants outside the hottest hours.\n"
                "- Ask utilities and local representatives about leakage reduction and water reuse. Personal "
                "conservation can't replace infrastructure and policy.\n\n"
                "**Sources:** " + " · ".join(f"[{n}]({u})" for n, u in SOURCES.items()) + "\n\n"
            )
        chat.append({"role": "assistant", "content": answer})
        st.chat_message("assistant").markdown(answer)
