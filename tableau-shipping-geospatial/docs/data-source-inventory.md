# Tableau project: data source inventory (Day 1 scouting)

Scouted 2026-11-09. Everything below was checked by reading the source or documentation pages. No dataset has been downloaded yet, because the Claude workspace cannot reach the main data host (see "What blocked the download").

## Update, 2026-11-11: rates, fleet age, Tableau export (data complete)

- Route rates: `data/manual/route_rates.csv`, 332 values read from the Baltic Exchange public weekly tanker reports (balticexchange.com, WeeklyRoundup/tanker). Hormuz window: 2026 weeks 2 to 45 for TD3C, TD34 (from 27 Mar 2026) and TC2, Worldscale and TCE. Red Sea window: 3 Nov 2023 to 3 May 2024 for TD3C, TC2, TC20 (MEG to UK-Continent lump sum) and TD23 (MEG to Mediterranean via Suez; one Cape of Good Hope value). Missing pages: 2026 weeks 1 and 14, 2023 weeks 51 and 52, 2024 week 13; 2026 week 33 does not name TD3C. Values the reports give as "over", "close to" or "just below" carry a qualifier column. Cross-check: ShipUniverse quotes the Baltic TD3C TCE at $982,072/day on 11 Sep 2026; our Thursday 10 Sep assessment is $862,150 in a rising week. Baltic Exchange terms of use could not be read (page failed to load); check them before publishing the figures.
- Fleet age: `data/manual/fleet_age_segments.csv`. Tankers by size from VesselsValue (26 Sep 2025: VLCC 13, Suezmax 13, Aframax/LR2 13, Panamax/LR1 16, MR 14 years). Dry bulk by size from Clarksons via Bulk Shipping Analysis (2022: Capesize 9.6, Panamax/Kamsarmax 11.3, Handymax 11.2, Handysize 12.8). UNCTAD: world 12.6 years by gross tonnage and 22.2 by count (2024), bulk carriers 11.1 (2024). UNCTADstat itself is blocked from the workspace and its viewer needs a browser. Correction to the 2026-11-09 note: Table II.8 of RMT 2025 gives average ship size in dwt by age band, not counts. CMB.TECH overlay from the parent fleet export: VLCC 2.5, Suezmax 7.6, Capesize (incl. Newcastlemax) 7.0, Panamax/Kamsarmax 7.4 years in 2026.
- Ship size per lane is an assumption by commodity and route length (see `prep/10_export_tableau.py`).
- Tableau export: `prep/10_export_tableau.py` writes `data/tableau/` (lanes 124,165 rows; route_paths 78,564; chokepoints 6; chokepoints_daily 17,172; events 21; route_rates 332; fleet_age 13; cmb_tech_vessels 132). 99.7% of sea tonnage is mapped to a route and 94.8% (2024) has a drawn path. Red Sea diversion share from Suez 7-day transits against the Jan to Oct 2023 average: 0.35 in mid-January 2024, 0.45 in March 2024, 0.54 in December 2024, 0.38 in October 2026.

## Update, 2026-11-10: ports and routes

- Commodities extended to eight: soybeans (HS 1201) and bauxite (HS 2606) added. Seaborne dry bulk covered: about 3,620 of 5,600 Mt (AXSMarine, 2024), about 65%. BDI weights since March 2018: Capesize 40%, Panamax 30%, Supramax 30% (Baltic Exchange circular 08/18). Coverage is high for Capesize and Panamax cargoes, low for Supramax minor bulks (steel 215.8 Mt in 2024 per Banchero Costa; cement and clinker second in 2019).
- Lane builder fixes: price outliers must be off both the global median and the reporter's own median; a reporter whose own median is more than 20x off the global median is not trusted (Mozambique); a lane larger than 1.2x the importer's total imports is re-estimated from value; catch-all partners with digits in the code (E19, A79, A59) are dropped.
- Ports: IMF PortWatch ports database (2,065 ports). Default is each country's busiest tanker or dry bulk port; `data/manual/port_overrides.csv` holds commodity-specific export and import ports and transit ports for landlocked and Caspian countries (Caspian ports are never used). 99.7% of seaborne volume gets a port.
- Routes: `searoute` 1.6.0 (Eurostat MARNET network). Base route plus Red Sea and Panama closure variants, with no_alternative where a closure leaves no route. Assumptions: iron ore and bauxite avoid Panama and Suez (Capesize); crude avoids Panama, and crude from the Americas to the East also avoids Suez (VLCC).
- 2024 seaborne volume on base routes: Hormuz crude 747 Mt (about 15.0 million b/d at 7.33 bbl/t; EIA-derived about 14.5 for crude and condensate), Turkish Straits wheat 76 Mt, Cape iron ore 487 Mt. Base routes ignore the Red Sea diversion; applying the red_sea scenario moves 2024 crude via the Cape from 252 to 466 Mt. The dashboard should blend base and diversion routes by the share of traffic PortWatch shows diverted, not apply 100%.

