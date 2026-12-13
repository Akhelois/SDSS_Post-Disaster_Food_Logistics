import React from 'react';
import { TbSearch } from 'react-icons/tb';
import '../styles/LeftSidebar.css';

export default function LeftSidebar({
  searchQuery,
  setSearchQuery,
  sortedZones,
  selectedZone,
  onSelectZone,
  formatDate,
  formatInt,
}) {
  return (
    <>
      <div className="search-wrap">
        <div className="search-input-box">
          <TbSearch className="search-icon" />
          <input
            type="text"
            placeholder="Cari desa, kecamatan, atau bencana..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </div>
      </div>

      <div className="zone-dispatch-list">
        {sortedZones.length === 0 ? (
          <div className="empty-list-msg">Tidak ada wilayah ditemukan.</div>
        ) : (
          sortedZones.map((z, idx) => {
            const pLabel = (z.priority_label || 'Waspada').toLowerCase();
            const isSelected = selectedZone && selectedZone.desa === z.desa;
            return (
              <div
                key={`${z.adm4_code || z.desa}-${idx}`}
                className={`zone-dispatch-card p-${pLabel} ${isSelected ? 'selected' : ''}`}
                onClick={() => onSelectZone(z)}
              >
                <div className="z-card-top">
                  <span className="z-card-desa">{z.desa || 'Wilayah Teridentifikasi'}</span>
                  <span className={`cat-badge ${pLabel}`}>{z.priority_label}</span>
                </div>
                <div className="z-card-adm">
                  {[
                    z.kecamatan ? `Kec. ${z.kecamatan}` : '',
                    z.kabupaten || '',
                    z.provinsi || z.province || '',
                  ]
                    .filter(Boolean)
                    .join(', ')}
                </div>
                <div className="z-card-meta-row">
                  <span className="z-card-disaster">{z.disaster_type || 'Bencana Alam'}</span>
                  <span className="z-card-time">{z.event_date ? formatDate(z.event_date) : 'Baru saja'}</span>
                </div>
                <div className="z-card-bottom">
                  <span className="z-card-kk">
                    <strong>{z.count}</strong> KK Rusak ·{' '}
                    <strong>{z.population ? formatInt(z.population) : '—'}</strong> Jiwa
                  </span>
                  <span className="z-card-action">Rincian →</span>
                </div>
              </div>
            );
          })
        )}
      </div>
    </>
  );
}
