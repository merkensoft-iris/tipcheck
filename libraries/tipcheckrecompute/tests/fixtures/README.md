# Fixture shareholding XBRL files

Four of NAZARA's shareholding filings, as NSE serves them, laid out as a TipCheck data folder
(`raw/nse/shp-xbrl/<SYMBOL>/<file>.xml`). They are public filings from NSE's archive
(`https://nsearchives.nseindia.in/corporate/xbrl/<file>`), fetched on 1 Jan 2027 at 16:31 IST by the
app's shareholding check through `nsefilings` at its own pacing: all 38 of NAZARA's listed files,
38 requests, no refusal. Read with `tipcheckrecompute.shp`, every one of the 38 gave back the row the
seed loaded for it.

| File | Filing | Why it is here |
|---|---|---|
| `NAZARA/SHP_193282_1281195_20102024010315_WEB.xml` | 30 Sep 2024 | the taxonomy to 2025 (`in-bse-shp-2022-09-30`): one "pledged or otherwise encumbered" number, 0 |
| `NAZARA/SHP_1489937_21072025105342_WEB.xml` | 30 Jun 2025 | the `in-bse-shp-2025-05-31` taxonomy: no number filed and the declaration says none is encumbered (`declared_none`); promoters 8.31% |
| `NAZARA/SHP_1724573_16092026032612_WEB.xml` | 30 Jun 2026, revised | the `in-bse-shp-2025-10-31` taxonomy, encumbrance split by kind: 113,699,640 pledged |
| `NAZARA/SHP_1743114_21102026050339_WEB.xml` | 30 Sep 2026 | the design's reference quarter: promoters 33.98%, 87.7% of theirs encumbered, 29.8% of all 384,696,024 shares |

sha256:

```
ac6a30af42f6d7269b7872870f275fc00dfd97d1adbfad3e2deb835c2a471a28  NAZARA/SHP_193282_1281195_20102024010315_WEB.xml
d0c95d19a5dd9a47361ef5ecb5b8a2daf733c55936fe095df2d7dc455b93a26d  NAZARA/SHP_1489937_21072025105342_WEB.xml
00aaab7982be959e0226023d2071a17bca86708a9c79a2c7776754595288e8ff  NAZARA/SHP_1724573_16092026032612_WEB.xml
2875f5863389f3c6aa6067276a01cac4a81a5f56f5335a5be8fe6c9eb93fef62  NAZARA/SHP_1743114_21102026050339_WEB.xml
```
