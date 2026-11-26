/* Kondisi pasar: distribution days, follow-through, breadth and the room for stocks, for IHSG and the S&P 500,
   plus the crypto regime. Methods adapted from tradermonty/claude-trading-skills (MIT). */
import {api, type CryptoCond, type MarketCond} from './api';
import {useLoad} from './hooks';
import {ChangeText, Skeleton, Sparkline} from './ui';

const TONE: Record<string, 'green' | 'grey' | 'orange'> = {normal: 'green', waspada: 'grey', tinggi: 'orange', parah: 'orange'};
const PART_NAME: Record<string, string> = {
  trend: 'Tren Bitcoin', alt: 'Ethereum dibanding Bitcoin', dominance: 'Dominasi Bitcoin', funding: 'Biaya leverage (funding)',
  drawdown: 'Jarak dari puncak setahun', momentum: 'Momentum 30 hari', oi: 'Open interest dibanding harga',
};
const usdBig = (x?: number | null) => (x == null ? '—' : x >= 1e12 ? `$${(x / 1e12).toLocaleString('id-ID', {maximumFractionDigits: 2})} T`
  : `$${(x / 1e9).toLocaleString('id-ID', {maximumFractionDigits: x < 10e9 ? 2 : 0})} M`);
const MACRO: [string, string][] = [['TOTAL', 'Semua kripto'], ['TOTAL2', 'Tanpa BTC'], ['TOTAL3', 'Tanpa BTC dan ETH'], ['OTHERS', 'Di luar 10 terbesar']];

/** Crypto priced in rupiah on Indodax, the Indonesian exchange. */
function IdrPrices({c}: {c: CryptoCond}) {
  const items = c.idr?.items;
  if (!items) return null;
  return (
    <>
      <h3 className="hero-sub">Harga dalam Rupiah · Indodax</h3>
      <ul className="idr-list">
        {(['BTC', 'ETH', 'USDT'] as const).filter(k => items[k]).map(k => {
          const it = items[k]!;
          return (
            <li key={k}>
              <span className="idr-name"><b>1 {k}</b></span>
              <span className="idr-spark"><Sparkline values={it.spark} label={`${k}/IDR 60 hari`} height={28} /></span>
              <span className="idr-px"><b>Rp {Math.round(it.last).toLocaleString('id-ID')}</b>
                <ChangeText value={it.chg1d} label="24 jam" /></span>
            </li>
          );
        })}
      </ul>
    </>
  );
}

/** The last 25 sessions as dots, distribution days marked; the newest on the right. */
function DdStrip({ages}: {ages: number[]}) {
  const set = new Set(ages);
  return (
    <div className="dd-strip" role="img" aria-label={`${ages.length} hari distribusi dalam 25 hari bursa terakhir`}>
      {Array.from({length: 26}, (_, i) => 25 - i).map(age => <span key={age} className={set.has(age) ? 'on' : ''} />)}
    </div>
  );
}

function Bar({label, value}: {label: string; value: number | null}) {
  return (
    <div className="kb-row">
      <span>{label}</span>
      <span className="kb-bar"><span style={{width: `${value ?? 0}%`, background: value == null ? 'var(--track)' : value >= 50 ? 'var(--up)' : 'var(--down-mark)'}} /></span>
      <b>{value == null ? '—' : `${Math.round(value)}%`}</b>
    </div>
  );
}

export function RoomBar({cap}: {cap: number}) {
  return (
    <div className="room" role="img" aria-label={`Porsi saham maksimal ${cap}% dari modal, sisanya kas`}>
      <span className="room-stock" style={{width: `${cap}%`}}>{cap >= 20 ? `Saham ${cap}%` : ''}</span>
      <span className="room-cash">{cap <= 80 ? `Kas ${100 - cap}%` : ''}</span>
    </div>
  );
}

function MarketCard({c}: {c: MarketCond}) {
  return (
    <section className="card kond" aria-label={`Kondisi ${c.index}`}>
      <div className="card-head">
        <h2 className="h3" style={{margin: 0}}>{c.index}</h2>
        <span className={`tag tag-lg tag-${TONE[c.risk.key]}`}>{c.risk.label}</span>
      </div>
      <p className="kond-posture"><b>{c.exposure.posture}.</b> Porsi saham maksimal {c.exposure.cap}% dari modal.</p>
      <RoomBar cap={c.exposure.cap} />
      <p className="caption" style={{margin: 0}}>Karena: {c.exposure.why.join('; ')}.</p>

      <h3 className="hero-sub">Hari distribusi · 25 hari bursa</h3>
      <DdStrip ages={c.dd.ages} />
      <p className="caption" style={{margin: 0}}>
        {c.dd.d25} hari {c.index} turun ≥0,2% dengan volume lebih besar dari sehari sebelumnya ({c.dd.d5} dalam 5 hari terakhir).
        Banyak hari seperti ini menandakan investor besar sedang menjual.
      </p>

      <h3 className="hero-sub">Pemulihan setelah koreksi</h3>
      <p className="body" style={{margin: 0}}>{c.ftd.text ?? '—'}</p>

      <h3 className="hero-sub">Partisipasi · {c.breadth.n} saham yang dipantau</h3>
      <Bar label="Di atas rata-rata 50 hari" value={c.breadth.above50} />
      <Bar label="Di atas rata-rata 200 hari" value={c.breadth.above200} />
      <Bar label="Naik hari ini" value={c.breadth.up_today} />
    </section>
  );
}

