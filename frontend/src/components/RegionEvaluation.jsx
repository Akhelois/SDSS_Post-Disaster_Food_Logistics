import React, { useEffect, useState } from 'react';
import axios from 'axios';
import { ActualVsPredicted, ConfusionMatrix, MetricBars, PredictionBars, ResidualBars, ZeroShare } from './EvaluationCharts.jsx';

const API_URL = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000';

const STATUS_TEXT = {
  VALID_REFERENCE: 'Referensi valid',
  NO_REFERENCE_SCENE: 'Tidak ada scene referensi',
  NO_GROUND_TRUTH: 'Tidak ada ground truth',
  INPUT_PAIR_INVALID: 'Pasangan citra tidak valid',
  SPATIAL_MAPPING_UNVERIFIED: 'Pemetaan spasial belum terverifikasi',
  INSUFFICIENT_REFERENCE_DATA: 'Data referensi tidak memadai',
  NO_REFERENCE_DAMAGE: 'Tidak ada kerusakan pada referensi',
  PREDICTION_AVAILABLE: 'Prediksi tersedia (training split)',
  // Building task has its own verdict; it must not inherit the damage wording.
  BUILDING_AVAILABLE: 'Ada hasil segmentasi',
  BUILDING_EMPTY: 'Inferensi selesai, 0 piksel',
  BUILDING_UNAVAILABLE: 'Tidak ada citra untuk inferensi',
  PREDICTION_WITH_REFERENCE: 'Prediksi dengan referensi',
  PREDICTION_ONLY: 'Prediksi tanpa pembanding',
  PREDICTION_UNVALIDATED: 'Prediksi belum tervalidasi',
  IN_SAMPLE_PREDICTION: 'Prediksi in-sample',
  NO_VALID_IMAGERY: 'Tidak ada citra layak pakai',
  MODEL_INPUT_INVARIANT: 'Model tidak valid (input-invariant)',
  MODEL_VALIDATION_REQUIRED: 'Validasi model diperlukan',
  INPUT_INCOMPATIBLE: 'Input tidak kompatibel',
  INFERENCE_FAILED: 'Inferensi gagal',
  ACCURACY_EVALUATED: 'Akurasi dievaluasi',
  GROUND_TRUTH_UNAVAILABLE: 'Ground truth tidak tersedia',
  REFERENCE_MASK_AVAILABLE: 'Masker referensi tersedia',
  SADD_REFERENCE_COMPARED: 'Dibandingkan dengan SADD_REFERENCE',
  NO_LOCAL_NEEDS_ROW: 'Tidak ada baris SADD desa',
  NO_SADD_REFERENCE: 'Tidak ada rujukan SADD',
  MODEL_OUTPUT_UNAVAILABLE: 'Keluaran model tidak tersedia',
  INPUT_UNAVAILABLE: 'Input model tidak tersedia',
  NO_COMPARABLE_TARGET: 'Tidak ada target sebanding',
  DNN_INPUT_MISSING: 'Fitur DNN lokal tidak lengkap',
  SADD_LOCAL: 'SADD desa',
  SADD_FALLBACK: 'SADD induk',
  SADD_UNAVAILABLE: 'SADD tidak tersedia',
  REPORTED_NEED_COMPARED: 'Dibandingkan dengan Data Real',
  NO_REPORTED_REFERENCE: 'Tidak ada Data Real',
  NO_PREDICTION: 'Tidak ada prediksi model',
  DAMAGE_PREDICTION_AVAILABLE: 'Mask kerusakan tersedia',
  NO_VERIFIED_PAIR: 'Tidak ada pasangan pre/post',
  MODEL_NOT_VALIDATED: 'Model belum tervalidasi',
  NO_SEGMENTATION: 'Belum ada segmentasi',
  IMAGERY_AVAILABLE_NOT_EVALUATED: 'Citra tersedia, belum dievaluasi',
  NO_DATA: 'Tidak ada data',
};

// ok = usable evidence, warn = partial/estimate/unverified, danger = invalid
// model or failed inference, info = data simply absent (not an error).
const STATUS_TONE = {
  VALID_REFERENCE: 'ok',
  ACCURACY_EVALUATED: 'ok',
  REFERENCE_MASK_AVAILABLE: 'ok',
  SADD_REFERENCE_COMPARED: 'ok',
  SADD_LOCAL: 'ok',
  NO_REFERENCE_DAMAGE: 'warn',
  PREDICTION_AVAILABLE: 'warn',
  PREDICTION_WITH_REFERENCE: 'warn',
  PREDICTION_ONLY: 'warn',
  BUILDING_AVAILABLE: 'ok',
  BUILDING_EMPTY: 'warn',
  BUILDING_UNAVAILABLE: 'warn',
  PREDICTION_UNVALIDATED: 'warn',
  IN_SAMPLE_PREDICTION: 'warn',
  SADD_FALLBACK: 'warn',
  SPATIAL_MAPPING_UNVERIFIED: 'warn',
  MODEL_VALIDATION_REQUIRED: 'warn',
  NO_REFERENCE_SCENE: 'warn',
  INSUFFICIENT_REFERENCE_DATA: 'warn',
  NO_LOCAL_NEEDS_ROW: 'warn',
  NO_COMPARABLE_TARGET: 'warn',
  DNN_INPUT_MISSING: 'warn',
  MODEL_INPUT_INVARIANT: 'danger',
  INPUT_INCOMPATIBLE: 'danger',
  INFERENCE_FAILED: 'danger',
  INPUT_PAIR_INVALID: 'danger',
  REPORTED_NEED_COMPARED: 'ok',
  DAMAGE_PREDICTION_AVAILABLE: 'ok',
  NO_REPORTED_REFERENCE: 'info',
  NO_VERIFIED_PAIR: 'info',
  NO_SEGMENTATION: 'info',
  IMAGERY_AVAILABLE_NOT_EVALUATED: 'info',
  NO_DATA: 'info',
  MODEL_NOT_VALIDATED: 'warn',
};

// One short verdict per status; the backend reason is quoted only in its own
// block, so the same paragraph never appears twice in one panel.
const STATUS_SUMMARY = {
  MODEL_INPUT_INVARIANT: 'Keluaran model tidak bergantung pada citra masukan; model tidak dipakai untuk prediksi dan tidak ada mask yang dibuat.',
  NO_VALID_IMAGERY: 'Tidak ada citra yang layak dipakai sebagai masukan model.',
  INPUT_INCOMPATIBLE: 'Citra tidak memenuhi kontrak masukan model (kanal, ukuran, atau rentang nilai).',
  INFERENCE_FAILED: 'Inferensi gagal dijalankan pada scene desa ini.',
  NO_VALID_SCENE: 'Tidak ada scene xBD yang beririsan dengan wilayah ADM4 ini.',
  GROUND_TRUTH_UNAVAILABLE: 'Tidak ada ground truth per desa.',
};

const IMAGERY_TEXT = {
  USABLE: 'Layak pakai',
  HEAVILY_CLOUDED: 'Tidak layak (>50% awan)',
  NO_IMAGERY: 'Tidak ada citra',
};

const INFERENCE_TEXT = {
  NOT_RUN: 'Tidak dijalankan',
  RUN: 'Dijalankan',
};

const GEOREF_TEXT = {
  VERIFIED_WGS84: 'Terverifikasi (WGS84)',
  SPATIAL_MAPPING_VERIFIED: 'Terverifikasi',
  SPATIAL_MAPPING_UNVERIFIED: 'Belum terverifikasi',
};

// Two segmentation tasks are kept distinct: a single-epoch building model
// cannot answer the paired damage question, so the UI names which one applies.
const INPUT_TEXT = {
  MODEL_REQUIRES_PRE_POST_PAIR_6CH: 'Butuh pasangan pre/post 6 kanal',
};

const PAIR_TEXT = {
  NO_VERIFIED_PAIR: 'Tidak ada pasangan terverifikasi',
  VERIFIED_PAIR: 'Pasangan terverifikasi',
};

const pct = (v) => (v === null || v === undefined ? '—' : `${(v * 100).toFixed(2)}%`);
const num = (v, digits = 0) =>
  v === null || v === undefined ? '—' : Number(v).toLocaleString('id-ID', { maximumFractionDigits: digits });
const staleText = (status) => STATUS_TEXT[status] || status || '—';
const tone = (status) => STATUS_TONE[status] || 'info';
const georefText = (status) => (status ? GEOREF_TEXT[status] || status : '—');
const splitText = (split) => (split ? ({ training_split: 'training split', test_split: 'test split', mixed: 'campuran' }[split] || split) : null);

// F1 from precision/recall; all three stay null when the source is null.
function f1(row) {
  const precision = row?.precision;
  const recall = row?.recall;
  if (precision === null || precision === undefined || recall === null || recall === undefined) return null;
  if (precision + recall === 0) return 0;
  return (2 * precision * recall) / (precision + recall);
}

