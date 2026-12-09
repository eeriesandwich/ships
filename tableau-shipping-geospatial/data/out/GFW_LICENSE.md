# Global Fishing Watch data in this folder

`vessel_presence.csv`, `gate_daily.csv` and `gate_monthly.csv` (and their sources in
`data/out/`) are derived from the Global Fishing Watch AIS vessel presence dataset
(`public-global-presence`, v5.0), accessed 2026-12-09 through the 4Wings API.

Powered by Global Fishing Watch. https://globalfishingwatch.org

Licence: Creative Commons Attribution-NonCommercial 4.0 (API terms), with the
dataset readme naming Creative Commons Attribution-ShareAlike 4.0. These derived
tables are shared under the same terms: attribution required, non-commercial use
only, share alike.

Built by `prep/11_download_gfw_presence.py` and `prep/12_download_gfw_gates.py`.
