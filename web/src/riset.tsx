/* Riset edge (Pasar, Riset): simple setups tested on the covered stocks' history against an ordinary day.
   Adapted from the edge pipeline in tradermonty/claude-trading-skills (MIT). Not on the front page on purpose. */
import {useState} from 'react';
import {api, type EdgeSetup} from './api';
import {useLoad} from './hooks';
import {useT} from './i18n';
import {Seg, Skeleton} from './ui';

const REGIME = [['all', 'Semua'], ['up', 'Indeks di atas MA200'], ['down', 'Indeks di bawah MA200']] as const;

/** Setup against baseline as two bars from zero, so "beats an ordinary day" is visible without reading numbers. */
function VsBar({setup, base, max}: {setup: number; base: number; max: number}) {
  const {pct} = useT();
  const w = (x: number) => `${(Math.abs(x) / max) * 50}%`;
  const row = (x: number, cls: string, label: string) => (
    <div className="vs-row">
      <span className="caption">{label}</span>
      <span className="vs-bar"><span className={cls} style={{[x >= 0 ? 'left' : 'right']: '50%', width: w(x)}} /></span>
      <b className={x > 0 ? 'chg-up' : x < 0 ? 'chg-down' : ''}>{pct(x, 1)}</b>
    </div>
  );
  return <div className="vs">{row(setup, 'vs-s', 'Setup')}{row(base, 'vs-b', 'Hari biasa')}</div>;
}

function SetupCard({s, h, max}: {s: EdgeSetup; h: string; max: number}) {
  const {pct, num} = useT();
  const r = s.h[h];
  const st = r.setup.all, bs = r.base.all, conf = r.conf.all;
  return (
    <article className="card edge-card">
      <div className="card-head">
        <h3 className="h3" style={{margin: 0}}>{s.name}</h3>
        {conf && <span className={`tag tag-${conf.label === 'meyakinkan' ? (r.edge.all! > 0 ? 'green' : 'orange') : 'grey'}`}>{conf.label}</span>}
      </div>
      <p className="caption" style={{margin: 0}}>{s.rule}</p>
      {st && bs ? (
        <>
          <VsBar setup={st.avg} base={bs.avg} max={max} />
          <p className="body" style={{margin: 0}}>
            Rata-rata {pct(st.avg, 1)} dalam {h} hari bursa, {r.edge.all! >= 0 ? 'unggul' : 'kalah'} <b>{pct(Math.abs(r.edge.all!), 1).replace('+', '')}</b> dari
            hari biasa. Naik di {num(st.hit, 0)}% kejadian · {num(st.n, 0)} kejadian (setara ±{num(conf?.n_eff ?? 0, 0)} sampel bebas).
          </p>
          <div className="edge-reg">
            {REGIME.slice(1).map(([k, lbl]) => {
              const e = r.edge[k as 'up' | 'down'];
              return <span key={k} className="caption">{lbl}: <b className={e == null ? '' : e > 0 ? 'chg-up' : 'chg-down'}>{e == null ? '—' : `${pct(e, 1)} vs biasa`}</b></span>;
            })}
          </div>
        </>
      ) : <p className="body" style={{margin: 0}}>Belum ada kejadian.</p>}
      <p className="caption" style={{margin: 0}}>
        Hari ini: {s.today.length ? s.today.map(k => <a key={k} className="tick" href={`#/a/${k}`}>{k}</a>) : 'tidak ada saham yang memenuhi.'}
      </p>
    </article>
  );
}

export function RisetPage({onAuth}: {onAuth: () => void}) {
  const r = useLoad(api.riset, [], onAuth);
  const [market, setMarket] = useState<'ID' | 'US'>('ID');
  const [h, setH] = useState('21');
  if (!r.data) return <div className="card"><Skeleton lines={6} /></div>;
  const d = r.data[market];
  const max = Math.max(1, ...d.setups.flatMap(s => [s.h[h].setup.all?.avg ?? 0, s.h[h].base.all?.avg ?? 0].map(Math.abs)));
  return (
    <>
      <div className="riset-bar">
        <Seg label="Bursa" value={market} onChange={v => setMarket(v as 'ID' | 'US')} options={[{key: 'ID', text: 'Indonesia'}, {key: 'US', text: 'Amerika'}]} />
        <Seg label="Jangka" value={h} onChange={setH} options={[{key: '5', text: '5 hari'}, {key: '21', text: '21 hari'}]} />
      </div>
      <p className="caption" style={{margin: 0}}>
        Setiap setup diuji pada riwayat harian saham yang dipantau ARAH. Hasilnya dibandingkan dengan rata-rata semua hari
        (hari biasa), juga dipisah saat {d.index} di atas atau di bawah rata-rata 200 hari.
      </p>
      <div className="edge-grid">{d.setups.map(s => <SetupCard key={s.key} s={s} h={h} max={max} />)}</div>
      <p className="caption">
        Hanya riset, bukan sinyal beli. Data masa lalu, tanpa biaya transaksi. Jendela yang tumpang tindih dihitung sebagai
        sampel lebih sedikit; "meyakinkan" berarti selisihnya sekitar dua kali ketidakpastiannya. Saham yang dipantau adalah
        daftar hari ini, jadi saham yang dulu jatuh dan keluar tidak ikut (bias penyintas). Diadaptasi dari pipeline edge
        tradermonty/claude-trading-skills (MIT).
      </p>
    </>
  );
}
