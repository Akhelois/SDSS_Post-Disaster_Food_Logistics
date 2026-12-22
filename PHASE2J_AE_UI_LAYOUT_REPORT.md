# Phase 2J-AE — Final UI Layout & Readability Correction

Tanggal: 2026-12-17
Lingkup: `RegionEvaluation.jsx` + CSS panel evaluasi. Model, data, DNN, SADD, dan MCDA tidak disentuh.

## 1. Masalah Tampilan Sebelum Perbaikan

Diukur pada Chromium nyata (1440/1024/768 px) dengan `getBoundingClientRect()` dan computed style.

| # | Masalah | Bukti pengukuran sebelum |
|---|---|---|
| 1 | Nama desa, kode ADM4, dan lokasi menempel: kode dan lokasi berada dalam satu baris `region-identity-meta` tanpa baris terpisah. | `identity-meta` memuat `ID8106010010Huamual Belakang · Seram Bagian Barat · Maluku` dalam satu flex row (gap 4px 8px). |
| 2 | Judul panel status (`ResNet50-UNet`, `DNN`, `SADD`) adalah label uppercase kecil yang langsung diikuti teks status tanpa jarak vertikal yang jelas. | `.region-status-item` gap 2px, label 8.5px ditempel ke nilai 10px. |
| 3 | Bagian yang punya badge memiliki jarak heading→isi 30.8px sedangkan bagian tanpa badge 8px — tidak konsisten. | `sections: [..., [8, false], [30.8, true], ...]` |
| 4 | Judul bagian memakai `<span>` dengan `font-size: 8.5px` (lebih kecil dari isi 10–10.5px), sehingga judul dan isi nyaris sama ukuran dan menyatu. | `heading_fs=10px` vs body 10.5px, tanpa batas visual antar bagian. |
| 5 | `region-kv` memakai grid `max-content / 1fr` dua kolom; label dan nilai tampil sebaris sehingga padat. | `kvcols: '268.797px 268.797px ...'` (label+value satu baris). |
| 6 | Tabel scene tidak ber-scroll horizontal sendiri (`overflow-y` saja); scene ID panjang memaksa lebar tabel. | `.region-table-scroll { overflow-y: auto }` |
| 7 | Header tabel tidak sticky saat konten digulir. | `th position: static` |
| 8 | Mode compact sidebar tetap merender tabel scene (tinggi 306px) di sidebar 320px. | `sidebar section 2 h=306` |
| 9 | Identitas ganda di CSS: dua definisi `.region-code-line`, kelas `.region-identity-meta`/`.region-badge-row`/`.region-meta`/`.region-meta-line`/`audit-group-badge` tak terpakai. | grep CSS/JSX |

## 2. File yang Diubah

| File | Perubahan |
|---|---|
| `frontend/src/components/RegionEvaluation.jsx` | `Section` mendapat slot `badge` di baris heading; identitas desa jadi tiga baris (`h2` nama, baris `ADM4`, baris lokasi); ringkasan status jadi grid `region-status-grid`; mode compact hanya metadata, tabel scene hanya di Detail Penuh. |
| `frontend/src/styles/App.css` | Tipografi identitas, section header, KV grid responsif, tone status, tabel sticky + scroll, pembersihan kelas mati. |

## 3. Perubahan JSX

```jsx
<header className="region-identity">
  <h2 className="region-name">{name}</h2>
  <div className="region-code-line"><span className="region-label">ADM4</span><span className="region-code">{code}</span></div>
  <div className="region-location">{kecamatan} · {kabupaten} · {provinsi}</div>
</header>
<ul className="region-status-grid">
  <li className="region-status-item danger"><span className="region-status-label">ResNet50-UNet</span><span className="region-status-text">Model tidak valid (input-invariant)</span></li>
  …
</ul>
```

`Section` sekarang: `<h3>{title}</h3>` + `<div className="audit-group-header-right">{right}{badge}</div>` + isi. Badge berada di baris judul, sehingga semua bagian punya jarak heading→isi yang sama.

## 4. Perubahan CSS