## Update, 2026-11-10: sea versus land

- `prep/06_lane_modes.py` writes `data/out/tradelanes_modes.csv` with sea_share, sea_mt, mode and mode_basis per lane. Rules in order: sourced corridor table (`data/manual/corridors.csv`, 13 rows), Comtrade 2023 mode split where the importer reports one, landlocked neighbours as overland, coastal neighbours without data assumed sea (flagged), landlocked with non-neighbour via a transit port, otherwise sea. Neighbours from GeoNames countryInfo.txt.
- Comtrade's mode split covers only 9 to 43% of import tonnage by commodity in 2023; China, Japan, Korea, India and the US give none.
- Sea shares 2024: iron ore 98%, coal 91%, products 89%, wheat 89%, crude 87%, maize 83%.
- Correction found: CBS pipeline statistics show 30.6 Mt (2023) and 31.3 Mt (2024) of crude by pipeline from the Netherlands to Belgium, contradicting an IEA note that the Rotterdam-Antwerp line has run the other way since 2016. CBS is used.
- Statistics Canada reports pipeline under "Other"; Canada's splits are read that way.
- Remaining neighbour pairs assumed sea are all under 10 Mt except India to China iron ore (33 Mt, genuinely seaborne).

- Seaborne check, 2024 (our sea_mt against published seaborne totals): iron ore 1,668 Mt against 1,707 (Kpler, via Reuters/mining.com) and 1,680 (AXSMarine), 98 to 99%; crude 1,936 against 2,195 (Banchero Costa, vessel tracking), 88%, with Iran missing from Comtrade as one known cause; coal 1,239 against about 1,360 (Banchero Costa January to October 1,132 Mt, annualised by us), 91%. No free seaborne figure found for wheat, maize or refined products. Against USDA PSD world exports (all modes, excluding intra-EU), wheat and maize lanes are in the right range.

## Update, 2026-11-10: events table

- `data/manual/events.csv`: 21 events in 8 presets (Hormuz 2026, Red Sea 2023-24, Suez 2021, Panama 2023-24, Black Sea grain, Hormuz 2019, Hormuz 2024, Black Sea 2026). 18 dates confirmed by two sources, 3 by one (Panama cap at 32 from 30 Jul 2023, four tankers attacked 12 May 2019, MSC Aries 13 Apr 2024).
- Hormuz 2026 dates corrected against sources: blockade lifted and memorandum in force 18 Jun (not 17 to 18 Jun); blockade reinstated 14 Jul (announced 13 Jul).
- The 2026 Turkish Straits fall is linked to drone attacks on Black Sea merchant shipping (spring to autumn 2026, escalating in August). PortWatch shows all vessel types falling, about 92 a day in April to about 50 by September. Turkish press figures (110 or 200 a day falling to 20 to 30) use a different count and should not be quoted next to PortWatch.
- The Bab el-Mandeb fall from August 2026 follows the Houthi ban on Saudi-linked shipping announced 20 Jul 2026. PortWatch: about 36 a day before, 29 after (-20%); Lloyd's List Intelligence reports -24% for the first week.
- PortWatch check of each event (average 4 weeks before against weeks 1 to 5 after): Hormuz closure -97%, memorandum +291% (from a low base), truce collapse -73%, Red Sea carrier pause -39%, Panama November cut -22%. Ever Given shows in daily data (Suez 59 on 22 Mar 2021, 2 on 25 Mar, back to 65 on 30 Mar). The 2019 and 2024 Hormuz incidents and the grain deal dates show no traffic change: annotate them as context only.

