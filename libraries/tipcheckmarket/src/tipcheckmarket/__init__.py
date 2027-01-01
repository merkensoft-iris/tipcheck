"""The whole market's daily closes, and the average and the median stock bought on any day.

`load_folder` reads a folder of NSE's daily files into one file of its own, `market.sqlite`, and works
the averages out by the rule in `rule`. `MarketFile.average` reads one back. Nothing here asks NSE.
"""

from .actions import Ratio, ratio
from .load import LoadFailed, Loaded, load_folder
from .marketfile import FILE_NAME, MarketFile, Missing
from .rule import WINDOWS, Average, averages

__all__ = [
    "FILE_NAME",
    "WINDOWS",
    "Average",
    "LoadFailed",
    "Loaded",
    "MarketFile",
    "Missing",
    "Ratio",
    "averages",
    "load_folder",
    "ratio",
]