| Hal | Sebelum | Sesudah |
|---|---|---|
| Judul desa | 15px/700 line-height 1.25 | 15px/700 line-height 1.3, margin 0 |
| Jarak nama→ADM4→lokasi | satu flex row | 3 baris bertumpuk, `gap: 4px` (terukur 4px & 4px) |
| Header bagian | `span` 8.5px, tanpa border | `<h3>` 10px/700 uppercase, `padding-top: 10px`, `border-top: 1px` |
| Jarak heading→isi | 8px atau 30.8px | **6px** seragam di semua bagian |
| KV | 2 kolom `max-content / 1fr` | `repeat(auto-fit, minmax(130px, 1fr))`, `dt` 8.5px uppercase muted, `dd` 10.5px/600 |
| Badge status ringkas | `.region-ref-status` biru/amber generik | `.region-status-item.ok/warn/danger/info` dengan border-left 3px semantik |
| Tabel | `overflow-y: auto` | `overflow: auto` + `overscroll-behavior: contain`, header `position: sticky` |
| Sel scene | 9.5px, max-width 210px | 9px, max-width 200px, `word-break: break-word` |
| Catatan | 9.5px/1.5 | 10px/1.55 |
| Kelas mati | `.region-meta`, `.region-meta-line`, `.region-badge-row`, `.region-identity-meta`, `.audit-group-badge`, `.region-code-line` ganda | dihapus |

Kontras tone tetap AA: `#064E3B`/`#ECFDF5` 9.23, `#B45309`/`#FFFBEB` 8.75, `#881337`/`#FFF1F2` 8.71, `#334155`/`#F8FAFC` 10.35.

## 5. Hasil Pengukuran DOM

Chromium 1.66, halaman harness yang memuat `RegionEvaluation` + `RegionStatusPanel compact` dengan payload API nyata. 4 desa × 2 tampilan × 3 viewport = 24 pengukuran.

| Ukuran | Hasil (seluruh 24) |
|---|---|
| Jarak nama→ADM4→lokasi | `[4, 4]` px |
| Jarak heading→isi per bagian | `6` px di keenam bagian |
| Ukuran judul bagian | `10px` (isi 10.5px) |
| Badge di baris judul | `badge: false` pada semua entri (badge sudah inline, bukan blok terpisah) |
| Elemen bertumpuk | `overlap: []` |
| Overflow halaman | `docSw == docCw` di 1440, 1024, 768 |
| Overflow panel | `rootSw == rootCw` di setiap kasus |
| Tabel di Detail Penuh | `cw 1358 / sw 1358` — tidak ada scroll horizontal tak perlu |
| Tabel di sidebar | `cw 301 / sw 321–361` — scroll horizontal **di dalam** kontainer tabel saja, `rightMost 328 < pageRight` |
| Data desa lama tertinggal | `stale: []` untuk semua 4 desa |

Lebar kartu status: 449px (3 kolom) di 1440px; 269px di 1024px; 149px (2 kolom) di sidebar 303px — grid responsif, tidak memaksa satu baris.

## 6. Hasil Pengujian Desktop dan Layar Sempit

| Viewport | Detail Penuh | Sidebar compact |
|---|---|---|
| 1440×900 | 6 bagian, KV 3–6 kolom, tabel scene penuh | 2 kolom, tabel scene tidak dirender |
| 1024×760 | 6 bagian, KV 3–5 kolom, tanpa overflow | 2 kolom |
| 768×900 | 6 bagian, KV 3–5 kolom, tanpa overflow | 2 kolom |

Compact: `2 · Citra dan Scene` turun dari 306px menjadi 166px (satu catatan scene, bukan tabel). Detail Penuh tetap lengkap dengan tabel.

## 7. Regression Test dan Build

```
python -m pytest tests/test_phase2am_integration.py tests/test_phase2o_semantic_integrity.py \
  tests/test_phase2y_dynamic_allocation.py tests/test_phase2af_fallback.py \
  tests/test_phase2a_sadd_empty_state.py tests/test_phase2u_sadd_dynamic.py -q
→ 76 passed, 229 warnings in 42.16s
```

```
npx eslint src/components/RegionEvaluation.jsx   → 0 problem
cd frontend && npm run build → ✓ 770 modules transformed, built in 844ms
```

## 8. Konfirmasi Tidak Ada Perubahan Data/Model

Probe ulang `evaluate_region` untuk empat desa (tidak ada penulisan ke data):

| ADM4 | Desa | `badges.cnn == cnn.status` | `pixel_count` | `predicted_area` | `metrics` |
|---|---|---|---|---|---|
| ID8106010010 | Waesala | true | null | null | null |
| ID3671042002 | Gebang Raya | true | null | null | null |
| ID7205080031 | Loli Saluran | true | 261240 | null | null |
| ID7205080013 | Loli Oge | true | 65536 | null | non-null |

- Model, bobot, preprocessing, threshold, artefak, dan hasil audit tidak diubah.
- `backend/output/*` bersih (`git status` kosong); server pengukuran memakai router read-only di port 8001 dan tidak pernah memuat scheduler.
- DNN dan SADD: hanya dibungkus `KV`/header; nilai, tabel, dan label sumber tidak berubah.
- MCDA tidak disentuh.