## Update, 2026-11-10: trade lanes and Russian exports

- `prep/03_build_tradelanes.py` builds `data/out/tradelanes.csv` (111,289 lanes, 2018 to 2024, six commodities). Exporters' own partner reports are used where at least 3 named partners cover half the value. Otherwise buyers' (mirror) reports are used: Saudi Arabia, Iraq, Kuwait, Oman, UAE, and Russia from 2022. "World" rows are dropped, "Other Asia, nes" is mapped to Taiwan and flagged, and weights more than 5x off the median value per tonne are re-estimated from value and flagged. Iran is absent from Comtrade entirely.
- Hormuz check, crude 2024: Gulf exporters in Comtrade 15.0 million b/d against about 14.5 million b/d crude and condensate derived from EIA (Saudi 5.5 million b/d = 38%). Share going to China, India, Japan and Korea: 68% against EIA's 69%. Comtrade includes oil leaving via Yanbu and Fujairah, so a slightly higher figure is expected. Size check only.
- Russia stopped reporting to Comtrade from 2022. `prep/04_russia_estimates.py` compares four estimates (Russia's own report, buyers' reports, USDA PSD converted to calendar years, CEPII BACI HS17 V202601). Results, million tonnes:

| | 2022 | 2023 | 2024 |
|---|---|---|---|
| Wheat, buyers | 22.5 | 38.9 | 36.5 |
| Wheat, PSD calendar | 41.5 | 52.3 | 49.3 |
| Wheat, BACI | 21.9 | 27.6 | 22.9 |
| Maize, buyers | 2.5 | 4.1 | 2.2 |
| Maize, PSD calendar | 4.5 | 6.1 | 5.7 |
| Coal, buyers | 195.1 | 180.8 | 177.0 |
| Coal, BACI | 189.6 | 180.7 | 176.8 |

- Coal and crude: buyers' reports matched Russia's own reports within about 6% in 2018 to 2021, and BACI agrees from 2022. Use buyer-reported lanes.
- Wheat and maize: buyers' reports cover roughly 55 to 75% of the PSD total from 2022. PSD's 2023/24 wheat season (55.5 Mt) matches Rusagrotrans (55.4 Mt, via Fastmarkets); 2022/23 differs (PSD 49.0, Rusagrotrans 44.7).
- BACI is not usable for Russian grain: it is lower than the buyer reports because Egypt, the largest buyer, carries almost no quantity in BACI (0.002 Mt in 2023, 0 in 2024). For coal and crude BACI matches the buyer reports and adds nothing.
- The marketing-year to calendar-year conversion is rough. Against Russia's own reports in 2018 to 2021 it was off by -12%, +10%, -1% and +34%.
- Decision pending: for wheat and maize from 2022, use lanes scaled to PSD (`data/out/russia_lanes_scaled.csv`), labelled "scaled to USDA total, destination mix from buyers' reports".

## Update, 2026-11-09 evening