const unique = (values) => [...new Set(values.filter((v) => v !== null && v !== undefined && v !== ''))];

const HORIZON = {
  need_event: 'per kejadian',
  need_7d: '7 hari',
  need_1d: '1 hari',
  need_14d: '14 hari',
  need_30d: '30 hari',
};

export function RegionEvaluationBadge({ status, label }) {
  return (
    <span className={`region-ref-status ${tone(status)}`} title={staleText(status)}>
      {label || staleText(status)}
    </span>
  );
}

function Section({ title, right, badge, children }) {
  return (
    <section className="audit-group-section">
      <div className="audit-group-header">
        <h3>{title}</h3>
        <div className="audit-group-header-right">
          {right ? <span className="region-count">{right}</span> : null}
          {badge}
        </div>
      </div>
      {children}
    </section>
  );
}

// Label/value grid. Empty values are dropped rather than rendered as "—"
// rows that carry no information.
function KV({ rows }) {
  const present = rows.filter(([, value]) => value !== null && value !== undefined && value !== '');
  if (!present.length) return null;
  return (
    <dl className="region-kv">
      {present.map(([key, value]) => (
        <div className="region-kv-row" key={key}>
          <dt>{key}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Empty({ reason }) {
  return <div className="region-note">{reason}</div>;
}

function useEvaluation(adm4) {
  const [state, setState] = useState({ code: '', data: null, error: null });
  useEffect(() => {
    if (!adm4) return undefined;
    // Switching villages cancels the previous request: a slow village must not
    // keep a connection open and its response must never land on a new one.
    const controller = new AbortController();
    let alive = true;
    axios
      .get(`${API_URL}/api/allocation/evaluation/${encodeURIComponent(adm4)}`, {
        signal: controller.signal,
        timeout: 120000,
      })
      .then((res) => {
        if (alive) setState({ code: adm4, data: res.data, error: null });
      })
      .catch((err) => {
        if (!alive || axios.isCancel(err)) return;
        const detail = err?.code === 'ECONNABORTED'
          ? 'timeout 120 s'
          : err?.response?.status
            ? `HTTP ${err.response.status}`
            : err?.message || 'gagal memuat';
        setState({ code: adm4, data: null, error: detail });
      });
    return () => {
      alive = false;
      controller.abort();
    };
  }, [adm4]);
  // Loading is derived: a response that belongs to another ADM4 is never shown
  // for the current one, so switching villages cannot display stale figures.
  if (!adm4) return { data: null, error: null, loading: false };
  if (state.code !== adm4) return { data: null, error: null, loading: true };
  return { data: state.data, error: state.error, loading: false };
}

const fmtProb = (v) => (v === null || v === undefined ? '—' : Number(v).toFixed(4));

export function CnnPanel({ cnn, compact = false }) {
  if (!cnn) return <Empty reason="Status segmentasi tidak tersedia." />;
  const metrics = cnn.metrics;
  const perScene = Array.isArray(cnn.per_scene) ? cnn.per_scene : [];
  const sceneDetails = Array.isArray(cnn.scene_details) ? cnn.scene_details : [];
  const stats = cnn.probability_statistics;
  const counts = cnn.pixel_count_by_threshold;
  const groundTruth = cnn.ground_truth || {};
  const diagnostic = cnn.diagnostic || {};
  const validation = cnn.model_validation || {};
  // A block from a model that passed independent validation is valid even
  // though the legacy production artefact was not.
  const modelValid = Boolean(cnn.model_validated)
    || (cnn.status !== 'MODEL_INPUT_INVARIANT' && !validation.status);
  // A mask counts as produced only when a valid model actually emitted one;
  // an invalid model's raw pixel count is not a prediction.
  const hasPrediction = Boolean(cnn.pixel_count) && modelValid;
  const predictionScenes = Array.isArray(cnn.prediction_scenes) ? cnn.prediction_scenes : [];
  const sceneCount = sceneDetails.length || (Array.isArray(cnn.scenes) ? cnn.scenes.length : 0);
  const headline = STATUS_SUMMARY[cnn.status] || cnn.reason || '';
  // For an invariant model the validation note duplicates the status reason;
  // it is printed once, in the model block.
  const validationNote = validation.note && validation.note !== headline ? validation.note : '';
  // Metrics are shown only for a reference village with an accepted model;
  // every other path keeps them null instead of printing placeholder numbers.
  // Test-set metrics are evidence about the model, not about the village. They
  // are shown for any village the artifact measured, labelled by validity: an
  // invalid model's numbers are proof of failure, never an accuracy claim.
  const accuracy = metrics || null;
  const accuracyClaimable = Boolean(metrics) && cnn.status === 'VALID_REFERENCE';
  const split = splitText(cnn.dataset_split);

  return (
    <>
      <div className="audit-model-badge cnn">
        <span className="audit-badge-tag">
          {cnn.model_name || 'ResNet50-UNet'} · {cnn.task_type || 'segmentasi bangunan'}
        </span>
        <span className="audit-badge-arch">256×256×6 → 256×256×1</span>
      </div>

      <Section title="1 · Status Segmentasi">
        {headline && <div className="region-note">{headline}</div>}
        <KV
          rows={[
            ['Model', cnn.model_name ? `${cnn.model_name}${cnn.model_hash ? ` (${cnn.model_hash})` : ''}` : null],
            ['Task', cnn.task_type],
            ['Sumber citra', cnn.image_source || cnn.reference_source],
            ['Dataset', split],
            ['Inferensi', cnn.inference_status ? INFERENCE_TEXT[cnn.inference_status] || cnn.inference_status : null],
            ['Mask diproduksi', hasPrediction ? 'Ya' : 'Tidak'],
          ]}
        />
      </Section>

      <Section title="2 · Citra dan Scene" right={`${sceneCount} scene`}>
        {sceneCount === 0 ? (
          <div className="region-note">Tidak ada scene untuk ADM4 ini.</div>
        ) : (
          <>
            <KV
              rows={[
                ['Citra', cnn.imagery_usability ? IMAGERY_TEXT[cnn.imagery_usability] || cnn.imagery_usability : null],
                ['Awan terbaik', cnn.best_cloud_cover === null || cnn.best_cloud_cover === undefined
                  ? null
                  : `${Number(cnn.best_cloud_cover).toFixed(1)}%`],
                // What the search actually returned, not just "a scene exists".
                ['Scene ditemukan', cnn.scenes_found ? num(cnn.scenes_found) : null],
                ['Sumber', (cnn.source_mix && cnn.source_mix.length) ? cnn.source_mix.join(' · ') : null],
                ['Resolusi', (cnn.resolutions_m && cnn.resolutions_m.length)
                  ? `${cnn.resolutions_m.join(', ')} m`
                  : (unique(sceneDetails.map((row) => row.image_resolution_m)).length
                    ? `${unique(sceneDetails.map((row) => row.image_resolution_m)).join(', ')} m`
                    : null)],
                ['Tanggal terbaik', cnn.acquisition_date ? String(cnn.acquisition_date).slice(0, 10) : null],
                ['Georeferensi', georefText(cnn.georeference_status)],
              ]}
            />
            {compact ? (
              <div className="region-note">
                {sceneCount} scene: {sceneDetails.length
                  ? sceneDetails.slice(0, 2).map((row) => row.scene_id).join(', ')
                  : cnn.scenes.slice(0, 2).join(', ')}
                {sceneCount > 2 ? ` (+${sceneCount - 2})` : ''}
              </div>
            ) : sceneDetails.length ? (
              <div className="region-table-scroll">
                <table className="region-table">
                  <thead>
                    <tr><th>Scene</th><th>Sumber</th><th>Akuisisi</th><th>Cloud %</th><th>Resolusi</th><th>Tile</th></tr>
                  </thead>
                  <tbody>
                    {sceneDetails.map((row) => (
                      <tr key={row.scene_id}>
                        <td className="region-cell-scene">{row.scene_id}</td>
                        <td>{row.image_source || row.collection || '—'}</td>
                        <td>{row.acquisition_date ? String(row.acquisition_date).slice(0, 10) : '—'}</td>
                        <td className="region-num">{row.cloud_cover === null || row.cloud_cover === undefined ? '—' : Number(row.cloud_cover).toFixed(1)}</td>
                        <td className="region-num">{row.image_resolution_m ? `${row.image_resolution_m} m` : '—'}</td>
                        <td>{row.mgrs_tile || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="region-note region-scene-list">{cnn.scenes.join(', ')}</div>
            )}
          </>
        )}
      </Section>

      <Section
        title="3 · Validitas Model"
        badge={<RegionEvaluationBadge status={validation.status || (modelValid ? 'VALID_REFERENCE' : 'MODEL_VALIDATION_REQUIRED')} />}
        right={modelValid ? 'valid' : 'belum valid'}
      >
        <KV
          rows={[
            ['Status', validation.status ? 'Tidak lolos validasi' : (modelValid ? 'Lolos validasi' : 'Validasi belum dijalankan')],
            // Two different tasks; the model can only serve the paired one.
            ['Tugas model', cnn.task_type],
            ['Kesesuaian input', cnn.input_compatibility
              ? INPUT_TEXT[cnn.input_compatibility] || cnn.input_compatibility
              : null],
            ['Pasangan pre/post', cnn.pair_status ? PAIR_TEXT[cnn.pair_status] || cnn.pair_status : null],
            ['Varians spasial tetap', validation.input_invariance === null || validation.input_invariance === undefined
              ? null
              : `${(validation.input_invariance * 100).toFixed(3)}%`],
            ['Varians dipicu input', validation.input_driven_share === null || validation.input_driven_share === undefined
              ? null
              : `${(validation.input_driven_share * 100).toFixed(4)}%`],
          ]}
        />
        {validationNote && <div className="region-note">{validationNote}</div>}
        {diagnostic.input_invariance && diagnostic.input_invariance !== validation.status && (
          <div className="region-note">
            Diagnostik: {diagnostic.input_invariance}{diagnostic.note ? ` — ${diagnostic.note}` : ''}
          </div>
        )}
        {!modelValid && (
          <div className="region-note">
            Model tidak dipakai menghasilkan mask, sehingga luas prediksi dan metrik akurasi tidak ditampilkan.
          </div>
        )}
      </Section>

      <Section
        title="4 · Ground Truth dan Akurasi"
        badge={<RegionEvaluationBadge status={groundTruth.status || 'GROUND_TRUTH_UNAVAILABLE'} />}
      >
        <KV
          rows={[
            ['Ground truth', groundTruth.label || (groundTruth.status === 'GROUND_TRUTH_UNAVAILABLE' ? 'BELUM ADA GROUND TRUTH' : staleText(groundTruth.status))],
            ['Akurasi', accuracy
              ? (accuracyClaimable ? 'dihitung (test split)' : 'tidak diklaim — model belum valid')
              : 'tidak dihitung'],
            ['Referensi', accuracy || groundTruth.status === 'REFERENCE_MASK_AVAILABLE'
              ? 'masker xBD held-out test split'
              : null],
          ]}
        />
        {accuracy && (
          <>
            <div className={`region-note${accuracyClaimable ? '' : ' eval-warn'}`}>
              {accuracyClaimable
                ? 'Metrik terhadap masker referensi xBD pada test split — bukti performa model, bukan klaim akurasi operasional desa.'
                : 'Metrik test split artefak ini, ditampilkan sebagai bukti kegagalan: model belum lolos validasi, sehingga angka ini bukan akurasi desa.'}
            </div>
            {!compact && (accuracy.t0_5.dice < 0.05 || accuracy.t0_5.iou < 0.05) && (
              <div className="region-note eval-warn">
                Dice {pct(accuracy.t0_5.dice)} menandakan model hampir tidak menandai area yang benar;
                angka ini dilaporkan apa adanya, bukan sebagai akurasi.
              </div>
            )}
            <MetricBars
              items={[
                { label: 'Dice t=0.5', value: accuracy.t0_5.dice, tone: 'blue' },
                { label: 'IoU t=0.5', value: accuracy.t0_5.iou, tone: 'blue' },
                { label: 'Precision t=0.5', value: accuracy.t0_5.precision, tone: 'amber' },
                { label: 'Recall t=0.5', value: accuracy.t0_5.recall, tone: 'green' },
                { label: 'F1 t=0.5', value: f1(accuracy.t0_5), tone: 'blue' },
              ]}
              format={(v) => `${(v * 100).toFixed(2)}%`}
            />
            {!compact && (
              <ConfusionMatrix
                tp={accuracy.t0_5.tp}
                fp={accuracy.t0_5.fp}
                fn={accuracy.t0_5.fn}
                tn={accuracy.t0_5.tn}
              />
            )}
            <KV
              rows={[
                ['Luas referensi', accuracy.t0_5.reference_area_m2 === null || accuracy.t0_5.reference_area_m2 === undefined
                  ? null
                  : `${num(accuracy.t0_5.reference_area_m2, 1)} m²`],
                ['Luas prediksi', accuracy.t0_5.predicted_area_m2 === null || accuracy.t0_5.predicted_area_m2 === undefined
                  ? null
                  : `${num(accuracy.t0_5.predicted_area_m2, 1)} m²`],
                ['Threshold t=0.9 Dice', accuracy.t0_9 ? pct(accuracy.t0_9.dice) : null],
              ]}
            />
          </>
        )}
        {!accuracy && (
          <div className="region-note">
            Metrik tidak ditampilkan: {groundTruth.status === 'REFERENCE_MASK_AVAILABLE'
              ? 'masker referensi ada, tetapi model belum lolos validasi, sehingga angka bukan akurasi.'
              : 'tidak ada ground truth independen untuk desa ini'}
            {!modelValid ? ' dan model belum valid.' : '.'}
          </div>
        )}
      </Section>

      {hasPrediction && (
        <Section title="5 · Hasil Prediksi" right={cnn.threshold ? `t=${cnn.threshold}` : undefined}>
          <KV
            rows={[
              ['Luas prediksi', cnn.predicted_area !== null && cnn.predicted_area !== undefined
                ? `${num(cnn.predicted_area, 1)} m²`
                : null],
              ['Piksel prediksi', cnn.pixel_count ? num(cnn.pixel_count) : null],
              ['Scene dipakai', predictionScenes.length ? String(predictionScenes.length) : null],
              ['Model', cnn.model_validated ? `${cnn.model_name || 'eksperimen'} · lolos validasi` : null],
              ['Georeferensi', georefText(cnn.georeference_status)],
            ]}
          />
          {predictionScenes.length > 0 && (
            <div className="eval-pred-list">
              {predictionScenes.map((scene) => (
                <div className="eval-pred-item" key={scene.scene_id}>
                  <span className="eval-pred-scene">{scene.scene_id}</span>
                  <span className="eval-pred-area">
                    {scene.predicted_area_m2 !== null && scene.predicted_area_m2 !== undefined
                      ? `${num(scene.predicted_area_m2, 1)} m²`
                      : '—'}
                  </span>
                  <span className="eval-pred-prob">
                    p̄ {scene.probability_mean !== null && scene.probability_mean !== undefined
                      ? Number(scene.probability_mean).toFixed(3)
                      : '—'}
                  </span>
                </div>
              ))}
            </div>
          )}
          <div className="region-note">
            Akurasi tingkat desa belum dihitung: luas ini hasil inferensi, bukan angka akurasi.
            Model dievaluasi pada test split independen (Dice 0,41).
          </div>
        </Section>
      )}

      {hasPrediction && stats && (
        <Section title="6 · Distribusi Probabilitas" right="t=0.5">
          <KV
            rows={[
              ['Mean', fmtProb(stats.mean)],
              ['Min', fmtProb(stats.min)],
              ['Max', fmtProb(stats.max)],
              ['Median', fmtProb(stats.median)],
              ['Std. deviasi', fmtProb(stats.std)],
              ['Piksel ≥ 0.5', num(counts?.t_05)],
            ]}
          />
          {!compact && perScene.length > 0 && (
            <div className="region-table-scroll">
              <table className="region-table">
                <thead>
                  <tr><th>Scene</th><th>Min</th><th>Max</th><th>Mean</th><th>≥0.5 px</th><th>Georeferensi</th></tr>
                </thead>
                <tbody>
                  {perScene.map((row) => (
                    <tr key={row.scene_id}>
                      <td className="region-cell-scene">{row.scene_id}</td>
                      <td className="region-num">{fmtProb(row.probability_statistics?.min)}</td>
                      <td className="region-num">{fmtProb(row.probability_statistics?.max)}</td>
                      <td className="region-num">{fmtProb(row.probability_statistics?.mean)}</td>
                      <td className="region-num">{num(row.prediction_pixel_count?.t_05)}</td>
                      <td>{georefText(row.georeference_status)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Section>
      )}
    </>
  );
}

/**
 * Model history: the legacy production artifact. Its verdict is a fact about
 * the model, not a segmentation result, so it stays a short block here instead
 * of duplicating the damage panel.
 */
export function LegacyModelPanel({ cnn }) {
  if (!cnn) return null;
  const validation = cnn.model_validation || {};
  const invariant = cnn.status === 'MODEL_INPUT_INVARIANT' || validation.status === 'MODEL_INPUT_INVARIANT';
  return (
    <Section
      title="Riwayat Model Produksi"
      right={cnn.model_name || 'ResNet50-UNet'}
      badge={<RegionEvaluationBadge status={cnn.status} />}
    >
      <KV
        rows={[
          ['Artefak', cnn.model_artifact || cnn.model_hash || null],
          ['Hash', cnn.model_hash],
          ['Task', cnn.task_type],
          ['Keputusan', invariant ? 'Model input-invariant — tidak dipakai memprediksi' : 'Lolos validasi'],
          ['Varians spasial tetap', validation.input_invariance !== null && validation.input_invariance !== undefined
            ? `${(validation.input_invariance * 100).toFixed(3)}%` : null],
          ['Varians dipicu input', validation.input_driven_share !== null && validation.input_driven_share !== undefined
            ? `${(validation.input_driven_share * 100).toFixed(4)}%` : null],
        ]}
      />
      {invariant && (
        <div className="region-note">
          Model produksi lama tidak menghasilkan mask yang dapat dipakai: keluarannya tidak
          bergantung pada citra masukan. Segmentasi kerusakan memakai model xBD terpisah
          (lihat panel Segmentasi Kerusakan), segmentasi bangunan memakai model bangunan.
        </div>
      )}
    </Section>
  );
}

export function DnnPanel({ dnn, compact = false }) {
  if (!dnn) return <Empty reason="Status DNN tidak tersedia." />;
  const reference = dnn.village_evaluation || dnn.reported_reference || {};
  const pairCount = reference.comparison_pairs || 0;
  const inputs = dnn.inputs;
  const catalogPreview = Array.isArray(dnn.catalog_preview) ? dnn.catalog_preview : [];
  const availablePreview = catalogPreview.filter(
    (row) => row.status === 'available' && row.model_supported === true
  );
  const predictionUnits = unique(availablePreview.map((row) => row.unit || ''));
  const basis = inputs?.basis || dnn.inputs_basis || {};
  const basisValue = (record, unit) => {
    const provenance = record?.provenance || {};
    const status = provenance.status
      || (record?.value === null || record?.value === undefined ? 'unavailable' : 'available');
    if (status !== 'available' && status !== 'published') {
      const state = status === 'ambiguous' ? 'ambigu — belum diadopsi' : 'tidak tersedia';
      return provenance.reason ? `${state}: ${provenance.reason}` : state;
    }
    if (record.value === null || record.value === undefined) return 'tidak tersedia';
    const value = Number(record.value);
    const period = provenance.year || provenance.period || '';
    return Number.isFinite(value)
      ? `${num(value, 0)} ${unit}${period ? ` · ${period}` : ''}`
      : 'tidak tersedia';
  };
  const hasComparison = pairCount > 0;
  const compStatus = reference.status || dnn.status;
  return (
    <>
      <div className="audit-model-badge dnn">
        <span className="audit-badge-tag">DNN Logistik · ADM4</span>
        <span className="audit-badge-arch">
          {dnn.model?.input_dim ?? '—'} input → {dnn.target_catalog_count ?? dnn.model?.active_targets_count ?? '—'} target
        </span>
      </div>
      <Section title="Evaluasi DNN Logistik" badge={<RegionEvaluationBadge status={dnn.status} />}>
        <KV
          rows={[
            ['Model', dnn.model?.model_id
              ? `${dnn.model.model_id}${dnn.model.model_version ? ` (${dnn.model.model_version})` : ''}`
              : null],
            ['Target katalog desa', reference.catalog_targets === undefined || reference.catalog_targets === null
              ? null
              : `${num(reference.catalog_targets)} target dinamis`],
            ['Target didukung model', dnn.supported_targets_count === undefined || dnn.supported_targets_count === null
              ? null
              : `${num(dnn.supported_targets_count)} didukung · ${num(dnn.unsupported_targets_count ?? 0)} belum didukung`],
            ['Prediksi tersedia', reference.predictions_available === null || reference.predictions_available === undefined
              ? null
              : `${num(reference.predictions_available)} target`],
            ['Status pembanding desa', staleText(compStatus)],
            ['Ground truth lokal', reference.reference_rows === undefined ? null : `${num(reference.reference_rows)} target Data Real`],
            ['Pasangan evaluasi valid', `${num(pairCount)} target identik`],
            ['Sumber evaluasi', 'Dynamic DNN · katalog SADD desa'],
            ['Ground truth', reference.ground_truth || 'UNAVAILABLE'],
          ]}
        />

        <div className="eval-features">
          <div className="eval-features-title">Sumber data terpisah (bukan nilai yang saling menggantikan)</div>
          <KV
            rows={[
              ['Populasi estimasi WorldPop', basisValue(basis.worldpop_population, 'jiwa')],
              ['KK administrasi Dukcapil', basisValue(basis.dukcapil_total_households, 'KK')],
              ['KK terdampak fact_impact', basisValue(basis.impact_affected_households, 'KK')],
              ['Jiwa terdampak fact_impact', basisValue(basis.impact_affected_people, 'jiwa')],
              ['Baseline jiwa terdampak SADD', basisValue(basis.sadd_baseline_people, 'jiwa')],
              ['Bangunan rusak terverifikasi', basisValue(basis.damage_count, 'bangunan')],
            ]}
          />
        </div>

        {inputs && (
          <div className="eval-features">
            <div className="eval-features-title">Fitur yang masuk ke model</div>
            <div className="eval-features-grid">
              {(inputs.order || []).map((name) => {
                const measured = inputs.measured?.[name];
                const isConstant = Object.prototype.hasOwnProperty.call(inputs.training_constant || {}, name);
                const featureLabels = {
                  population: 'Populasi estimasi WorldPop',
                  households: 'KK administrasi Dukcapil',
                  affected_kk: 'KK terdampak fact_impact',
                  damage_count: 'Bangunan rusak terverifikasi',
                };
                return (
                  <div className={`eval-feature ${isConstant ? 'constant' : measured === null || measured === undefined ? 'missing' : 'measured'}`} key={name}>
                    <span className="eval-feature-name">{featureLabels[name] || name.replace(/_/g, ' ')}</span>
                    <span className="eval-feature-value">
                      {inputs.vector?.[name] === null || inputs.vector?.[name] === undefined
                        ? '—'
                        : name === 'population' || name === 'households'
                          // People and households are counts: whole numbers only.
                          ? num(Math.round(inputs.vector[name]))
                          : num(inputs.vector[name], 2)}
                    </span>
                    <span className="eval-feature-note">
                      {isConstant ? 'konstan saat training' : measured === null || measured === undefined ? 'tidak terukur' : 'terukur'}
                    </span>
                  </div>
                );
              })}
            </div>
            {dnn.feature_gaps && <div className="region-note">{dnn.feature_gaps}</div>}
          </div>
        )}

        {!hasComparison && (
          <div className="region-note">
            BELUM ADA GROUND TRUTH desa ({staleText(compStatus)}). {dnn.status === 'PARENT_ONLY'
              ? 'SADD hanya tersedia di tingkat induk, jadi perbandingan skala desa tidak dihitung.'
              : dnn.reason || 'Tidak ada baris pembanding yang identik.'}
          </div>
        )}

        {catalogPreview.length > 0 && (
          <div className="region-group">
            <div className="region-subhead">
              <span>Katalog Target DNN Dinamis</span>
              <span className="region-count">
                {num(dnn.target_catalog_count ?? catalogPreview.length)} katalog ·{' '}
                {num(dnn.supported_targets_count ?? 0)} didukung · {num(availablePreview.length)} tersedia
              </span>
            </div>
            {predictionUnits.map((unit) => (
              <PredictionBars
                key={unit || 'tanpa-satuan'}
                rows={availablePreview.filter((row) => (row.unit || '') === unit).map((row) => ({
                  target: row.target_id,
                  label: `${(row.item_name || row.item_code || '').replace(/_/g, ' ')} · ${(row.subgroup_code || '').replace(/_/g, ' ')} · ${row.section || ''} · ${HORIZON[row.horizon] || row.horizon}`,
                  value: Number(row.predicted_quantity),
                }))}
                unit={unit}
                max={compact ? 6 : 10}
              />
            ))}
            {!compact && (
              <div className="region-table-scroll">
                <table className="region-table">
                  <thead>
                    <tr><th>Target ID</th><th>Section / periode</th><th>Prediksi</th><th>Dukungan</th><th>Alasan</th></tr>
                  </thead>
                  <tbody>
                    {catalogPreview.map((row, idx) => (
                      <tr key={row.target_id || `${row.item_code}-${idx}`}>
                        <td title={row.target_id}>{(row.item_name || row.item_code || '').replace(/_/g, ' ')} · {(row.subgroup_code || '').replace(/_/g, ' ')}</td>
                        <td>{row.section || '—'} · {HORIZON[row.horizon] || row.horizon || '—'} · {row.unit || '—'}</td>
                        <td className="region-num">
                          {row.model_supported === true && row.status === 'available' && row.predicted_quantity !== null && row.predicted_quantity !== undefined
                            ? `${num(row.predicted_quantity, 2)} ${row.unit || ''}`
                            : '—'}
                        </td>
                        <td>{row.model_supported === true ? 'Didukung model' : 'Belum didukung model'} · {row.status || '—'}</td>
                        <td>{row.reason || row.prediction_category || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        <ReportedReferencePanel reference={reference} compact={compact} />
      </Section>
      <BatchPredictionPanel batch={dnn.batch} compact={compact} />
    </>
  );
}

/**
 * The pre-computed national prediction for this village. Same artefact as the
 * allocation path, evaluated in a batch so a page open never runs the model.
 * The batch is displayed only when its feature vector and active model version
 * satisfy the same target contract as per-village allocation.
 */
export function BatchPredictionPanel({ batch, compact = false }) {
  if (!batch) return null;
  const features = batch.features || {};
  const measured = features.measured || {};
  const predictions = batch.predictions || {};
  const rows = Object.entries(predictions)
    .map(([target, value]) => {
      const [category, subgroup, section, horizon, unit] = target.split('::');
      return { target, category, subgroup, section, horizon, unit, value };
    })
    .sort((a, b) => Math.abs(Number(b.value)) - Math.abs(Number(a.value)));
  const predictionUnits = unique(rows.map((row) => row.unit || ''));
  const available = batch.status === 'PREDICTION_AVAILABLE';
  const population = Number(measured.population);
  return (
    <Section
      title="Prediksi Batch Nasional"
      right={available ? `${num(rows.length)} target aktif` : undefined}
      badge={
        <span className={`region-ref-status ${available ? 'ok' : 'info'}`}>
          {available ? 'Output terekam' : 'Belum tersedia'}
        </span>
      }
    >
      {available ? (
        <>
          <KV
            rows={[
              ['Model', batch.model_version],
              ['Populasi (WorldPop)', Number.isFinite(population)
                ? `${Math.round(population).toLocaleString('id-ID')} jiwa` : null],
              ['KK (Dukcapil)', Number.isFinite(Number(measured.households))
                ? Math.round(Number(measured.households)).toLocaleString('id-ID')
                : 'tidak tercatat'],
              ['Target output aktif', num(rows.length)],
              ['Ground truth', 'tidak tersedia'],
            ]}
          />
          {predictionUnits.map((unit) => (
            <PredictionBars
              key={unit || 'tanpa-satuan'}
              rows={rows.filter((row) => (row.unit || '') === unit).map((row) => ({
                target: row.target,
                label: `${(row.category || '').replace(/_/g, ' ')} · ${(row.subgroup || '').replace(/_/g, ' ')} · ${row.section || ''} · ${HORIZON[row.horizon] || row.horizon}`,
                value: Number(row.value),
              }))}
              unit={unit}
              max={compact ? 6 : 12}
            />
          ))}
          {!compact && rows.length > 0 && (
            <div className="region-table-scroll">
              <table className="region-table">
                <thead>
                  <tr><th>Komoditas</th><th>Subgroup</th><th>Periode</th><th>Nilai</th><th>Satuan</th></tr>
                </thead>
                <tbody>
                  {rows.slice(0, 12).map((row) => (
                    <tr key={row.target}>
                      <td>{(row.category || '').replace(/_/g, ' ')}</td>
                      <td>{(row.subgroup || '').replace(/_/g, ' ')}</td>
                      <td>{HORIZON[row.horizon] || row.horizon}</td>
                      <td className="region-num">{num(row.value, 2)}</td>
                      <td>{row.unit}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {rows.length > 12 && (
            <div className="region-note">
              Menampilkan 12 dari {num(rows.length)} head beroutput ≠ 0, diurutkan nilai absolut.
            </div>
          )}
          {(() => {
            // A single sanity check a reader can verify: drinking water for 7
            // days must be >= 15 L/person (Sphere 2018). The artefact emits
            // ~0,06 L/person, so its scale is called out rather than trusted.
            const water = Number(
              Object.entries(predictions).find(([k]) => k.startsWith('air_minum::umum::')
                && k.includes('estimasi') && k.endsWith('liter'))?.[1]
            );
            if (!Number.isFinite(population) || population <= 0 || !Number.isFinite(water) || water <= 0) return null;
            const perPerson = water / population;
            if (perPerson >= 15) return null;
            return (
              <div className="region-note eval-warn">
                Skala output tidak masuk akal: air minum 7 hari = {num(water, 2)} L untuk
                {' '}{Math.round(population).toLocaleString('id-ID')} jiwa
                ({perPerson.toFixed(3)} L/jiwa). Standar Sphere 2018 menuntut ≥ 15 L/jiwa untuk
                7 hari. Nilai ini adalah keluaran artefak apa adanya, bukan kebutuhan yang dapat
                dipakai untuk alokasi.
              </div>
            );
          })()}
          <div className="region-note">
            Hanya target yang terdaftar pada model aktif ditampilkan. Nilai nol tetap merupakan
            keluaran model, bukan target yang tidak terdaftar; belum ada ground truth pembanding.
          </div>
        </>
      ) : (
        <Empty reason={batch.reason || 'Prediksi batch belum mencakup desa ini.'} />
      )}
    </Section>
  );
}

/**
 * Model output vs the operator-reported need. Different from the SADD estimate
 * comparison above: the reference here is a reported quantity, so MAE/RMSE are
 * real errors — against a declaration, not against measured consumption.
 */
export function ReportedReferencePanel({ reference, compact = false }) {
  if (!reference) return null;
  const groups = reference.groups || [];
  const compared = reference.status === 'REPORTED_NEED_COMPARED';
  return (
    <div className="eval-reported">
      <div className="region-subhead">
        <span>Model vs Data Real (dilaporkan)</span>
        <RegionEvaluationBadge status={reference.status} />
      </div>
      <KV
        rows={[
          ['Baris prediksi', reference.predictions_available !== undefined
            ? `${num(reference.predictions_available)}` : null],
          ['Baris Data Real', reference.reference_rows !== undefined
            ? `${num(reference.reference_rows)}` : null],
          ['Target katalog', reference.catalog_targets !== undefined
            ? `${num(reference.catalog_targets)}` : null],
          ['Pasangan identik', reference.comparison_pairs !== undefined
            ? `${num(reference.comparison_pairs)}` : null],
          ['Rujukan', reference.reference_label],
        ]}
      />
      {!compared && <div className="region-note">{reference.reason}</div>}
      {(reference.targets || []).length > 0 && (
        <div className="region-table-scroll">
          <table className="region-table">
            <thead>
              <tr><th>Target katalog</th><th>Identitas lengkap</th><th>Prediksi</th><th>Data Real</th><th>Status</th><th>Alasan</th></tr>
            </thead>
            <tbody>
              {reference.targets.map((target) => (
                <tr key={target.target_id}>
                  <td title={target.target_id}>{(target.category_code || '').replace(/_/g, ' ')}</td>
                  <td>{target.subgroup_code || '—'} · {target.section || '—'} · {target.period || '—'} · {target.unit || '—'}</td>
                  <td className="region-num">{target.prediction_status === 'available' && target.prediction !== undefined ? num(target.prediction, 2) : '—'}</td>
                  <td className="region-num">{target.actual_status === 'available' && target.actual !== undefined ? num(target.actual, 2) : '—'}</td>
                  <td>{target.status}</td>
                  <td>{target.reason || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {compared && groups.map((group) => (
        <div className="region-group" key={group.unit}>
          <div className="region-code-line">
            <span>Satuan <b>{group.unit}</b></span>
            <span>n = {group.n} · Bias {num(group.bias, 3)} {group.unit}</span>
          </div>
          <MetricBars
            items={[
              { label: 'MAE', value: group.mae, tone: 'amber' },
              { label: 'RMSE', value: group.rmse, tone: 'amber' },
              { label: '|Bias|', value: group.bias === null || group.bias === undefined ? null : Math.abs(group.bias), tone: 'blue' },
              { label: 'R²', value: group.r2, tone: 'green' },
            ]}
            max={Math.max(
              group.mae || 0, group.rmse || 0, Math.abs(group.bias || 0), group.r2 || 0
            ) || 1}
            format={(v) => num(v, 3)}
          />
          {group.r2 === null && (
            <div className="region-note">
              R² tidak dihitung: butuh minimal 3 pasangan dan nilai aktual yang bervariasi.
            </div>
          )}
          {/* A scatter with one actual value is a vertical line: it says nothing
              about agreement, so it is replaced by the residual table alone. */}
          {!compact && new Set((group.rows || []).map((row) => row.actual)).size > 1 && (
            <ActualVsPredicted
              pairs={(group.rows || []).map((row) => ({
                sadd_reference: row.actual,
                prediction: row.prediction,
                category_code: row.category_code,
              }))}
              unit={group.unit}
              xLabel="Data Real"
            />
          )}
          {/* The sidebar shows the worst rows only; the full 107-row set is a
              data file, not a panel. */}
          <div className="region-table-scroll">
            <table className="region-table">
              <thead>
                <tr><th>Komoditas</th><th>Aktual</th><th>Prediksi</th><th>Selisih</th></tr>
              </thead>
              <tbody>
                {(group.rows || [])
                  .slice()
                  .sort((a, b) => Math.abs(b.difference) - Math.abs(a.difference))
                  .slice(0, 8)
                  .map((row, index) => (
                    <tr key={`${row.category_code}-${row.subgroup_code}-${row.horizon}-${index}`}>
                      <td>
                        {(row.item_label || row.category_code || '').replace(/_/g, ' ')}
                        <small className="region-cell-sub"> {HORIZON[row.horizon] || row.horizon}</small>
                      </td>
                      <td className="region-num">{num(row.actual, 2)}</td>
                      <td className="region-num">{num(row.prediction, 2)}</td>
                      <td className={`region-num ${row.difference > 0 ? 'diff-over' : 'diff-under'}`}>
                        {num(row.difference, 2)}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
          {(group.rows || []).length > 8 && (
            <div className="region-note">
              Menampilkan 8 selisih terbesar dari {num((group.rows || []).length)} baris satuan {group.unit}.
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

export function SaddPanel({ sadd }) {
  if (!sadd) return <Empty reason="Status SADD tidak tersedia." />;
  const local = sadd.status === 'SADD_LOCAL';
  return (
    <Section title="Kebutuhan Bantuan SADD" badge={<RegionEvaluationBadge status={sadd.status} />}>
      <KV
        rows={[
          ['Sumber', local
            ? `baris desa ${sadd.origin_code}`
            : `${sadd.level_label || sadd.level || '—'} ${sadd.origin_name || ''} (${sadd.origin_code || '—'})`],
          ['Skala', sadd.as_village_need ? 'kebutuhan desa ini' : 'rujukan induk, bukan kebutuhan desa'],
          ['Cakupan', sadd.categories_total !== undefined
            ? `${sadd.categories_total} kategori · ${sadd.rows_total} baris`
            : null],
        ]}
      />
      {sadd.reason && <div className="region-note">{sadd.reason}</div>}
      {(sadd.categories || []).length > 0 && (
        <div className="region-table-scroll">
          <table className="region-table">
            <thead>
              <tr><th>Komoditas</th><th>Satuan</th><th>Section</th><th>Subgroup</th><th>Periode</th></tr>
            </thead>
            <tbody>
              {sadd.categories.map((row) => (
                <tr key={row.category_code}>
                  <td>{row.item_label || row.category_code}</td>
                  <td>{row.unit || '—'}</td>
                  <td>{row.sections.map((s) => (s === 'estimasi' ? 'Estimasi' : s)).join(', ')}</td>
                  <td>{row.subgroups.map((s) => s.replace(/_/g, ' ')).join(', ')}</td>
                  <td>{row.horizons.map((h) => HORIZON[h] || h).join(', ')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

export function SatelliteEvidencePanel({ evidence }) {
  if (!evidence) return null;
  const observations = evidence.observations || {};
  const rows = [
    ['Perubahan permukaan', observations.surface_change],
    ['Indikasi banjir', observations.flood_indication],
    ['Anomali termal', observations.thermal_anomaly],
    ['Footprint / keberadaan bangunan', observations.building_footprints],
    ['Metadata kerusakan bangunan', observations.building_damage],
  ];
  const details = (block) => {
    if (!block) return { sources: [], dates: [], resolutions: [], limitations: [] };
    const candidate = block.candidate_observations || block;
    const scenes = Array.isArray(candidate.scenes) ? candidate.scenes : [];
    const sourceRows = Array.isArray(candidate.sources) ? candidate.sources : [];
    const detections = Array.isArray(candidate.detections) ? candidate.detections : [];
    const sources = unique([
      candidate.source,
      ...sourceRows.map((row) => row.source),
      ...scenes.map((scene) => scene.source),
      ...detections.map((detection) => detection.source),
    ]);
    const dates = unique([
      candidate.fetched_at,
      candidate.queried_at,
      ...scenes.map((scene) => scene.acquisition_date),
      ...sourceRows.flatMap((source) => [
        source.acquisition_date,
        source.vintage,
        ...(source.scenes || []).map((scene) => scene.acquisition_date),
      ]),
      ...detections.map((detection) => detection.acquisition_date),
    ]);
    const resolutions = unique([
      candidate.resolution_m,
      candidate.nominal_resolution_m,
      ...scenes.map((scene) => scene.resolution_m),
      ...sourceRows.flatMap((source) => [
        source.resolution_m,
        ...(source.scenes || []).map((scene) => scene.resolution_m),
      ]),
    ]).map((value) => `${value} m`);
    const limitations = unique([
      block.reason,
      ...(Array.isArray(block.limitations) ? block.limitations : []),
      ...(Array.isArray(candidate.limitations) ? candidate.limitations : []),
      ...sourceRows.map((source) => source.semantics),
    ]);
    return { sources, dates, resolutions, limitations };
  };
  return (
    <Section
      title="Bukti Satelit (metadata, bukan prediksi gabungan)"
      badge={<RegionEvaluationBadge status={evidence.status || 'NO_DATA'} />}
    >
      <KV
        rows={[
          ['Status bukti', evidence.status || 'tidak tersedia'],
          ['Waktu evaluasi', evidence.evaluated_at || '—'],
          ['Metode', evidence.method || 'metadata saja'],
          ['Batas interpretasi', 'Ketersediaan citra/sensor bukan bukti perubahan, banjir, atau kerusakan bangunan'],
        ]}
      />
      <div className="region-table-scroll">
        <table className="region-table">
          <thead>
            <tr><th>Jenis bukti</th><th>Status</th><th>Sumber</th><th>Tanggal</th><th>Resolusi</th><th>Batasan</th></tr>
          </thead>
          <tbody>
            {rows.map(([label, block]) => {
              const info = details(block);
              return (
                <tr key={label}>
                  <td>{label}</td>
                  <td>{block?.status || 'tidak tersedia'}</td>
                  <td>{info.sources.join('; ') || '—'}</td>
                  <td>{info.dates.join(', ') || '—'}</td>
                  <td>{info.resolutions.join(', ') || '—'}</td>
                  <td>{info.limitations.join(' ') || '—'}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {evidence.provenance && (
        <div className="region-note">
          Provenance: {Object.entries(evidence.provenance)
            .map(([key, value]) => `${key.replace(/_/g, ' ')}: ${value}`)
            .join(' · ')}
        </div>
      )}
      {(evidence.interpretation_guardrails || []).length > 0 && (
        <div className="region-note">
          {(evidence.interpretation_guardrails || []).join(' ')}
        </div>
      )}
    </Section>
  );
}

/** Building segmentation: tiled high-resolution inference, never damage. */
export function BuildingPanel({ building }) {
  if (!building) return <Empty reason="Tidak ada data bangunan untuk desa ini." />;
  const code = encodeURIComponent(building.adm4_code || '');
  const available = building.segmentation_status === 'PREDICTION_AVAILABLE';
  const pixels = building.building_pixels || 0;
  const overlayUrl = available ? `${API_URL}/api/allocation/evaluation/${code}/mask/overlay` : null;
  const maskUrl = available ? `${API_URL}/api/allocation/evaluation/${code}/mask/building` : null;
  const test = building.segmentation_model_test || {};
  const grid = building.segmentation_grid || {};
  const footCheck = building.segmentation_footprint_check || {};
  const hasFootprints = (building.building_count || 0) > 0;
  return (
    <Section
      title="Segmentasi Bangunan"
      right={grid.tiles ? `${num(grid.tiles)} tile · ${grid.width_px}×${grid.height_px} px` : undefined}
      badge={
        <RegionEvaluationBadge
          status={
            available
              ? 'BUILDING_AVAILABLE'
              : (building.segmentation_status === 'IMAGERY_AVAILABLE_NOT_EVALUATED'
                ? 'IMAGERY_AVAILABLE_NOT_EVALUATED'
                : 'BUILDING_UNAVAILABLE')
          }
        />
      }
    >
      {available ? (
        <>
          <div className="region-seg-visual">
            <figure className="region-seg-figure">
              <a href={overlayUrl} target="_blank" rel="noreferrer">
                <img src={overlayUrl} alt="Overlay mask bangunan pada citra resolusi tinggi" loading="lazy" />
              </a>
              <figcaption>Overlay pada citra {building.segmentation_imagery} ({num(building.segmentation_resolution_m, 2)} m/px)</figcaption>
            </figure>
            <figure className="region-seg-figure">
              <a href={maskUrl} target="_blank" rel="noreferrer">
                <img src={maskUrl} alt="Mask biner bangunan" loading="lazy" />
              </a>
              <figcaption>Mask biner (t={building.segmentation_threshold})</figcaption>
            </figure>
          </div>
          <KV
            rows={[
              ['Luas bangunan terdeteksi', `${num(building.building_area_m2, 0)} m²`],
              ['Piksel bangunan', num(pixels)],
              ['Poligon hasil', building.segmentation_polygon_count ? num(building.segmentation_polygon_count) : null],
              ['Konsistensi footprint', hasFootprints
                ? `${num(building.footprint_area_m2, 0)} m² referensi (${num(building.building_count)} bangunan)`
                : null],
              ['Rasio luas terdeteksi / footprint', hasFootprints && building.building_area_m2
                ? `${(building.building_area_m2 / building.footprint_area_m2 * 100).toFixed(1)}%`
                : null],
              ['Model', `${building.segmentation_model}`],
              ['Metrik test split model', test.dice_mean !== undefined
                ? `Dice ${pct(test.dice_mean)} · IoU ${pct(test.iou_mean)} · P ${pct(test.precision_mean)} · R ${pct(test.recall_mean)} · F1 ${pct(test.f1_mean)}`
                : null],
              ['Citra', `${building.segmentation_imagery} zoom ${building.segmentation_zoom} · ${num(building.segmentation_resolution_m, 2)} m/px`],
              ['Threshold', building.segmentation_threshold],
              ['Piksel per meter', building.segmentation_pixel_area_m2
                ? `${num(building.segmentation_pixel_area_m2, 3)} m²/piksel`
                : null],
            ]}
          />
          <div className="region-note">
            {pixels === 0
              ? 'Model tidak menandai piksel bangunan pada citra ini — hasil inferensi nyata, bukan kegagalan, dan tidak ditutup dengan angka footprint.'
              : building.segmentation_note}
            {' '}Task ini segmentasi bangunan, bukan kerusakan; metrik di atas adalah metrik test split model, bukan akurasi desa.
          </div>
        </>
      ) : (
        <>
          <Empty reason={building.segmentation_reason || 'Belum ada inferensi segmentasi untuk desa ini.'} />
          <KV
            rows={[
              ['Model', building.segmentation_model || null],
              ['Validasi model', building.segmentation_model_validated ? 'Tervalidasi (xBD test split)' : null],
              ['Metrik test split model', test.dice_mean !== undefined
                ? `Dice ${pct(test.dice_mean)} · IoU ${pct(test.iou_mean)} · P ${pct(test.precision_mean)} · R ${pct(test.recall_mean)} (bukan akurasi desa)`
                : null],
              ['Jumlah bangunan (footprint)', hasFootprints ? num(building.building_count) : '0'],
              ['Luas footprint', hasFootprints ? `${num(building.footprint_area_m2, 0)} m²` : null],
              ['Sumber footprint', building.source],
              ['Lisensi', building.licence],
            ]}
          />
        </>
      )}
      {hasFootprints && footCheck.building_count ? (
        <div className="region-note">
          Pembanding independen: {num(footCheck.building_count)} bangunan / {num(footCheck.footprint_area_m2, 0)} m²
          dari Microsoft Global Building Footprints ({footCheck.source}). Kedua angka tidak dijumlahkan.
        </div>
      ) : null}
    </Section>
  );
}

/** Caveats that make a shown mask readable: resolution and an independent check. */
export function SegmentationCaveats({ building }) {
  if (!building) return null;
  const resolution = Number(building.segmentation_resolution_m);
  const mean = Number(building.segmentation_probability_mean);
  const detected = Number(building.building_area_m2);
  const check = building.segmentation_footprint_check || {};
  const reference = Number(check.footprint_area_m2);
  const notes = [];
  if (Number.isFinite(resolution) && resolution > 1.5) {
    notes.push(
      `Resolusi yang dipakai ${resolution.toFixed(2)} m/px, bukan 0,6 m/px: desa terlalu luas ` +
      'untuk anggaran tile, jadi zoom diturunkan. Bangunan di bawah ~2 m tidak terlihat dan mask ' +
      'meremehkan jumlah bangunan.'
    );
  }
  if (Number.isFinite(mean) && mean < 0.05) {
    notes.push(
      `Rata-rata probabilitas ${mean.toFixed(4)}: model ragu pada hampir seluruh piksel. Mask ` +
      'ditampilkan karena piksel di atas threshold nyata, tetapi ini bukti kelemahan, bukan keberhasilan.'
    );
  }
  if (Number.isFinite(reference) && reference > 0 && Number.isFinite(detected) && detected > 0) {
    const ratio = detected / reference;
    if (ratio > 1.6 || ratio < 0.6) {
      notes.push(
        `Luas terdeteksi ${(ratio * 100).toFixed(0)}% dari footprint independen ` +
        `(${Math.round(reference).toLocaleString('id-ID')} m²). Selisih ini berarti mask tidak ` +
        'dapat dipakai sebagai ukuran luas bangunan tanpa koreksi.'
      );
    }
  }
  if (Number.isFinite(reference) && reference === 0) {
    notes.push(
      'Release footprint tidak memuat bangunan untuk desa ini, jadi tidak ada pembanding ' +
      'independen dan hasil model tidak dapat dikonfirmasi.'
    );
  }
  if (!notes.length) return null;
  return (
    <ul className="region-caveats">
      {notes.map((note) => (
        <li key={note} className="region-note eval-warn">{note}</li>
      ))}
    </ul>
  );
}


/** Damage segmentation: the validated xBD experiment, per village mask. */
export function DamagePanel({ damage, compact = false }) {
  if (!damage) return <Empty reason="Status segmentasi kerusakan tidak tersedia." />;
  const experiment = damage.experiment || {};
  const metrics = experiment.metrics;
  const scenes = damage.scenes || [];
  const available = damage.status === 'DAMAGE_PREDICTION_AVAILABLE';
  const code = encodeURIComponent(damage.adm4_code || '');
  return (
    <Section
      title="Segmentasi Kerusakan (xBD)"
      right={available ? `${num(damage.predicted_pixels)} px` : undefined}
      badge={<RegionEvaluationBadge status={damage.status} />}
    >
      <div className="audit-model-badge cnn">
        <span className="audit-badge-tag">{experiment.model_name || 'xBD damage experiment'}</span>
        <span className="audit-badge-arch">256×256×6 (pre+post) → 256×256×1</span>
      </div>
      {available ? (
        <>
          <KV
            rows={[
              ['Luas terdeteksi', `${num(damage.predicted_area_m2, 1)} m²`],
              ['Piksel rusak', num(damage.predicted_pixels)],
              ['Scene dipakai', num(scenes.length)],
              ['Threshold', damage.threshold],
              ['Grid piksel', damage.grid_pixel_area_m2
                ? `${num(damage.grid_pixel_area_m2, 3)} m²/piksel` : null],
              ['Georeferensi', georefText(damage.georeference_status)],
            ]}
          />
          {!compact && scenes.length > 0 && (
            <>
              {/* First scene only: pre, post and overlay are what a reader needs
                  to judge the mask; the rest stay in the table below. */}
              <div className="region-seg-visual three-up">
                {[
                  ['pre', 'Citra pre-disaster'],
                  ['post', 'Citra post-disaster'],
                  ['overlay', 'Overlay mask pada post'],
                ].map(([kind, caption]) => {
                  const url = `${API_URL}/api/allocation/evaluation/${code}/damage/${encodeURIComponent(scenes[0].scene_id)}/${kind}`;
                  return (
                    <figure className="region-seg-figure" key={kind}>
                      <a href={url} target="_blank" rel="noreferrer">
                        <img src={url} alt={`${caption} ${scenes[0].scene_id}`} loading="lazy" />
                      </a>
                      <figcaption>{caption}</figcaption>
                    </figure>
                  );
                })}
              </div>
              <figure className="region-seg-figure damage-mask-figure">
                <a
                  href={`${API_URL}/api/allocation/evaluation/${code}/damage/${encodeURIComponent(scenes[0].scene_id)}/mask`}
                  target="_blank"
                  rel="noreferrer"
                >
                  <img
                    src={`${API_URL}/api/allocation/evaluation/${code}/damage/${encodeURIComponent(scenes[0].scene_id)}/mask`}
                    alt={`Mask kerusakan ${scenes[0].scene_id}`}
                    loading="lazy"
                  />
                </a>
                <figcaption>Mask prediksi kerusakan · {scenes[0].scene_id}</figcaption>
              </figure>
            </>
          )}
          {scenes.length > 0 && (
            <div className="region-table-scroll">
              <table className="region-table">
                <thead>
                  <tr><th>Scene</th><th>Piksel</th><th>Luas (m²)</th><th>p̄</th><th>p maks</th></tr>
                </thead>
                <tbody>
                  {scenes.map((scene) => (
                    <tr key={scene.scene_id}>
                      <td className="region-cell-scene">{scene.scene_id}</td>
                      <td className="region-num">{num(scene.predicted_pixels)}</td>
                      <td className="region-num">{num(scene.predicted_area_m2, 1)}</td>
                      <td className="region-num">{fmtProb(scene.probability_mean)}</td>
                      <td className="region-num">{fmtProb(scene.probability_max)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : (
        <>
          <Empty reason={damage.reason || 'Segmentasi kerusakan tidak dapat dijalankan.'} />
          {damage.imagery_context && (
            <KV
              rows={[
                ['Citra katalog', damage.imagery_context.source_mix?.length ? damage.imagery_context.source_mix.join(' · ') : null],
                ['Resolusi katalog', damage.imagery_context.resolutions_m?.length ? `${damage.imagery_context.resolutions_m.join(', ')} m` : null],
                ['Awan terbaik', damage.imagery_context.best_cloud_cover != null ? `${Number(damage.imagery_context.best_cloud_cover).toFixed(1)}%` : null],
                ['Keterbatasan', damage.imagery_context.note || null],
              ]}
            />
          )}
        </>
      )}
      {metrics && (
        <>
          <div className="region-subhead">
            <span>Metrik test split model (bukan akurasi desa)</span>
            <span className="region-count">{num(experiment.test_scenes)} scene</span>
          </div>
          <MetricBars
            items={[
              { label: 'Dice', value: metrics.dice, tone: 'blue' },
              { label: 'IoU', value: metrics.iou, tone: 'blue' },
              { label: 'Precision', value: metrics.precision, tone: 'amber' },
              { label: 'Recall', value: metrics.recall, tone: 'green' },
              { label: 'F1', value: metrics.f1, tone: 'blue' },
            ]}
            format={(v) => `${(v * 100).toFixed(2)}%`}
          />
          {!compact && experiment.per_class_recall && (
            <KV
              rows={[
                ['Recall minor (class 2)', pct(experiment.per_class_recall['2'])],
                ['Recall major (class 3)', pct(experiment.per_class_recall['3'])],
                ['Recall destroyed (class 4)', pct(experiment.per_class_recall['4'])],
                ['Label', experiment.label_rule],
                ['Split', experiment.split],
              ]}
            />
          )}
        </>
      )}
      <div className="region-note">
        Ground truth tingkat desa Indonesia tidak tersedia; metrik di atas adalah hasil
        test split xBD, dipisahkan dari angka desa.
      </div>
    </Section>
  );
}

/** Sidebar summary: the numbers a responder needs, not the full audit trail. */
function RegionQuickSummary({ data }) {
  const coverage = data.coverage || {};
  const population = coverage.population || {};
  const building = data.building || {};
  const damage = data.damage || {};
  const reported = (data.dnn || {}).reported_reference || {};
  const groups = reported.groups || [];
  const pairs = reported.comparison_pairs || 0;
  const mae = groups.length ? groups[0].mae : null;
  const unit = groups.length ? groups[0].unit : '';
  const popValue = Number(population.value);
  return (
    <div className="region-quick">
      <div className="region-quick-row">
        <span className="region-quick-key">Populasi</span>
        <span className="region-quick-val">
          {Number.isFinite(popValue) && population.value !== null && population.value !== undefined
            ? `${Math.round(popValue).toLocaleString('id-ID')} jiwa`
            : 'tidak tersedia'}
          {population.source ? <small className="region-cell-sub"> · {population.source} {population.year || ''}</small> : null}
        </span>
      </div>
      <div className="region-quick-row">
        <span className="region-quick-key">Bangunan terdeteksi</span>
        <span className="region-quick-val">
          {building.segmentation_status === 'PREDICTION_AVAILABLE'
            ? `${num(building.building_area_m2, 0)} m²`
            : 'belum ada segmentasi'}
        </span>
      </div>
      <div className="region-quick-row">
        <span className="region-quick-key">Kerusakan (xBD)</span>
        <span className="region-quick-val">
          {damage.status === 'DAMAGE_PREDICTION_AVAILABLE'
            ? `${num(damage.predicted_pixels)} px · ${num(damage.predicted_area_m2, 1)} m²`
            : 'tidak ada pasangan pre/post'}
        </span>
      </div>
      <div className="region-quick-row">
        <span className="region-quick-key">Prediksi vs Data Real</span>
        <span className="region-quick-val">
          {pairs > 0
            ? `MAE ${num(mae, 2)} ${unit} · ${num(pairs)} pasangan`
            : 'tidak ada Data Real'}
        </span>
      </div>
    </div>
  );
}

export function RegionStatusPanel({ adm4, compact = false, source = null }) {
  const fetched = useEvaluation(source ? '' : adm4);
  const data = source ? source.data : fetched.data;
  const error = source ? source.error : fetched.error;
  const loading = source ? Boolean(source.loading) : fetched.loading;
  if (!source && !adm4) {
    return <Empty reason="Pilih desa untuk melihat evaluasi. Tanpa ADM4 tidak ada nilai yang ditampilkan." />;
  }
  if (loading) return <Empty reason={`Memuat evaluasi ${adm4 || 'desa'}...`} />;
  if (error) return <Empty reason={`Evaluasi gagal dimuat: ${error}`} />;
  if (!data) return <Empty reason={`Tidak ada evaluasi untuk ${adm4 || 'desa ini'}.`} />;

  const identity = data.identity || {};
  const name = identity.desa || '';
  const location = [identity.kecamatan, identity.kabupaten, identity.provinsi].filter(Boolean);
  const building = data.building || {};
  const buildingView = building.segmentation_status === 'PREDICTION_AVAILABLE'
    ? ((building.building_pixels || 0) > 0 ? 'BUILDING_AVAILABLE' : 'BUILDING_EMPTY')
    : 'BUILDING_UNAVAILABLE';
  const statuses = [
    ['Bangunan', buildingView],
    ['Kerusakan (xBD)', data.badges.damage || data.badges.cnn],
    ['DNN', data.badges.dnn],
    ['SADD', data.badges.sadd],
  ];
  return (
    <div className="region-eval-root">
      <header className="region-identity">
        <h2 className="region-name">{name || data.admin_code}</h2>
        <div className="region-code-line">
          <span className="region-label">ADM4</span>
          <span className="region-code">{data.admin_code}</span>
        </div>
        {location.length > 0 && <div className="region-location">{location.join(' · ')}</div>}
      </header>
      <ul className="region-status-grid">
        {statuses.map(([label, status]) => (
          <li className={`region-status-item ${tone(status)}`} key={label}>
            <span className="region-status-label">{label}</span>
            <span className="region-status-text">{staleText(status)}</span>
          </li>
        ))}
      </ul>
      {compact ? (
        <RegionQuickSummary data={data} />
      ) : (
        <>
          <BuildingPanel building={data.building} />
          <SegmentationCaveats building={data.building} />
          <DamagePanel damage={data.damage} />
          <SatelliteEvidencePanel evidence={data.satellite_evidence} />
          <LegacyModelPanel cnn={data.cnn} />
          <DnnPanel dnn={data.dnn} />
          <SaddPanel sadd={data.sadd} />
          <div className="region-note">MCDA dipisahkan dari evaluasi ini: {data.mcda?.note}</div>
        </>
      )}
    </div>
  );
}

export default function RegionEvaluation({ initialCode }) {
  const [code, setCode] = useState(initialCode || '');
  // Sync to a new selection without an effect: React allows adjusting state
  // during render when it depends on a prop that changed.
  const [seed, setSeed] = useState(initialCode || '');
  if (initialCode !== seed) {
    setSeed(initialCode);
    if (initialCode) setCode(initialCode);
  }
  return (
    <div className="panel-box">
      <div className="panel-header-row">
        <div>
          <span className="panel-box-title" style={{ fontSize: '13px' }}>Audit Model · Evaluasi Per Daerah</span>
          <div style={{ fontSize: '11px', color: 'var(--ts)', marginTop: 2 }}>
            Setiap ADM4 memiliki status CNN, DNN dan SADD. Metrik hanya dihitung bila referensi tersedia.
          </div>
        </div>
        <label className="region-select">
          <span>ADM4</span>
          <input
            type="search"
            value={code}
            onChange={(e) => setCode(e.target.value.trim().toUpperCase())}
            placeholder="Masukkan kode ADM4"
            aria-label="Kode ADM4"
          />
        </label>
      </div>
      <RegionStatusPanel adm4={code} />
    </div>
  );
}
