import React from 'react';

// Charts are plain DOM and CSS so no chart library is needed and every
// value stays readable as text in the markup.

const clamp = (value, min = 0, max = 1) => Math.max(min, Math.min(max, value));

export function MetricBars({ items, max = 1, digits = 2, format = (v) => v.toFixed(digits) }) {
  const rows = items.filter((i) => i.value !== null && i.value !== undefined);
  if (!rows.length) {
    return <div className="region-note">Tidak ada metrik yang dapat dihitung.</div>;
  }
  return (
    <div className="eval-bars">
      {rows.map((row) => {
        const ratio = max > 0 ? clamp(row.value / max) : 0;
        return (
          <div className="eval-bar-row" key={row.label}>
            <span className="eval-bar-label">{row.label}</span>
            <span className="eval-bar-track">
              <span
                className={`eval-bar-fill ${row.tone || 'blue'}`}
                style={{ width: `${Math.round(ratio * 100)}%` }}
              />
            </span>
            <span className="eval-bar-value">{format(row.value)}</span>
          </div>
        );
      })}
    </div>
  );
}

/** A 2×2 confusion matrix; ``null`` cells are shown as "—", never as 0. */
export function ConfusionMatrix({ tp, fp, fn, tn }) {
  const cell = (label, value, cls) => (
    <div className={`eval-cm-cell ${cls}`}>
      <span className="eval-cm-label">{label}</span>
      <span className="eval-cm-value">{value === null || value === undefined ? '—' : Number(value).toLocaleString('id-ID')}</span>
    </div>
  );
  return (
    <div className="eval-cm">
      <div className="eval-cm-head">
        <span />
        <span>Prediksi rusak</span>
        <span>Prediksi utuh</span>
      </div>
      <div className="eval-cm-row">
        <span className="eval-cm-rowlabel">Referensi rusak</span>
        {cell('TP', tp, 'tp')}
        {cell('FN', fn, 'fn')}
      </div>
      <div className="eval-cm-row">
        <span className="eval-cm-rowlabel">Referensi utuh</span>
        {cell('FP', fp, 'fp')}
        {cell('TN', tn, 'tn')}
      </div>
    </div>
  );
}

/** Actual-vs-predicted plot. Points are absolutely positioned divs, so the
 *  chart carries no vector markup (repo rule: no vector elements in JSX). */
export function ActualVsPredicted({ pairs, unit, xLabel = 'SADD estimasi' }) {
  const points = pairs.filter(
    (p) => typeof p.sadd_reference === 'number' && typeof p.prediction === 'number'
  );
  if (!points.length) {
    return <div className="region-note">Tidak ada pasangan aktual–prediksi untuk digrafikkan.</div>;
  }
  const max = Math.max(...points.map((p) => Math.max(p.sadd_reference, p.prediction))) || 1;
  return (
    <figure className="eval-scatter">
      <div className="eval-plot" role="img" aria-label={`Sebaran aktual vs prediksi (${unit}), maksimum ${max}`}>
        <span className="eval-plot-diagonal" />
        {points.map((p, index) => (
          <span
            className="eval-plot-point"
            key={`${p.category_code}-${index}`}
            style={{
              left: `${(p.sadd_reference / max) * 100}%`,
              bottom: `${(p.prediction / max) * 100}%`,
            }}
            title={`${p.category_code}: SADD ${p.sadd_reference} vs prediksi ${p.prediction}`}
          />
        ))}
      </div>
      <div className="eval-plot-axis">
        <span>x: {xLabel} ({unit})</span>
        <span>y: prediksi DNN ({unit})</span>
      </div>
      <figcaption className="eval-caption">
        Garis diagonal = kesesuaian sempurna; titik adalah baris yang identik identitasnya.
      </figcaption>
    </figure>
  );
}

/** Signed residual bars: positive = model over-predicts. */
export function ResidualBars({ pairs }) {
  const points = pairs.filter(
    (p) => typeof p.sadd_reference === 'number' && typeof p.prediction === 'number'
  );
  if (!points.length) return null;
  const residuals = points.map((p) => p.prediction - p.sadd_reference);
  const max = Math.max(...residuals.map(Math.abs)) || 1;
  return (
    <div className="eval-residual" role="img" aria-label="Selisih prediksi dikurangi SADD">
      {residuals.map((r, index) => (
        <span
          className={`eval-residual-bar ${r >= 0 ? 'over' : 'under'}`}
          key={index}
          style={{ height: `${Math.max(4, (Math.abs(r) / max) * 100)}%` }}
          title={`Selisih ${r.toFixed(2)}`}
        />
      ))}
    </div>
  );
}

/** Horizontal distribution of a value list, so a zero share is visible. */
export function ZeroShare({ zeroCount, total }) {
  if (!total) return null;
  const share = (zeroCount / total) * 100;
  return (
    <div className="eval-zero">
      <span className="eval-zero-track">
        <span className="eval-zero-fill" style={{ width: `${Math.round(share)}%` }} />
      </span>
      <span className="eval-zero-text">
        {zeroCount.toLocaleString('id-ID')} dari {total.toLocaleString('id-ID')} prediksi bernilai 0 ({share.toFixed(1)}%)
      </span>
    </div>
  );
}

/**
 * Horizontal bar chart for per-commodity predictions. Bars are divs with CSS
 * widths, so every value stays selectable text (repo rule: no chart library).
 * ``unit`` drives the axis label; rows are pre-filtered by the caller.
 */
export function PredictionBars({ rows, unit, max = 12 }) {
  const shown = rows.slice(0, max);
  if (!shown.length) {
    return <div className="region-note">Tidak ada prediksi bernilai ≠ 0 untuk ditampilkan.</div>;
  }
  const peak = Math.max(...shown.map((row) => Math.abs(Number(row.value) || 0)), 1);
  return (
    <div className="eval-predict-bars">
      {shown.map((row) => (
        <div className="eval-predict-row" key={row.target || row.label}>
          <span className="eval-predict-label" title={row.label}>{row.label}</span>
          <span className="eval-predict-track">
            <span
              className="eval-predict-fill"
              style={{ width: `${Math.max(2, Math.round((Math.abs(Number(row.value) || 0) / peak) * 100))}%` }}
            />
          </span>
          <span className="eval-predict-value">
            {Number(row.value).toLocaleString('id-ID', { maximumFractionDigits: 2 })}
            {unit ? ` ${unit}` : ''}
          </span>
        </div>
      ))}
    </div>
  );
}
