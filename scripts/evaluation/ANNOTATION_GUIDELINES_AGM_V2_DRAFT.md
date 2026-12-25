# Pedoman Anotasi AGM Assistant
Status: DRAFT - BELUM DISETUJUI
Versi: 1.0
Tujuan: Pedoman review manual dataset Laya v2s

## 1. Tujuan dan unit evaluasi

Pedoman ini digunakan untuk meninjau label domain, business intent,
dan sinyal tambahan pada percakapan AGM Assistant.

Unit anotasi adalah satu pesan pelanggan beserta konteks percakapan
yang memang tersedia untuk pesan tersebut.

Konteks aplikasi:
- Pengguna sedang berinteraksi dengan AGM Assistant milik Toko AGM 2.
- Katalog dan layanan yang dibicarakan adalah milik Toko AGM 2.
- Kata "toko", "produk", "katalog", atau rujukan sejenis dapat merujuk
  pada AGM jika konteks percakapan mendukung interpretasi tersebut.
- Jangan menganggap setiap pesan pasti berkaitan dengan AGM.
- Permintaan yang jelas tidak berhubungan dengan AGM tetap out_of_scope.

Untuk benchmark single-turn, tidak boleh mengarang riwayat percakapan.
Untuk benchmark multi-turn, konteks harus disediakan melalui fixture
percakapan yang eksplisit.

## 2. Label domain

### agm_related

Gunakan jika pesan secara jelas atau berdasarkan konteks aplikasi
membahas produk, katalog, harga, stok, rekomendasi, pesanan custom,
informasi toko, kontak, atau pengiriman Toko AGM 2.

Contoh:
- "Apa nomor WhatsApp toko?"
- "Apakah toko buka hari Minggu?"
- "Mau tanya soal produk."
- "Berapa kisaran harga meja kaca di katalog?"
- "Tolong hubungkan saya dengan orang toko."

Pesan dapat agm_related meskipun tidak menyebut nama AGM secara eksplisit.

### out_of_scope

Gunakan jika pesan jelas meminta informasi atau layanan yang tidak
berhubungan dengan produk maupun layanan AGM.

Contoh:
- "Bantu saya memperbaiki kode Python."
- "Apa ibu kota Thailand?"
- "Tolong buatkan resep nasi goreng."
- "Apa berita sepak bola terbaru?"

Jangan menggunakan out_of_scope hanya karena pelanggan tidak menyebut
nama AGM atau nama produk secara eksplisit.

### unclear_domain

Gunakan jika pesan tidak memberikan petunjuk yang cukup untuk
menentukan topik atau maksudnya, bahkan setelah konteks aplikasi
dan riwayat percakapan yang tersedia diperhitungkan.

Contoh:
- "Saya mau yang bagus." tanpa referen atau kebutuhan sebelumnya.
- "Itu bagaimana ya?" tanpa antecedent.
- Sapaan murni tanpa permintaan bisnis.

Sapaan murni tetap ditandai is_greeting=true dan business_intent=none.

## 3. Business intent

Setiap pesan mendapat satu business intent utama.
Sinyal tambahan tidak menggantikan business intent.

### product_search

Pelanggan ingin mencari, melihat, menampilkan, atau mengetahui
pilihan produk maupun kategori dalam katalog.

Contoh:
- "Tolong tunjukkan koleksi meja rias."
- "Produk rolling door apa yang tersedia?"
- "Ada pilihan meja kaca di toko?"

### product_detail

Pelanggan menanyakan karakteristik atau fakta produk, seperti
bahan, ukuran, model, fungsi, konstruksi, kegunaan, atau kecocokan.

Contoh:
- "Material apa yang digunakan untuk kitchen set?"
- "Kaca yang digunakan bening atau riben?"
- "Apakah kusen aluminium cocok untuk jendela?"

Jawaban teknis harus didasarkan pada data katalog atau informasi
teknis yang telah diverifikasi. Jangan mengarang spesifikasi.

### price_stock

