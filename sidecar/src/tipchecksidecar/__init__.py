"""The TipCheck sidecar: the store served to the Electron app over loopback HTTP.

A thin entry over `libraries/tipcheckstore` and `libraries/upstoxday`: it prepares the store under
the app's user-data directory (from the seed pack on a first run), answers the report screen's
reads, and refreshes day prices from Upstox when asked. That refresh is the only thing that reaches
the network or writes to the store, and it writes prices, never an answer. The contract is in
`server.py`.
"""