- PortWatch download ran on the user's computer: 6 chokepoints, 2,862 days each (2019-01-01 to 2026-11-01), no gaps. Files: `data/raw/chokepoints_all.csv` and `data/raw/portwatch_daily.csv`.
- Chokepoint ids confirmed: chokepoint1 Suez, chokepoint2 Panama, chokepoint3 Turkish Straits, chokepoint4 Bab el-Mandeb, chokepoint6 Hormuz, chokepoint7 Cape of Good Hope.
- The monthly Hormuz means in the primary data match the figures quoted by hormuz.now (Feb 2026 78.3, Mar 3.2, Apr 7.1, May 3.9). Daily: 57 transits on 28 Feb, 20 on 1 Mar, 4 on 2 Mar, 0 on 4 Mar. November 2026 is one day only.
- Red Sea period confirmed in the primary data: Suez fell from about 76 a day in October 2023 to about 39 by March 2024, Bab el-Mandeb from about 79 to about 33, and the Cape rose from about 50 to about 86.
- During the 2026 Hormuz closure Suez, Bab el-Mandeb and Panama stayed flat, so the Cape inversion logic applies to the Red Sea period only.
- New pattern to investigate: Turkish Straits transits fall from about 90 a day (Mar 2026) to about 50 (Sep to Oct 2026), and Bab el-Mandeb dips to about 27 from August 2026. Neither is in the events list yet.
- Fleet age: Table II.8 of the UNCTAD 2025 report gives age bands by ship type, but its unit ("number per average size in dead weight tons") does not reconcile with fleet counts or capacity, so it should not be charted from the PDF. Try the UNCTADstat data viewer instead. The same report has 2024 deliveries by ship type (Table II.6) and scrapping by ship type (Table II.7).
- Equasis: the EMSA-hosted file reached was the 2008 edition (age bands by ship type and size class). The current edition and its terms were not confirmed. Not needed for this project.
- `prep/02_download_comtrade.py` reads the key from the COMTRADE_KEY environment variable. Ran on 2026-11-10 for exports (all six) and imports (all six).

## Summary

| Need | Source | Free | Access | Status |
|---|---|---|---|---|
| Choke point transits, daily, 2019 to now | IMF PortWatch | Yes, no key | ArcGIS REST service | Verified in documentation. Script written, not yet run |
| Trade flows, six commodities | UN Comtrade | Yes, with a free key | API, 500 calls per day, 100K records per call | Verified in documentation. Needs your free key |
| Seaborne volumes (backup) | UNCTADstat | Yes | Web download | Not checked in detail |
| Fleet age, world | UNCTAD Review of Maritime Transport | Yes | PDF tables | Tables exist. Machine-readable series not confirmed |
| Fleet age, CMB.TECH | Parent project `data/fleet/` | Yes | Already on your machine | Ready |
| Route rates (TD3C, TC2) | Baltic Exchange weekly reports | Yes | Public weekly text reports | Verified they exist. Extraction needed |
| BDI, BDTI, BCI daily | Parent project `data/freight/` | Yes | Already on your machine | Ready |
| Disruption events | Compiled by hand from public sources | Yes | Manual | Started below |

## IMF PortWatch (replaces the plan's SeaRates and MarineTraffic idea)

The plan proposed deriving transit counts from distance tables and AIS screenshots. PortWatch makes that unnecessary: it publishes daily vessel transit counts and estimated capacity per chokepoint, derived from AIS signals supplied by the UN Global Platform.

- Table: `Daily_Chokepoints_Data`. Fields documented by the World Bank Data Lab notebook: `date` (epoch milliseconds), `portid`, `portname`, transit counts `n_container`, `n_dry_bulk`, `n_general_cargo`, `n_roro`, `n_tanker`, `n_cargo`, `n_total`, and matching `capacity_*` fields plus `capacity`.
- History starts in 2019. The service returns 1,000 records per call, so the script pages with `resultOffset`.
- Chokepoint ids confirmed so far: `chokepoint1` Suez Canal, `chokepoint4` Bab el-Mandeb, `chokepoint7` Cape of Good Hope (World Bank notebook), and `chokepoint6` Hormuz (straits.live). Panama and the Bosporus ids were not confirmed, so the script finds them by name.
- The reference table describes 28 chokepoints and recommends the citation "Sources: UN Global Platform; IMF PortWatch (portwatch.imf.org)". Terms of use sit at imf.org/external/terms.htm. Read them once before publishing to Tableau Public.
- Update rhythm: weekly, with a lag of several days.
- Capacity is an estimate and the pages give no unit, so label it "estimated volume" and avoid quoting it as tonnes.

## UN Comtrade

- Registered free account: up to 500 calls per day and up to 100K records per call, with a free subscription key from the My API Portal.
- Without registration: preview API, 500 records per call, one period and one product per call, one call per second.
- Monthly queries are limited to one year per call in the `comtradr` documentation, so annual data is the sensible starting point for the lanes layer.
- Comtrade reports trade between countries by value and weight across all transport modes. It is not seaborne-only and it has no port pairs, so the flow lines will join country centroids or main ports and the methodology page should say flows are country-level approximations. UNCTADstat seaborne figures are the cross-check.

