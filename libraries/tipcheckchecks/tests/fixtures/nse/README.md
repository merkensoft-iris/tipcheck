# NSE's archive files, for the risks and news tests

| File | What it is |
|---|---|
| `REG1_IND020926.csv` | An excerpt of NSE's surveillance file of 2 Sep 2026: its header and seven rows, each byte-identical to the file NSE served (sha256 `603b11e9…`, 610,499 bytes), as trader-essence's `news/fixtures/nse_reference/reg1_ind/` keeps it |
| `REG1_IND311226.csv` | An excerpt of NSE's surveillance file of 31 Dec 2026, fetched 1 Jan 2027 at 16:31 IST (sha256 `58d0c893…`, 718,842 bytes): its header and the NAZARA, PVRINOX, RELIANCE and TBZ rows, byte for byte. One filler column of September's file is named here (`Cautionary Alert Message for International ETF`) |
| `REG1_IND291226.csv` | **Hand-made** from that excerpt: its header and its NAZARA and RELIANCE rows, plus a PVRINOX row that is TBZ's (long-term ASM stage 4) with the symbol changed. PVR INOX was not on that list; the row is there to test a stage |
| `EQUITY_L.csv` | An excerpt of NSE's list of equities, fetched 1 Jan 2027: its header and three companies' rows, byte for byte |
| `Online_announcements.20260921.xml` | NSE's announcements feed as served on 21 Sep 2026, trimmed to sixteen items, as trader-essence's `news/fixtures/nse/announcements/` keeps it |
| `Online_announcements.20261229.xml` | **Hand-made** in the feed's layout: five items of late December 2026, the announcements in them made up for the tests (a CFO's and a director's exit at NAZARA, a routine filing, a pledge disclosure at PVR INOX, a board meeting at Reliance) |
