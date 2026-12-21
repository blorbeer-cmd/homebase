"""Weiterleitung auf den gemeinsamen Bestellkern (Paket 3): `homebase.quellen.seitencheck` ist dasselbe Modul wie `homebase.bestellkern.seitencheck`.

Der Kern wird nur in LunchLoop gepflegt und hier byte-gleich übernommen (scripts/kern_abgleich.py). Die Weiterleitung hält bisherige
Importe und Test-Patches gültig (auch `patch.object` wirkt auf den Kern). Entfällt in Paket 6.
"""

import sys

from ..bestellkern import seitencheck as _kern

sys.modules[__name__] = _kern