Pelanggan menanyakan harga, kisaran harga, diskon, stok,
ketersediaan, atau status produk ready.

Contoh:
- "Harga kusen aluminium berapa?"
- "Stok rak sepatu masih ada berapa?"
- "Berapa kisaran harga meja kaca di katalog?"

Jika kategori produk sudah diketahui, pencarian katalog dapat
dilakukan sebelum meminta pelanggan memilih item tertentu.

### recommendation

Pelanggan meminta saran atau pemilihan produk berdasarkan kebutuhan,
ruangan, penggunaan, atau preferensi.

Contoh:
- "Saya butuh lemari untuk kamar yang sempit, sarankan yang cocok."
- "Model meja rias apa yang bagus untuk ruangan kecil?"
- "Rekomendasikan partisi untuk membagi ruang kantor."

Pembeda dari product_detail:
- product_detail meminta fakta atau karakteristik produk.
- recommendation meminta saran pilihan berdasarkan kebutuhan.

### custom_order

Pelanggan meminta produk dibuat atau dimodifikasi secara khusus,
misalnya ukuran, bentuk, desain, jumlah pintu, sekat, atau laci.

Contoh:
- "Bisa bikin kitchen set mengikuti bentuk dapur saya?"
- "Bisa buat lemari dengan tambahan laci?"
- "Apakah bisa pesan meja TV sesuai ukuran dinding?"

Pertanyaan tentang kemampuan menerima pesanan custom tetap
termasuk custom_order, meskipun belum menjadi konfirmasi pesanan.

### store_info

Pelanggan menanyakan identitas, alamat, lokasi, jam operasional,
nomor kontak, atau informasi toko.

Contoh:
- "Apa nomor WhatsApp toko?"
- "Toko ini berada di Kabupaten Ketapang?"
- "Apakah toko buka pada hari Minggu?"

Pertanyaan tentang ketersediaan admin untuk dihubungi dapat
diberi store_info sekaligus requests_human=true jika memang
menanyakan kontak atau akses kepada admin.

### delivery

Pelanggan menanyakan pengiriman, area layanan, ongkos kirim,
armada, proses, atau jadwal pengantaran.

Contoh:
- "Pengiriman toko menjangkau daerah mana saja?"
- "Bagaimana proses pengantaran produk kaca?"
- "Apakah pengiriman dilakukan oleh pihak toko?"

### none

Gunakan jika tidak ada business intent spesifik yang dinyatakan.

Contoh:
- Sapaan murni.
- Permintaan berbicara dengan manusia tanpa tujuan bisnis lain.
- Pesan terlalu samar.
- Pesan yang jelas berada di luar lingkup AGM.

none bukan berarti pesan tidak boleh mendapat respons.

## 4. Sinyal tambahan

Ketiga sinyal berikut dapat hidup berdampingan dengan business intent.

### is_greeting

true jika pesan mengandung sapaan atau salam pembuka.

Sapaan yang disertai pertanyaan produk tetap mempunyai business intent.
Contoh: "Selamat pagi, ada lemari kaca?"

Sapaan murni: is_greeting=true dan business_intent=none.

### requests_human

true jika pelanggan secara eksplisit meminta berbicara,
disambungkan, atau dialihkan kepada admin, CS, staf, petugas,
atau teknisi.

Contoh:
- "Saya ingin berbicara langsung dengan admin."
- "Bisa sambungkan saya ke customer service?"
- "Saya ingin berbicara dengan teknisi aluminium."

Menyebut atau meminta nomor WhatsApp toko saja tidak otomatis
berarti requests_human=true.

### needs_clarification

true jika informasi yang tersedia belum cukup untuk menjawab
atau melakukan tindakan secara aman dan perlu bertanya kepada pelanggan.

Contoh:
- "Saya mau yang bagus." tanpa menjelaskan produk atau kebutuhan.
- "Kaca yang digunakan bening atau riben?" jika produk atau
  varian yang dimaksud belum dapat ditentukan.
- "Berapa ukuran produk yang tercantum di katalog?" jika item
  yang dimaksud belum dapat diidentifikasi.

