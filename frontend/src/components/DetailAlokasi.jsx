import React, { useEffect, useState } from 'react';
import axios from 'axios';
import '../styles/DetailAlokasi.css';

const API_URL = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

const STATUS_TEXT = {
  available: '',
  ambiguous: 'nilai ganda',
  unavailable: 'tidak tersedia',
  incomplete: 'tidak lengkap',
};

const PRED_STATUS_TEXT = {
  available: '',
  prediction_unavailable: 'tidak tersedia',
};

const LEVEL_LABEL = {
  desa: 'Desa',
  kecamatan: 'Kecamatan',
  kabupaten: 'Kabupaten/Kota',
  provinsi: 'Provinsi',
};

const SADD_SOURCE_LABEL = {
  inalogpal_sadd: 'SADD InaLogPal',
  sdss_calculator: 'SDSS',
};

function formatQty(value) {
  if (value === null || value === undefined || value === '') return null;
  const n = Number(value);
  if (!Number.isFinite(n)) return null;
  return n.toLocaleString('id-ID', { maximumFractionDigits: 2 });
}

function humanizeSlug(slug) {
  if (!slug) return '—';
  return String(slug)
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatHorizon(horizon, horizonDays, periodLabel) {
  if (periodLabel) return periodLabel;
  if (horizon === 'need_event') return 'Per kejadian';
  if (horizon === 'need_7d') return '7 hari';
  if (horizon === 'need_1d') return '1 hari';
  if (horizon === 'need_14d') return '14 hari';
  if (horizon === 'need_30d') return '30 hari';
  if (horizonDays) return `${horizonDays} hari`;
  return horizon || '—';
}

function Quantity({ value, unit, status, hideZero }) {
  const shown = formatQty(value);
  if (shown === null) {
    return <em className="da-missing">{STATUS_TEXT[status] || PRED_STATUS_TEXT[status] || 'tidak tersedia'}</em>;
  }
  if (hideZero && Number(value) === 0) {
    return <span className="da-zero">0<small>{unit ? ` ${unit}` : ''}</small></span>;
  }
  return (
    <span className="da-qty">
      {shown}
      {unit ? <small> {unit}</small> : null}
    </span>
  );
}

function hasValue(record) {
  return Boolean(record) && record.status === 'available';
}

function num(record) {
  return hasValue(record) ? Number(record.value) : null;
}

function PredictionCell({ prediction }) {
  if (!prediction) {
    return <em className="da-missing">tidak tersedia</em>;
  }
  if (prediction.status !== 'available') {
    const catLabel = prediction.prediction_category === 'menunggu_data_pelatihan'
      ? 'Menunggu data pelatihan'
      : prediction.prediction_category === 'menunggu_validasi_model'
        ? 'Menunggu validasi model'
        : prediction.prediction_category === 'belum_didukung_model'
          ? 'Belum didukung model'
          : (prediction.prediction_category === 'input_belum_tersedia' || prediction.prediction_category === 'input_missing')
            ? 'Input belum tersedia'
            : (prediction.prediction_category === 'inference_gagal' || prediction.prediction_category === 'inference_failed')
              ? 'Inference gagal'
              : prediction.prediction_category === 'model_not_found'
                ? 'Model tidak ditemukan'
                : prediction.prediction_category === 'target_not_registered'
                  ? 'Target belum terdaftar'
                  : (PRED_STATUS_TEXT[prediction.status] || prediction.status);
    return (
      <div className="da-pred-unavailable" title={prediction.reason || ''}>
        <em className="da-missing">{catLabel}</em>
      </div>
    );
  }
  return (
    <div className="da-pred">
      <Quantity value={prediction.predicted_quantity} unit={prediction.unit} status="available" />
    </div>
  );
}

function Remaining({ item }) {
  const estV = num(item.estimasi);
  const realV = num(item.data_real);
  if (estV === null || realV === null) {
    return <em className="da-missing">tidak dapat dihitung</em>;
  }
  const diff = estV - realV;
  const pct = estV > 0 ? (diff / estV) * 100 : null;
  return (
    <span className="da-remain">
      {formatQty(diff)}
      {pct !== null ? <small> ({pct > 0 ? '+' : ''}{pct.toFixed(0)}%)</small> : null}
    </span>
  );
}

function SourceFoot({ data, error }) {
  if (error) {
    return (
      <div className="da-source da-source-error">
        <span>Detail Alokasi gagal dimuat: {error}</span>
      </div>
    );
  }
  if (!data) return null;
  const doc = data.document || {};
  const model = data.model || {};
  const inputs = data.inputs || {};
  return (
    <div className="da-source">
      <div className="da-source-row">
        <span>
          SADD batch {doc.batch_id || '—'} · {doc.rows ?? '—'} baris · terbit {doc.published_at || '—'}
        </span>
      </div>
      <div className="da-source-row">
        <span>
          {model.model_id || 'model'}
          {model.model_version ? ` (${model.model_version})` : ''} ·{' '}
          {model.loaded ? `${model.active_targets_count || (model.output_item_codes || []).length} target aktif` : 'artefak tidak dimuat'}
          {inputs.affected_kk ? ` · input KK terdampak ${formatQty(inputs.affected_kk)}` : ''}
          {inputs.total_population ? ` · populasi ${formatQty(inputs.total_population)}` : ''}
        </span>
      </div>
      {data.inputs_reason && (
        <div className="da-source-row da-source-warn">
          <span>Prediksi tidak dapat dihitung: {data.inputs_reason}</span>
        </div>
      )}
    </div>
  );
}

function BasisBlock({ basis, dukcapil }) {
  if (!basis) return null;
  const recon = dukcapil?.reconciled;
  const rows = [
    {
      key: 'total_households',
      label: 'Total KK Dukcapil',
      unit: 'kk',
      hint: basis.total_households?.provenance?.period
        ? `Resmi Dukcapil (${basis.total_households.provenance.period})`
        : 'Administratif resmi, bukan terdampak',
    },
    ...(recon
      ? [
          {
            key: '_reconciled',
            label: 'KK Estimasi Terkoreksi',
            unit: 'kk',
            customRecord: {
              value: recon.value,
              provenance: {
                status: recon.status,
                reason: recon.reason || recon.method || '',
              },
            },
            hint: recon.status === 'available'
              ? `KK Dukcapil × (WorldPop / Penduduk Dukcapil · ${recon.worldpop_year || '2025'})`
              : (recon.reason || 'Penyesuaian WorldPop tidak tersedia'),
          },
        ]
      : []),
    {
      key: 'affected_households',
      label: 'KK Terdampak',
      unit: 'kk',
      hint: 'Hanya dari catatan dampak bencana',
    },
    {
      key: 'affected_people',
      label: 'Jiwa Terdampak (SADD)',
      unit: 'jiwa',
      hint: 'Baseline SADD, bukan jumlah KK',
    },
  ];
  return (
    <div className="da-basis">
      {rows.map((row) => {
        const record = row.customRecord || basis[row.key] || {};
        const prov = record.provenance || {};
        const rawStatus = prov.status || (record.value === null || record.value === undefined ? 'unavailable' : 'available');
        const present = rawStatus === 'available' || rawStatus === 'published';
        const status = present ? 'available' : rawStatus;
        return (
          <div key={row.key} className="da-basis-cell" title={prov.reason || row.hint}>
            <span className="da-basis-label">{row.label}</span>
            {status === 'available' ? (
              <Quantity value={record.value} unit={row.unit} status="available" hideZero />
            ) : (
              <em className="da-missing">{STATUS_TEXT[status] || 'tidak tersedia'}</em>
            )}
            <span className="da-basis-hint">{row.hint}</span>
          </div>
        );
      })}
    </div>
  );
}

function FallbackTable({ block, desaName }) {
  if (!block || !Array.isArray(block.items) || block.items.length === 0) return null;
  const levelLabel = block.level_label || LEVEL_LABEL[block.level] || block.level || '—';
  const originName = block.origin_name || block.attributed_to || '—';
  const byCombo = new Map();
  for (const r of block.items) {
    const key = `${r.category_code || ''}::${r.subgroup_code || ''}`;
    const isEst = r.measure_kind === 'calculator_estimate' || r.section === 'estimasi';
    if (!byCombo.has(key) || isEst) {
      byCombo.set(key, r);
    }
  }
  const displayRows = Array.from(byCombo.values());

  return (
    <div className="da-fallback">
      <div className="da-fallback-note">
        Data SADD tingkat desa belum tersedia. Menampilkan <strong>Data SADD {levelLabel} — {originName}</strong>{' '}
        (<code>{block.attributed_to}</code>) sebagai referensi induk, bukan data desa ini.
        {desaName && (
          <div style={{ marginTop: 4 }}>
            Referensi: SADD {levelLabel} {originName} ({block.attributed_to}) | Prediksi: Dynamic DNN untuk Desa {desaName}
          </div>
        )}
      </div>
      <table className="da-table da-table-fallback">
        <thead>
          <tr>
            <th>Komoditas</th>
            <th>Subgroup / Periode</th>
            <th className="da-col-estimasi">Nilai SADD ({levelLabel})</th>
            <th className="da-col-prediction">Prediksi SDSS (Desa)</th>
            <th>Sumber</th>
          </tr>
        </thead>
        <tbody>
          {displayRows.map((record, idx) => {
            const label = record.item_label || record.item_name || humanizeSlug(record.category_code);
            const subgroup = record.subgroup_label || humanizeSlug(record.subgroup_code);
            const unit = record.item_unit || record.calc_unit || record.unit || '';
            const horizonText = formatHorizon(record.horizon, record.horizon_days, record.period_label || record.horizon_label);
            const rowLevelLabel = record.level_label || LEVEL_LABEL[record.level || record.admin_level] || levelLabel;
            const rowOrigin = record.origin_name || record.admin_name || '';
            return (
              <tr key={`fb-${idx}-${record.category_code}-${record.subgroup_code}`} className="da-row">
                <td>
                  <span className="da-item-name">{label}</span>
                </td>
                <td className="da-identity">
                  <span className="da-group">{subgroup}</span>
                  <span className="da-horizon">{horizonText}</span>
                </td>
                <td className="da-col-estimasi">
                  <Quantity value={record.value ?? record.item_value} unit={unit} status={record.status || 'available'} />
                </td>
                <td className="da-col-prediction">
                  <PredictionCell prediction={record.prediction} />
                </td>
                <td className="da-identity">
                  <span className="da-sadd-badge da-sadd-fallback">{rowLevelLabel}</span>
                  <span className="da-horizon">
                    {rowOrigin ? `${rowOrigin} — ` : ''}{SADD_SOURCE_LABEL[record.source] || record.source || 'SADD'}
                  </span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function DetailAlokasi({ zone }) {
  const adm4 = zone?.adm4_code || '';
  const inline = zone?.allocation || null;
  const [data, setData] = useState(inline);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(!inline);

  useEffect(() => {
    if (!adm4) {
      setData(null);
      setError(null);
      setLoading(false);
      return undefined;
    }
    if (inline && inline.admin_code === adm4) {
      setData(inline);
      setError(null);
      setLoading(false);
      return undefined;
    }
    let alive = true;
    setLoading(true);
    setError(null);
    axios.get(`${API_URL}/api/allocation/${encodeURIComponent(adm4)}`)
      .then((res) => { if (alive) setData(res.data); })
      .catch((err) => { if (alive) { setData(null); setError(err?.message || 'gagal memuat'); } })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [adm4, inline]);

  if (!adm4 && !data) {
    const knownIdentity = Boolean(zone?.desa || zone?.kecamatan);
    return (
      <div className="da-panel da-panel-empty">
        <p>
          {knownIdentity
            ? 'Identitas desa ini dikenali, tetapi katalog SADD untuk desa itu belum dipublikasikan. '
            : 'Identitas desa ini belum dapat ditentukan, sehingga katalog SADD tidak dapat ditunjuk. '}
          Tidak ada angka yang ditampilkan dan tidak ada angka yang disalin dari desa lain.
        </p>
      </div>
    );
  }

  if (loading) {
    return <div className="da-panel da-panel-empty">Memuat katalog SADD untuk {adm4}...</div>;
  }

  if (error) {
    return (
      <div className="da-panel">
        <SourceFoot error={error} />
      </div>
    );
  }

  if (!data || data.status !== 'published') {
    const fallbackBlock = data?.fallback || null;
    if (fallbackBlock && Array.isArray(fallbackBlock.items) && fallbackBlock.items.length > 0) {
      const fbLevelLabel = fallbackBlock.level_label || LEVEL_LABEL[fallbackBlock.level] || fallbackBlock.level || 'Induk';
      const fbOrigin = fallbackBlock.origin_name || fallbackBlock.attributed_to || '—';
      return (
        <div className="da-panel">
          <div className="da-sticky-top">
            <div className="da-head">
              <div className="da-head-title">
                <span>Katalog SADD · {zone?.desa || adm4}</span>
              </div>
              <div className="da-head-meta">
                {adm4} · {fallbackBlock.items_total || fallbackBlock.items.length} baris induk
              </div>
            </div>
            <div className="da-source-pill da-source-pill-fallback">
              Data SADD {fbLevelLabel} — {fbOrigin} ({fallbackBlock.attributed_to})
            </div>
            <BasisBlock basis={data?.inputs_basis} dukcapil={data?.dukcapil} />
          </div>
          <div className="da-body-scroll">
            <FallbackTable block={fallbackBlock} desaName={zone?.desa || adm4} />
          </div>
          <div className="da-foot">
            <SourceFoot data={data} />
          </div>
        </div>
      );
    }
    return (
      <div className="da-panel">
        <div className="da-panel-empty">
          <p>
            Belum ada catatan SADD terbit untuk {adm4 || 'desa ini'}
            {data?.reason ? ` (${data.reason})` : ''}. Angka tidak dikarang dan tidak
            dipinjam dari desa lain.
          </p>
        </div>
        <BasisBlock basis={data?.inputs_basis} dukcapil={data?.dukcapil} />
        <SourceFoot data={data} />
      </div>
    );
  }

  const items = data.items || [];
  const categories = data.categories || {};
  const levelLabel = data.identity_level_label || data.level_label || 'Desa';
  const desaName = data.identity?.desa || zone?.desa || adm4;
  const fallbackBlock = data.fallback || null;

  const grouped = new Map();
  for (const item of items) {
    const code = item.identity.item_code;
    if (!grouped.has(code)) grouped.set(code, []);
    grouped.get(code).push(item);
  }

  return (
    <div className="da-panel">
      <div className="da-sticky-top">
        <div className="da-head">
          <div className="da-head-title">
            <span>Katalog SADD · {desaName}</span>
          </div>
          <div className="da-head-meta">
            {adm4} · {grouped.size} komoditas · {data.items_total} baris · prediksi {data.predictions_available}/{data.items_total}
          </div>
        </div>
        <div className="da-source-pill da-source-pill-desa">
          Data SADD {levelLabel} — {desaName}
          {data.identity?.kecamatan ? ` · Kec. ${data.identity.kecamatan}` : ''}
          {data.identity?.kabupaten ? ` · ${data.identity.kabupaten}` : ''}
        </div>
        <BasisBlock basis={data.inputs_basis} dukcapil={data.dukcapil} />
        <div className="da-legend">
          <span className="da-leg da-leg-estimasi">{categories.estimasi || 'Estimasi SADD'}</span>
          <span className="da-leg da-leg-real">{categories.data_real || 'Data Real SADD'}</span>
          <span className="da-leg da-leg-prediction">{categories.prediction || 'Prediksi Model SDSS'}</span>
        </div>
      </div>

      <div className="da-body-scroll">
        <table className="da-table">
          <thead>
            <tr>
              <th>Komoditas / Subgroup</th>
              <th className="da-col-estimasi">{categories.estimasi || 'Estimasi SADD'}</th>
              <th className="da-col-real">{categories.data_real || 'Data Real SADD'}</th>
              <th className="da-col-prediction">{categories.prediction || 'Prediksi Model SDSS'}</th>
              <th className="da-col-varian">Estimasi − Real</th>
            </tr>
          </thead>
          {Array.from(grouped.entries()).map(([code, rows]) => (
            <tbody key={code} className="da-item-block">
              <tr className="da-item-name-row">
                <td colSpan={5}>
                  <span className="da-item-name">{rows[0].identity.item_name || humanizeSlug(code)}</span>
                  <span className="da-item-unit">{rows[0].identity.unit || ''}</span>
                </td>
              </tr>
              {rows.map((row) => {
                const key = `${code}:${row.identity.subgroup_code}:${row.identity.horizon}`;
                const horizonText = formatHorizon(row.identity.horizon, row.identity.horizon_days, row.period?.label);
                return (
                  <tr key={key} className="da-row">
                    <td className="da-identity">
                      <span className="da-group">{row.identity.recipient_group || humanizeSlug(row.identity.subgroup_code)}</span>
                      <span className="da-horizon">{horizonText}</span>
                    </td>
                    <td className="da-col-estimasi">
                      {row.estimasi ? (
                        <Quantity value={row.estimasi.value} unit={row.estimasi.item_unit || row.estimasi.calc_unit} status={row.estimasi.status} hideZero />
                      ) : (
                        <em className="da-missing">tidak tersedia</em>
                      )}
                    </td>
                    <td className="da-col-real">
                      {row.data_real ? (
                        <Quantity value={row.data_real.value} unit={row.data_real.item_unit || row.data_real.calc_unit} status={row.data_real.status} hideZero />
                      ) : (
                        <em className="da-missing">belum dilaporkan</em>
                      )}
                    </td>
                    <td className="da-col-prediction">
                      <PredictionCell prediction={row.prediction} />
                    </td>
                    <td className="da-col-varian">
                      <Remaining item={row} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          ))}
        </table>
        {fallbackBlock && Array.isArray(fallbackBlock.items) && fallbackBlock.items.length > 0 && (
          <FallbackTable block={fallbackBlock} />
        )}
      </div>

      <div className="da-foot">
        <div className="da-foot-note">
          Tiga kolom tidak pernah dijumlahkan: Estimasi = hitungan SADD, Data Real =
          entri operator, Prediksi = keluaran model DNN. Baris nol tetap nol; baris tanpa
          angka tetap kosong.
        </div>
        <SourceFoot data={data} />
      </div>
    </div>
  );
}
