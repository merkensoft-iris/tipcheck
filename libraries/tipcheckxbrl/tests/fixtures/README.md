# Fixture XBRL files

Thirteen results filings, as NSE serves them, laid out as a TipCheck data folder
(`raw/nse/results-xbrl/<SYMBOL>/<file>.xml`), so the tests can hand this directory to the run as
its data folder. They are public filings from NSE's archive
(`https://nsearchives.nseindia.in/corporate/xbrl/<file>`). NAZARA's and AUBANK's seven were fetched
on 29 Dec 2026 at 21:59 IST by `bin/tipcheck-xbrl fetch` through `nsefilings` at its own pacing
(seven requests, no refusal), and are byte-identical to the copies in the 550's harvest; PATELENG's
six are copies from that harvest.

| File | Company, period, basis | Why it is here |
|---|---|---|
| `NAZARA/INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml` | NAZARA, Jul-Sep 2025, consolidated | the reference release: v4's `q4` row and `events.csv` give every figure, and its valuation is the share-count defect (P/E 29.0 on v4's EPS-implied count, 134.4 on the filed one) |
| `NAZARA/INTEGRATED_FILING_INDAS_1510585_12082025093306_WEB.xml` | NAZARA, Apr-Jun 2025 | a quarter of the trailing twelve months |
| `NAZARA/INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml` | NAZARA, Jan-Mar 2025 | the balance sheet six months earlier; a trailing quarter |
| `NAZARA/INDAS_120560_1384089_14022025035830.xml` | NAZARA, Oct-Dec 2024 | a trailing quarter; a filing with no balance sheet |
| `NAZARA/INDAS_116761_1315191_15112024045205.xml` | NAZARA, Jul-Sep 2024 | the year-earlier quarter and balance sheet, in NSE's older template, whose "year to date" column is dated as the quarter (so: no cash flow, as v4 found) |
| `AUBANK/INTEGRATED_FILING_BANKING_1552947_17102025092000_WEB.xml` | AUBANK, Jul-Sep 2025, standalone | the banking template |
| `AUBANK/BANKING_113156_1286654_24102024102816.xml` | AUBANK, Jul-Sep 2024 | its year-earlier quarter, listed as "Non-Consolidated" |
| `PATELENG/INTEGRATED_FILING_INDAS_1438106_14052025104130_WEB.xml` | PATELENG, Jan-Mar 2025, consolidated | dated Oct-Mar over figures that are the quarter's: the store settled it as a quarter |
| `PATELENG/INDAS_120005_1380421_12022025063539.xml` | PATELENG, Oct-Dec 2024 | a quarter of its trailing twelve months |
| `PATELENG/INDAS_115747_1309492_13112024065615.xml` | PATELENG, Jul-Sep 2024 | a quarter of its trailing twelve months |
| `PATELENG/INDAS_111723_1223201_13082024043232.xml` | PATELENG, Apr-Jun 2024 | a quarter of its trailing twelve months |
| `PATELENG/INDAS_43716_100155_30042019085902_WEB.xml` | PATELENG, Jan-Mar 2019 | contradicts itself on what period it covers: the store holds it back |
| `PATELENG/INDAS_47903_132149_14082019042524_WEB.xml` | PATELENG, Apr-Jun 2019 | its trailing year and its balance sheet both need the held-back filing |

sha256:

```
19c68e9ae6b5103f51dd2f412f968e2127f60f982b5c5046426777d649ead6f0  NAZARA/INDAS_116761_1315191_15112024045205.xml
254e84708243020a824ecc1e88366db53803b997fd74ca0598732311517d1396  NAZARA/INDAS_120560_1384089_14022025035830.xml
292e32315d5e794c87f908c372494ee65ddf3dd9dce8d02ea2e09c8069567ff6  NAZARA/INTEGRATED_FILING_INDAS_1451577_26052025075229_WEB.xml
2204d8f72d79b15a241e780b01f12f7b8d95c3526ee27d259989a37045554837  NAZARA/INTEGRATED_FILING_INDAS_1510585_12082025093306_WEB.xml
22a1fb19f599d2dcbf3e021f06f212667ddc8e702d4a8b6647371ab27b96c18c  NAZARA/INTEGRATED_FILING_INDAS_1573094_12112025104605_WEB.xml
9b6348dd334cdf6155996d73f353dceaef13e6f99c6741fa19f79f9d27162244  AUBANK/INTEGRATED_FILING_BANKING_1552947_17102025092000_WEB.xml
f1b1b937d657d9b1548ec3f76c655dad25059bb507c6211c9725efdc14800615  AUBANK/BANKING_113156_1286654_24102024102816.xml
8a19849045f26283d7f4122638703346796e924d035c61b457988c039b572798  PATELENG/INDAS_111723_1223201_13082024043232.xml
cf30389c74e31e4af817f120911993e05a18bdfaff4b2b47159b82c9c1f2e838  PATELENG/INDAS_115747_1309492_13112024065615.xml
e272893266139992e2b9f8957eeee29c784bf470605fd4550a257ddaf7d85867  PATELENG/INDAS_120005_1380421_12022025063539.xml
50779423d7f509d3663a554ff6e445b7caf3a94b47ed5c69175288eadbb05a6f  PATELENG/INDAS_43716_100155_30042019085902_WEB.xml
f430cf5b9ef34c91146d603e5049f5064dbe0e91446540fe48648f2f38e06565  PATELENG/INDAS_47903_132149_14082019042524_WEB.xml
21e173b804faa1c57de1a3d4158628f6ac017ac2a7b6b662a290c1b4da381956  PATELENG/INTEGRATED_FILING_INDAS_1438106_14052025104130_WEB.xml
```
