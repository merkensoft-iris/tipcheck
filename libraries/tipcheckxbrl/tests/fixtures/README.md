# Fixture XBRL files

Seven results filings, as NSE serves them, laid out as a TipCheck data folder
(`raw/nse/results-xbrl/<SYMBOL>/<file>.xml`), so the tests can hand this directory to the run as
its data folder. They are public filings from NSE's archive
(`https://nsearchives.nseindia.in/corporate/xbrl/<file>`), fetched on 29 Dec 2026 at 21:59 IST by
`bin/tipcheck-xbrl fetch` through `nsefilings` at its own pacing (seven requests, no refusal), and
byte-identical to the copies in the 550's harvest
(`/mnt/ubtwo-data/research-shared/nse-filings/breakout-550/xbrl/`).

| File | Company, period, basis | Why it is here |
|---|---|---|
| `NAZARA/INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml` | NAZARA, Jul-Sep 2025, consolidated | the reference release: v4's `q4` row and `events.csv` give every figure, and its valuation is the share-count defect (P/E 29.0 on v4's EPS-implied count, 134.4 on the filed one) |
| `NAZARA/INTEGRATED_FILING_INDAS_1510585_12082025093306_WEB.xml` | NAZARA, Apr-Jun 2025 | a quarter of the trailing twelve months |
| `NAZARA/INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml` | NAZARA, Jan-Mar 2025 | the balance sheet six months earlier; a trailing quarter |
| `NAZARA/INDAS_120560_1384089_14022025035830.xml` | NAZARA, Oct-Dec 2024 | a trailing quarter; a filing with no balance sheet |
| `NAZARA/INDAS_116761_1315191_15112024045205.xml` | NAZARA, Jul-Sep 2024 | the year-earlier quarter and balance sheet, in NSE's older template, whose "year to date" column is dated as the quarter (so: no cash flow, as v4 found) |
| `AUBANK/INTEGRATED_FILING_BANKING_1552947_17102025092000_WEB.xml` | AUBANK, Jul-Sep 2025, standalone | the banking template |
| `AUBANK/BANKING_113156_1286654_24102024102816.xml` | AUBANK, Jul-Sep 2024 | its year-earlier quarter, listed as "Non-Consolidated" |

sha256:

```
19c68e9ae6b5103f51dd2f412f968e2127f60f982b5c5046426777d649ead6f0  NAZARA/INDAS_116761_1315191_15112024045205.xml
254e84708243020a824ecc1e88366db53803b997fd74ca0598732311517d1396  NAZARA/INDAS_120560_1384089_14022025035830.xml
292e32315d5e794c87f908c372494ee65ddf3dd9dce8d02ea2e09c8069567ff6  NAZARA/INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml
2204d8f72d79b15a241e780b01f12f7b8d95c3526ee27d259989a37045554837  NAZARA/INTEGRATED_FILING_INDAS_1510585_12082025093306_WEB.xml
22a1fb19f599d2dcbf3e021f06f212667ddc8e702d4a8b6647371ab27b96c18c  NAZARA/INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml
9b6348dd334cdf6155996d73f353dceaef13e6f99c6741fa19f79f9d27162244  AUBANK/INTEGRATED_FILING_BANKING_1552947_17102025092000_WEB.xml
f1b1b937d657d9b1548ec3f76c655dad25059bb507c6211c9725efdc14800615  AUBANK/BANKING_113156_1286654_24102024102816.xml
```
