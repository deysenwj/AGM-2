# SKEMA SEMPURNA PRE-FLIGHT & EKSEKUSI BUILD AKHIR KE VPS (AGM-2)

Dokumen ini adalah cetak biru operasional end-to-end yang menjamin keamanan data, isolasi lingkungan, dan keberhasilan deployment AGM-2 ke VPS tanpa risiko merusak data produksi atau staging.

---

## 1. PRINSIP UTAMA & BATASAN KESELAMATAN (GUARDRAILS)
1. **Zero Production Risk**: Tidak ada interaksi tulis, migrasi, atau perubahan skema pada Supabase Production (`raizwhqfiowyzbhiwbnq`) maupun Staging (`cbxtjbddztvaqzkrdnwp`).
2. **Environment Separation**: Lingkungan lokal menggunakan Supabase Local / Development, sedangkan VPS menggunakan konfigurasi environment produksi yang terisolasi.
3. **Rollback Ready**: Setiap file konfigurasi dan skrip memiliki backup otomatis (`.bak` dengan permission `600`).
4. **Step-by-Step Gate**: Setiap tahapan memiliki kriteria kelulusan (*Pass Criteria*) sebelum lanjut ke tahap berikutnya.

---

## 2. ARSITEKTUR ALUR DEPLOYMENT VPS
```mermaid
flowchart TD
    A[Phase 1: Local Pre-Flight & Contract Verification] --> B[Phase 2: Controlled Local Worker Dry Run]
    B --> C[Phase 3: VPS Connection & Tunnel Audit via SSH]
    C --> D[Phase 4: Remote Build & Artifact Packaging]
    D --> E[Phase 5: Controlled Production Promotion & Health Check]
```

---

## 3. TAHAPAN EKSEKUSI DETAIL

### PHASE 1 — LOCAL PRE-FLIGHT & CONTRACT VERIFICATION
*Tujuan*: Memastikan seluruh unit test, contract test, dan build aset lokal bersih dari error.
- **Langkah 1.1**: Jalankan seluruh unit & contract test lokal (`worker-routing-contract`, `ai-jobs-diagnostics`, `job-status-ui-contract`).
  - *Pass Criteria*: 100% `PASS`.
- **Langkah 1.2**: Jalankan TypeScript build & Vite production bundle.
  - *Pass Criteria*: `dist/` ter-generate tanpa error kompilasi.

### PHASE 2 — CONTROLLED LOCAL WORKER DRY RUN
*Tujuan*: Membuktikan bahwa worker lokal dapat melakukan `claim_ai_job(p_worker_target := 'local')`, memproses state desain custom, dan menyelesaikan job dengan benar tanpa mencemari data lain.
- **Langkah 2.1**: Buat 1 job uji `ai_jobs` dengan `worker_target = 'local'` di database lokal.
- **Langkah 2.2**: Jalankan worker secara manual selama 1 siklus eksekusi (`python ai_worker.py --once`).
- **Langkah 2.3**: Verifikasi hasil inferensi, pembaruan `json_design_state`, dan status job menjadi `completed`.
  - *Pass Criteria*: Job sukses diproses, state desain konsisten (Uji 1, 2, 3 tervalidasi).

### PHASE 3 — VPS CONNECTION & TUNNEL AUDIT
*Tujuan*: Memastikan koneksi SSH dan port forwarding ke VPS (`103.119.237.122`) stabil dan aman.
- **Langkah 3.1**: Verifikasi koneksi SSH dan port forwarding (`ssh -L 13000:127.0.0.1:3000 -p 20155 root@103.119.237.122`).
- **Langkah 3.2**: Periksa status Docker, container Hermes, dan ketersediaan resource di VPS tanpa mengubah file konfigurasi production secara asal.
  - *Pass Criteria*: Koneksi SSH stabil dan layanan container VPS sehat.

### PHASE 4 — REMOTE BUILD & ARTIFACT PACKAGING
*Tujuan*: Membangun artefak aplikasi di VPS atau melalui skrip build terpusat yang aman.
- **Langkah 4.1**: Lakukan sinkronisasi file kode sumber yang telah diperbarui (termasuk perbaikan parser `ai_worker.py` dan `AIChatWidget.tsx`).
- **Langkah 4.2**: Jalankan build Docker container worker dan web frontend di VPS.
  - *Pass Criteria*: Image berhasil di-build tanpa warning kritis.

### PHASE 5 — CONTROLLED PRODUCTION PROMOTION & HEALTH CHECK
*Tujuan*: Mengaktifkan layanan baru di VPS dan memvalidasi kesehatan sistem secara menyeluruh.
- **Langkah 5.1**: Restart container worker & web service di VPS secara berurutan.
- **Langkah 5.2**: Pantau log real-time (`docker logs -f ...`) selama 5 menit pertama untuk mendeteksi error atau kegagalan koneksi.
- **Langkah 5.3**: Lakukan smoke test HTTP endpoint `/health` atau `/api/ai/chat` melalui jalur aman.
  - *Pass Criteria*: Layanan stabil, tidak ada error berulang, dan sistem berjalan normal.

---

## 4. CHECKLIST PERSETUJUAN (SIGN-OFF)
Silakan tinjau skema di atas. Berikan konfirmasi untuk memulai **PHASE 1 & 2** (Verifikasi lokal & Dry Run terkontrol) sebelum kita menyentuh VPS.
