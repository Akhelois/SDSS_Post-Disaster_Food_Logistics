# PHASE 2E — `metrics.total_damage` Trace

Tanggal: 2026-12-16
Mode: read-only.

---

## 1. Assignment

`backend/main.py:865`

```python
total_damage = int(len(df_raw))
```

dipakai di:

```python
"metrics": {
    "total_damage": total_damage,   # 12.312
    "total_kk": total_damage,       # 12.312 (identik)
    ...
},
"total_logistics": {
    "beras": total_damage * LOGISTIK_PER_KK['Beras (kg)'],   # dan 4 lainnya
}
```

---

## 2. Trace sumber data

| Langkah | Kode | Nilai |
|---|---|---|
| 1 | `df_raw = load_geodata(OUTPUT_GEOJSON)` | **12.301** |
| 2 | `df_pb = fetch_petabencana_reports(hours=72)` | **11** (saat payload dibentuk) |
| 3 | `df_raw = pd.concat([df_raw, df_pb], ignore_index=True)` | **12.312** |
| 4 | `df_raw = df_raw[df_raw['confidence'] >= 0.2]` | 12.312 (0 dibuang) |
| 5 | `total_damage = int(len(df_raw))` | **12.312** |

**Bukti:** 12.301 + 11 = **12.312** — tepat.

Perintah: `python scratch/p2e_trace.py` dan `scratch/p2e_payload.py`.

---

## 3. Jawaban atas pertanyaan §3

| Pertanyaan | Jawaban |
|---|---|
| Definisi `total_damage`? | `len(df_raw)` — jumlah **baris mentah** setelah concat & filter confidence |
| Dihitung dari `len(df_raw)`, `sum(count)`, atau lain? | `len(df_raw)` |
| Sebelum atau sesudah spatial join? | **Sebelum** join spasial. `df_raw` pada titik ini belum di-sjoin |
| Ada append/penggabungan? | **Ya** — PetaBencana live ditambahkan ke GeoJSON |
| Ada nilai dihitung >1 kali? | Tidak; `len()` menghitung baris unik DataFrame |
| Ada data dari cache/sumber lain? | **Ya** — `app._pb_cache` (TTL 120 s) menyimpan PetaBencana live |
| Apakah 12.312 benar-benar dari snapshot 12.301? | **Tidak persis** — berasal dari 12.301 + 11 record PB live |

---

## 4. Konsekuensi

| Aspek | Implikasi |
|---|---|
| `total_damage` | menghitung **baris**, termasuk PB live; bukan jumlah zona, bukan `sum(count)` |
| `total_kk` | **sama persis** dengan `total_damage` — meski namanya "KK", ia bukan jumlah KK |
| `total_logistics` | 5 komoditas dikalikan `total_damage` → **bukan** alokasi berbasis kebutuhan SADD |
| Determinisme | `total_damage` **berubah** antar pemanggilan karena PB live |

### 4.1 Temuan semantik penting

`total_kk = total_damage` berarti **jumlah baris laporan** disajikan sebagai **KK**.
Label "KK" pada `total_kk` tidak didukung oleh data:

- Tidak ada kolom KK per baris.
- Tidak ada konversi baris → KK.
- Nilainya sama dengan `total_damage`.

Ini **bukan** bug yang saya perbaiki (dilarang), tetapi harus dicatat sebagai
**label tidak akurat** yang berpotensi disalahartikan sebagai jumlah KK terdampak.

---

## 5. Rekomendasi (belum diterapkan)

1. Ganti nama `total_kk` menjadi `total_source_records` atau hapus, agar tidak menyiratkan
   jumlah KK.
2. Dokumentasikan bahwa `total_damage` = baris sumber (GeoJSON + PB live), bukan kerusakan.
3. Jika `total_logistics` dipakai untuk alokasi, dasarkan pada katalog SADD — bukan
   `total_damage × konstanta`.
4. Pertimbangkan membekukan jumlah PB live per snapshot agar angka reproducible.

---

## 6. Temuan belum terverifikasi

| Pertanyaan | Status |
|---|---|
| Apakah frontend memakai `total_kk` untuk keputusan | **perlu peninjauan UI** (tidak diubah fase ini) |
| Berapa PB live "kanonik" | **TIDAK ADA** — API dinamis |