function CryptoCard({c}: {c: CryptoCond}) {
  if (c.score == null) return <section className="card"><h2 className="h3">Kripto</h2><p className="body">Belum ada cukup data kripto.</p></section>;
  return (
    <section className="card kond" aria-label="Kondisi kripto">
      <div className="card-head">
        <h2 className="h3" style={{margin: 0}}>Kripto</h2>
        <span className={`tag tag-lg tag-${c.score >= 60 ? 'green' : c.score >= 40 ? 'grey' : 'orange'}`}>{c.zone}</span>
      </div>
      <div className="cscore" role="img" aria-label={`Skor ${c.score} dari 100`}>
        <span className="cscore-track"><span style={{left: `${c.score}%`}} /></span>
        <span className="cscore-ends caption"><span>0 risk-off</span><b>{c.score}</b><span>100 risk-on</span></span>
      </div>
      {Object.entries(c.parts).map(([k, v]) => (
        <Bar key={k} label={`${PART_NAME[k] ?? k}${c.weights[k] ? ` · bobot ${c.weights[k]}%` : ' · belum ada data'}`} value={v} />
      ))}
      <p className="caption" style={{margin: 0}}>
        Partisipasi altcoin dibaca dari {c.alt_basis === 'TOTAL3' ? 'porsi TOTAL3 terhadap TOTAL' : 'Ethereum dibanding Bitcoin (TOTAL3 aktif setelah 20 hari riwayat)'}.
        {c.oi_info ? ` Open interest BTC ${c.oi_info.oi_chg >= 0 ? 'naik' : 'turun'} ${Math.abs(c.oi_info.oi_chg).toLocaleString('id-ID', {maximumFractionDigits: 1})}% sepekan, harga ${c.oi_info.px_chg >= 0 ? 'naik' : 'turun'} ${Math.abs(c.oi_info.px_chg).toLocaleString('id-ID', {maximumFractionDigits: 1})}%.`
          : ` Open interest aktif setelah 8 hari riwayat (sekarang ${c.oi_days ?? 0}).`}
      </p>
      {c.macro && (
        <>
          <h3 className="hero-sub">Kapitalisasi pasar kripto</h3>
          <dl className="vrows">
            {MACRO.map(([k, lbl]) => (
              <div key={k} className="vrow"><dt>{k} <span className="caption">{lbl}</span></dt><dd className="num">{usdBig(c.macro?.[k])}</dd><dd /></div>
            ))}
            <div className="vrow"><dt>BTC.D <span className="caption">porsi Bitcoin</span></dt>
              <dd className="num">{c.macro['BTC.D'] != null ? `${c.macro['BTC.D'].toLocaleString('id-ID', {maximumFractionDigits: 1})}%` : '—'}</dd><dd /></div>
            {c.oi_now && <div className="vrow"><dt>Open interest <span className="caption">BTC · ETH (Hyperliquid)</span></dt>
              <dd className="num">{usdBig(c.oi_now.BTC)} · {usdBig(c.oi_now.ETH)}</dd><dd /></div>}
          </dl>
        </>
      )}
      <IdrPrices c={c} />
      <p className="caption" style={{margin: 0}}>
        {c.drawdown != null && `Bitcoin ${Math.abs(c.drawdown).toLocaleString('id-ID', {maximumFractionDigits: 0})}% di bawah puncak setahun. `}
        Bagian tanpa data dilewati dan bobotnya dibagi ke bagian lain.
      </p>
      <p className="caption" style={{margin: 0}}>
        Sumber funding: {c.sources?.funding ?? '—'} · dominasi: {c.sources?.dominance ?? '—'}
        {c.dominance_days != null && c.dominance_days < 20 ? ` (riwayat ${c.dominance_days} hari; aktif setelah 20 hari)` : ''}
        {(c.sources?.tried.funding ?? []).filter(t => !t.ok).length > 0 &&
          ` · tidak bisa dipakai: ${[...(c.sources?.tried.funding ?? []), ...(c.sources?.tried.dominance ?? [])].filter(t => !t.ok).map(t => `${t.source} (${t.error})`).join(', ')}`}
      </p>
    </section>
  );
}

export function KondisiPage({onAuth}: {onAuth: () => void}) {
  const k = useLoad(api.kondisi, [], onAuth);
  if (!k.data) return <div className="card"><Skeleton lines={6} /></div>;
  return (
    <>
      <div className="kond-grid">
        {k.data.ID && <MarketCard c={k.data.ID} />}
        {k.data.US && <MarketCard c={k.data.US} />}
      </div>
      <CryptoCard c={k.data.crypto} />
      <p className="caption">
        Metode diadaptasi dari tradermonty/claude-trading-skills (lisensi MIT): hari distribusi dan follow-through day ala
        William O'Neil, partisipasi pasar, dan rezim kripto. Dihitung dari data harian ARAH sendiri. Harga Rupiah (Indodax),
        open interest (Hyperliquid) dan indeks TOTAL/TOTAL3/OTHERS/BTC.D: ide dari trawangan (Apache-2.0), Kaleksanan Barqi Aji Massani.
      </p>
    </>
  );
}
