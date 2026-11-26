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

## trawangan (Apache-2.0)

Based on trawangan (https://github.com/KaleksananBarqi/trawangan), Created by Kaleksanan Barqi Aji Massani.

Ide yang dipakai ARAH, ditulis ulang tanpa menyalin kode:

| Dari trawangan | Di ARAH |
|---|---|
| Penyedia Indodax (harga kripto dalam Rupiah) | `arah/data/crypto_extra.py`: BTC, ETH, USDT dalam Rupiah; USDT/IDR di halaman Kurs |
| Telemetri derivatif Hyperliquid (funding, open interest) | `arah/data/crypto_extra.py`, `arah/regime.py`: sumber funding cadangan dan komponen open interest |
| Indeks makro kripto TOTAL, TOTAL2, TOTAL3, OTHERS, BTC.D | `arah/data/crypto_extra.py`: dari `/global` CoinGecko, riwayat harian, TOTAL3 untuk partisipasi altcoin |
| Label epistemik FAKTA / INFERENSI / SPEKULASI | teks analisis AI |
| Rencana entri ganda (E1, E2, harga rata-rata) | rencana Pilihan ARAH berstatus Masuk bertahap |
| Jembatan MT5 lewat Expert Advisor dan HTTP | `web/public/mt5/ArahMT5Bridge.mq5` (ditulis baru), `arah/mt5.py`, `/api/mt5/push` |