## Fleet age (sixth visual)

- UNCTAD's Review of Maritime Transport publishes average age by vessel type, weighted by number of ships and by carrying capacity, with Clarksons Research as the underlying source. Table 2.2 in the 2022 edition gives age by vessel type and flag. The 2025 edition PDF exists.
- I could confirm the tables exist but not that a clean downloadable series by vessel type is available in UNCTADstat. The fallback is to type the few world-level averages by vessel type from the report into a small CSV with the page cited.
- Decision for you: use the world averages as a baseline reference line per vessel class, with CMB.TECH's 229 vessels as the overlay. This keeps the owner-spotlight caveat from the plan.

## Freight rates

- Baltic Exchange publishes weekly tanker and dry bulk reports on its site and through syndicated outlets. They quote TD3C (Middle East Gulf to China) and TC2 (UK-Continent to US Atlantic coast) in Worldscale points with a round-trip TCE.
- These are narrative reports, not a data download, so a weekly series means reading about one report per week and recording two numbers. Over 2018 to 2026 that is roughly 400 reports. A smaller target is better: collect only the windows around events.
- BDI, BDTI and BCI from the parent project cover the broad series. TD3C and TC2 are needed only for the Hormuz and Red Sea windows.
- For wheat, maize, coal and iron ore there is no matching Baltic series in the parent project beyond BDI and BCI. The methodology page already commits to saying so.

## Disruption events

The 2026 Strait of Hormuz closure is not in the plan and now dominates the data. Dates below come from a timeline site (hormuz.now) and Al Jazeera, and need checking against a second source before they go into the events table.

- 28 Feb 2026: US and Israeli strikes on Iran begin, Iran declares the strait closed to hostile shipping. 2 Mar: the IRGC confirms the closure.
- 8 Apr 2026: two-week ceasefire takes effect. 13 Apr: US naval blockade of Iranian ports begins.
- 17 to 18 Jun 2026: memorandum signed, blockade lifted. 8 Jul: ceasefire collapses. 13 to 14 Jul: blockade reimposed.
- PortWatch monthly transits per day, as reported by hormuz.now: Feb 2026 78.3, Mar 3.2, Apr 7.1, May 3.9, Jun 12.9, Jul 10.2, Aug 4.7, Sep 3.6, Oct 3.8. Treat these as indicative until the script pulls the primary series.
- An MDPI study (Sustainability 2026) reports Bab el-Mandeb, Suez and Panama transits staying flat or rising slightly over March to May 2026. If PortWatch confirms this, Hormuz is an isolated closure and the Cape diversion story belongs to the Red Sea period from November 2023.
- Baltic Exchange reports describe TD3C assessed at very high levels in 2026 and an emergency alternative route, TD34 (Gulf of Oman to China), put on public trial. Pull the actual TD3C and TD34 values from the primary reports before charting.

## What blocked the download

The workspace proxy refused the connection to `services9.arcgis.com` with a 403 policy denial. I did not retry or look for another route. The script `01_download_portwatch.py` does the same job when run on your computer. It has not been run by Claude, so expect to adjust a field name if the service differs from the documentation.

## Items to verify before they reach the dashboard

- The sample annotation in the plan ("70% of container tonnage reroutes", "about 10 days per voyage", "BDTI rises 32%") was an illustration written without a source. Replace each number with one taken from PortWatch or a cited report.
- Panama and Bosporus chokepoint ids.
- Whether the PortWatch reference table includes coordinates for placing the six markers.
- Comtrade key registration and the exact HS codes available at six-digit level.

## Suggested changes to the plan (for your decision)

1. Add the 2026 Hormuz closure as the headline event. It is the largest and most recent disruption in the data and the plan currently lists Hormuz only for 2019 and 2024 incidents.
2. Change the default time window from "last 12 months, so the Red Sea is visible" to the Hormuz crisis, with Red Sea 2023 to 24 as a preset.
3. Check whether the Cape of Good Hope inverted-status logic still makes sense for 2026, since the Cape role described in the plan applies to the Red Sea diversion and the Hormuz closure appears not to have redirected traffic there.
