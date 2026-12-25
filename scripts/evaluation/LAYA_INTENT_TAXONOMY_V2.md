# Taxonomy Intent AGM Assistant — v2 (Provisional)

## Tujuan
Memisahkan domain, tujuan bisnis pelanggan, dan sinyal percakapan. Ketiganya tidak boleh dipaksa menjadi satu kelas eksklusif karena dapat muncul bersamaan.

## Lapisan A — domain
- `agm_related`: pertanyaan/permintaan yang jelas berkaitan dengan katalog, produk, layanan, atau operasional Toko AGM 2.
- `out_of_scope`: permintaan yang jelas tidak berhubungan dengan layanan AGM.
- `unclear_domain`: ujaran terlalu pendek/bergantung pada konteks yang hilang sehingga belum dapat dipastikan berkaitan dengan AGM.

## Lapisan B — business intent
- `product_search`: mencari/menampilkan/melihat pilihan produk atau kategori.
- `product_detail`: menanyakan atribut, bahan, ukuran, model, fungsi, konstruksi, kegunaan, atau kecocokan suatu produk. Jawaban detail spesifik harus bersumber dari katalog/data atau dikonfirmasi staf/teknisi.
- `price_stock`: menanyakan harga, diskon, stok, ketersediaan, atau status ready.
- `recommendation`: meminta saran/pilihan berdasarkan kebutuhan, ruang, penggunaan, atau preferensi. Bukan otomatis custom order.
- `custom_order`: meminta pembuatan/perubahan ukuran, bentuk, desain, jumlah sekat/pintu/laci, atau konfigurasi khusus.
- `store_info`: alamat, nama toko, jam buka, lokasi, dan informasi/kontak toko.
- `delivery`: pengiriman, area layanan, biaya, armada, atau penjadwalan pengantaran.
- `none`: belum ada tujuan bisnis yang cukup jelas, greeting murni, atau permintaan human-only.

## Lapisan C — conversation signals (multi-label)
- `is_greeting`: ada sapaan pembuka. Tidak boleh menggantikan business intent yang juga hadir.
- `requests_human`: pengguna meminta berbicara/dihubungkan/dialihkan kepada admin, CS, staf, atau teknisi. Ini signal/action, bukan business intent eksklusif.
- `needs_clarification`: informasi penting belum cukup untuk menjawab/menjalankan intent dengan aman.

## Konteks percakapan
`requires_context=true` berarti ujaran bergantung pada referen/riwayat sebelumnya. `context_status=missing_required_context` berarti contoh v1 tidak menyediakan riwayat tersebut. Baris demikian tidak boleh dinilai sebagai kesalahan classifier yang memahami konteks; masukkan ke evaluasi multi-turn setelah konteks nyata/tervalidasi tersedia.

## Aturan kehati-hatian
1. Jangan menyamakan `recommendation` dengan `custom_order`.
2. `store_info` menjawab cara menghubungi toko; `requests_human` menyatakan pengguna meminta keterlibatan manusia. Keduanya boleh aktif bersamaan.
3. `delivery` hanya untuk pengiriman. Permintaan menghubungi CS bukan delivery.
4. `product_search` mencari pilihan; `product_detail` menanyakan karakteristik/atribut produk.
5. `price_stock` mencakup harga dan ketersediaan, termasuk bahasa informal seperti “ready”.
6. `unclear_domain` bukan sinonim `out_of_scope`.
7. Harga final, stok real-time, diskon, ukuran/teknis custom, jadwal, dan pengiriman tetap harus tunduk pada data aktual serta konfirmasi petugas yang berwenang.

## Status label
Semua label v2 yang diturunkan dari v1 masih `PROVISIONAL_REQUIRES_HUMAN_REVIEW`. Pemetaan ini adalah revisi semantik untuk menghilangkan kelas `clarification` dan `human_handoff` sebagai kelas utama, bukan validasi final oleh evaluator/CS.

## Batas dataset v2
Dataset ini masih berasal dari pertanyaan satu giliran v1. Kolom context sengaja dikosongkan; contoh yang memerlukannya ditandai. Jangan mengklaim v2 sebagai held-out test atau evaluasi multi-turn.
