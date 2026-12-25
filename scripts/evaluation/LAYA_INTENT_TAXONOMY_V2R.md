# Taxonomy Intent AGM Assistant — v2r (Provisional)

## Tujuan
Memisahkan domain, tujuan bisnis pelanggan, dan sinyal percakapan. Domain dan business intent menggambarkan isi ujaran; conversation signals dapat hadir bersamaan.

## Lapisan A — domain
- `agm_related`: ujaran yang isi/topiknya jelas berkaitan dengan katalog, produk, layanan, atau operasional Toko AGM 2.
- `out_of_scope`: permintaan yang jelas tidak berhubungan dengan layanan AGM.
- `unclear_domain`: belum ada topik bisnis yang dapat ditentukan dari ujaran saja, atau referennya membutuhkan konteks yang belum tersedia. Sapaan murni termasuk di sini karena belum menyatakan topik bisnis; ini bukan berarti sapaan adalah permintaan di luar cakupan.

## Lapisan B — business intent
- `product_search`: mencari/menampilkan/melihat pilihan produk atau kategori.
- `product_detail`: menanyakan atribut, bahan, ukuran, model, fungsi, konstruksi, kegunaan, atau kecocokan produk.
- `price_stock`: menanyakan harga, diskon, stok, ketersediaan, atau status ready.
- `recommendation`: meminta saran/pilihan berdasarkan kebutuhan, ruang, penggunaan, atau preferensi; bukan otomatis custom order.
- `custom_order`: meminta pembuatan/perubahan ukuran, bentuk, desain, jumlah sekat/pintu/laci, atau konfigurasi khusus.
- `store_info`: alamat, nama toko, jam buka, lokasi, serta informasi/kontak toko.
- `delivery`: pengiriman, area layanan, biaya, armada, atau penjadwalan pengantaran.
- `none`: belum ada tujuan bisnis yang cukup jelas atau ujaran hanya berupa sapaan/permintaan human-only.

## Lapisan C — conversation signals (multi-label)
- `is_greeting`: ada sapaan pembuka. Sinyal ini tidak menggantikan intent bisnis lain yang hadir.
- `requests_human`: pengguna meminta berbicara/dihubungkan/dialihkan kepada admin, CS, staf, atau teknisi. Bukan business intent eksklusif.
- `needs_clarification`: informasi belum cukup untuk menjawab/menjalankan intent dengan aman.

## Konteks percakapan
`requires_context=true` berarti isi ujaran merujuk pada produk, opsi, atau pembicaraan sebelumnya yang tidak ada di contoh ini. `context_status=missing_required_context` berarti riwayat itu belum disediakan. Contoh tersebut jangan dinilai sebagai pemahaman multi-turn sampai fixture konteks disusun dan divalidasi.

## Revisi v2 ke v2r
1. Sapaan murni dipindahkan dari `agm_related` ke `unclear_domain`, sementara `business_intent=none` dan `is_greeting=true` dipertahankan. Alasannya: sapaan tidak mengandung topik bisnis AGM.
2. `LAYA-CLARIFICATION-07` (“Saya tertarik, yang mana ya?”) ditandai `requires_context=true`, karena “yang mana” membutuhkan daftar opsi/rujukan percakapan sebelumnya.

## Aturan kehati-hatian
- Jangan menyamakan `recommendation` dengan `custom_order`.
- `store_info` (meminta informasi/kontak) dan `requests_human` (meminta keterlibatan manusia) dapat aktif bersamaan.
- `delivery` hanya untuk pengiriman; permintaan menghubungi CS bukan delivery.
- `product_search` mencari pilihan; `product_detail` menanyakan karakteristik/atribut produk.
- `price_stock` mencakup harga dan ketersediaan, termasuk istilah informal seperti “ready”.
- `unclear_domain` bukan sinonim `out_of_scope`.
- Harga final, stok real-time, diskon, detail teknis custom, jadwal, dan pengiriman tetap harus tunduk pada data aktual serta konfirmasi petugas berwenang.

## Status
Seluruh label tetap `PROVISIONAL_REQUIRES_HUMAN_REVIEW`. v2r adalah revisi konsistensi internal terhadap aturan taxonomy, bukan validasi final oleh CS/evaluator dan bukan held-out test.
