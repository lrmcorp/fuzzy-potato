# Kode dan metode pihak ketiga

## tradermonty/claude-trading-skills (MIT)

https://github.com/tradermonty/claude-trading-skills, Copyright (c) 2026 TraderMonty, lisensi MIT.

Metode berikut diadaptasi (ditulis ulang untuk data ARAH, tanpa menyalin kode):

| Skill asal | Di ARAH |
|---|---|
| ibd-distribution-day-monitor, market-top-detector | `arah/regime.py`: hari distribusi, status Normal/Waspada/Tinggi/Parah |
| ftd-detector | `arah/regime.py`: follow-through day setelah koreksi |
| market-breadth-analyzer | `arah/regime.py`: partisipasi saham yang dipantau |
| exposure-coach | `arah/regime.py`: porsi saham maksimal |
| crypto-regime-analyzer | `arah/regime.py`: skor rezim kripto 0–100 |
| position-sizer | `arah/simulate.py`: rugi maksimal per saham dari jarak ke batas rugi |
| edge-candidate-agent, edge-signal-aggregator | `arah/edge.py`: uji setup pada data historis (halaman Pasar, Riset) |
