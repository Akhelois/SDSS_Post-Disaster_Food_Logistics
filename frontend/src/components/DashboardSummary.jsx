import React from 'react';
import { TbUsers, TbAlertTriangle, TbPackage } from 'react-icons/tb';

export default function DashboardSummary({
  populationBreakdown,
  totalKK,
  avgKkSize,
  highPriorityCount,
  medPriorityCount,
  lowPriorityCount,
  totalBeras,
  totalAir,
  totalMie,
  formatInt,
}) {
  const noteText = `Catatan konsistensi sumber: * = estimasi KK × ${avgKkSize} jiwa dari jumlah KK terdampak; bukan data WorldPop. WorldPop hanya ditampilkan untuk desa yang nilainya tercatat di cache WorldPop. Populasi tidak tersedia ditampilkan apa adanya, bukan nol.`;

  return (
    <div className="command-telemetry-bar" style={{ paddingBottom: '4px' }}>
      <div className="telemetry-grid">
        <div className="telemetry-cell cell-red">
          <div className="telemetry-head">
            <span className="telemetry-tag">POPULASI TERDAMPAK</span>
            <TbUsers className="telemetry-icon" />
          </div>
          <div className="telemetry-metric-wrap">
            <span className="telemetry-val">
              {populationBreakdown.count > 0 ? formatInt(populationBreakdown.measured + populationBreakdown.estimate) : '—'}
            </span>
            <span className="telemetry-unit">{populationBreakdown.count > 0 ? 'Jiwa*' : 'Data tidak tersedia'}</span>
          </div>
          <div className="telemetry-foot">
            <span className="telemetry-foot-label">{formatInt(totalKK)} KK Terdampak · Estimasi KK × {avgKkSize} jiwa (bukan WorldPop)</span>
          </div>
        </div>

        <div className="telemetry-cell cell-amber">
          <div className="telemetry-head">
            <span className="telemetry-tag">AMBANG KRITIS</span>
            <TbAlertTriangle className="telemetry-icon" />
          </div>
          <div className="telemetry-metric-wrap">
            <span className="telemetry-val">{highPriorityCount}</span>
            <span className="telemetry-unit">Desa Kritis</span>
          </div>
          <div className="telemetry-foot">
            <span className="telemetry-foot-label">{medPriorityCount} Siaga · {lowPriorityCount} Waspada</span>
          </div>
        </div>

        <div className="telemetry-cell cell-green">
          <div className="telemetry-head">
            <span className="telemetry-tag">STANDARISASI PANGAN SPHERE</span>
            <TbPackage className="telemetry-icon" />
          </div>
          <div className="telemetry-metric-wrap">
            <span className="telemetry-val">{formatInt(totalBeras)}</span>
            <span className="telemetry-unit">Kg Beras</span>
          </div>
          <div className="telemetry-foot">
            <span className="telemetry-foot-label">{formatInt(totalAir)} L Air · {formatInt(totalMie)} Mie</span>
          </div>
        </div>
      </div>

      <div
        className="telemetry-foot"
        title={noteText}
        style={{
          padding: '3px 14px 0',
          borderTop: '1px solid var(--bord)',
          marginTop: '4px',
        }}
      >
        <span
          className="telemetry-foot-label"
          style={{
            whiteSpace: 'nowrap',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: 'block',
            maxWidth: '100%',
            fontSize: '10px',
          }}
        >
          {noteText}
        </span>
      </div>
    </div>
  );
}
