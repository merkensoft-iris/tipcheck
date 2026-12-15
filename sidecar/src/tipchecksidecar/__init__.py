"""The TipCheck sidecar: the store's read queries served to the Electron app over loopback HTTP.

A thin entry over `libraries/tipcheckstore`: it prepares the store under the app's user-data
directory (from the seed pack on a first run), then answers the report screen's reads. It never
writes an answer and never reaches the network. The contract is in `server.py`.
"""