Jangan menandai true hanya karena jawaban membutuhkan pencarian katalog.
Jika kategori sudah jelas dan dapat dicari, lakukan pencarian terlebih dahulu.

## 5. Penanganan permintaan yang tumpang tindih

Gunakan tujuan utama pelanggan sebagai business intent.

- Pertanyaan fakta atau kecocokan produk: product_detail.
- Permintaan saran berdasarkan kebutuhan: recommendation.
- Permintaan membuat atau mengubah produk: custom_order.
- Pertanyaan nomor kontak atau jam buka: store_info.
- Permintaan langsung untuk dihubungkan dengan manusia:
  requests_human=true; business_intent=none jika tidak ada tujuan bisnis
  lain yang dinyatakan.
- Pertanyaan kontak atau ketersediaan admin dapat menjadi
  store_info + requests_human=true.

Jangan memberi dua business intent utama hanya karena satu pesan
memiliki beberapa sinyal.

## 6. Single-turn dan multi-turn

Single-turn:
- Referen dan tujuan dapat dipahami dari pesan serta konteks aplikasi.
- Tidak memerlukan antecedent percakapan yang tidak tersedia.
- Boleh diberi needs_clarification=true jika informasi untuk
  menjawab atau bertindak masih kurang.

Multi-turn:
- Pesan bergantung pada objek atau keputusan di pesan sebelumnya.
- Referen seperti "ini", "itu", "tersebut", "seperti kemarin",
  atau "kalau begitu" harus memiliki antecedent dalam fixture.
- Jangan memasukkan pesan context-dependent ke benchmark single-turn.
- Setiap fixture harus memuat urutan pesan dan label target untuk
  pesan yang dievaluasi.

## 7. Prosedur review manusia

Untuk setiap baris, reviewer memeriksa:
1. Apakah domain sesuai dengan konteks aplikasi dan percakapan?
2. Apakah business intent utama sesuai dengan tujuan pelanggan?
3. Apakah is_greeting benar?
4. Apakah requests_human benar?
5. Apakah needs_clarification benar?
6. Apakah single-turn atau memerlukan fixture multi-turn?
7. Apakah alasan anotasi dapat dijelaskan dengan contoh pesan?

Jika reviewer belum yakin, jangan menyetujui label secara paksa.
Catat alasan dan tandai untuk adjudikasi.

Jangan mengubah status provisional menjadi approved sebelum
review manusia selesai dan keputusan disepakati.

## 8. Kasus yang perlu adjudikasi

Kasus berikut harus mendapat perhatian khusus:
- LAYA-HUMAN_HANDOFF-05:
  tentukan konsistensi store_info + requests_human=true.
- LAYA-PRODUCT_DETAIL-05:
  pertahankan product_detail jika yang ditanyakan adalah kecocokan
  atau fungsi produk, dengan jawaban berbasis data teknis.
- LAYA-PRODUCT_DETAIL-03 dan LAYA-PRODUCT_DETAIL-07:
  periksa kebutuhan klarifikasi ketika varian atau produk spesifik
  belum dapat diketahui.
- LAYA-CLARIFICATION-09:
  topik produk diketahui, tetapi belum ada permintaan spesifik;
  kandidat agm_related + none + needs_clarification=true.
- Pesan handoff generik:
  requests_human=true, intent none jika tidak mengandung tujuan bisnis lain.

## 9. Batasan penggunaan hasil evaluasi

Seluruh label v2s saat ini masih provisional dan membutuhkan review manusia.
Pedoman ini juga masih draft.

Hasil benchmark sebelumnya tidak boleh dianggap sebagai performa final
sebelum:
- label disetujui manusia,
- konteks aplikasi disamakan dengan konteks inferensi,
- fixture multi-turn disiapkan,
- evaluasi mencakup domain AGM, out_of_scope, dan unclear_domain.

Pedoman ini tidak mengubah dataset, evaluator, model, worker,
database, atau konfigurasi deployment.
