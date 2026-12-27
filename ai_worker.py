import os
import io
from datetime import datetime, timezone, timedelta
import json
import time
import signal
import re
import urllib.request
import urllib.error
import csv
from decimal import Decimal, InvalidOperation
import pypdf
import docx
import openpyxl
from supabase import create_client, Client
from dotenv import load_dotenv

# Load only an explicitly requested env file; container deployments inject env directly.
_worker_env_file = os.environ.get("AGM_WORKER_ENV_FILE")
if _worker_env_file:
    load_dotenv(dotenv_path=_worker_env_file, override=True)

SUPABASE_URL: str = os.environ.get("SUPABASE_URL")
SUPABASE_WORKER_KEY: str = os.environ.get("SUPABASE_WORKER_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
WORKER_TARGET: str = os.environ.get("WORKER_TARGET", "vps").strip().lower()
if WORKER_TARGET not in {"local", "vps"}:
    raise RuntimeError("WORKER_TARGET must be local or vps")

if not SUPABASE_URL or not SUPABASE_WORKER_KEY:
    print("Error: SUPABASE_URL or SUPABASE_WORKER_KEY environment variables are not set in .env.worker")
    exit(1)

supabase: Client = create_client(SUPABASE_URL, SUPABASE_WORKER_KEY)

# Optional Laya classifier. Hermes remains the primary response LLM.
LAYA_CLASSIFIER_URL = os.environ.get("LAYA_CLASSIFIER_URL", "").strip().rstrip("/")

try:
    LAYA_TIMEOUT_SECONDS = float(os.environ.get("LAYA_TIMEOUT_SECONDS", "3.0"))
except (TypeError, ValueError):
    LAYA_TIMEOUT_SECONDS = 3.0

if not 0.5 <= LAYA_TIMEOUT_SECONDS <= 5.0:
    LAYA_TIMEOUT_SECONDS = 3.0


def _laya_score(value):
    """Accept only finite-looking confidence values in the [0, 1] range."""
    if isinstance(value, bool):
        return None
    try:
        score = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if score < 0.0 or score > 1.0:
        return None
    return score


def request_laya_classification(user_prompt: str):
    """Call the local Laya sidecar. Failure must never block Hermes."""
    if not LAYA_CLASSIFIER_URL or not isinstance(user_prompt, str) or not user_prompt.strip():
        return None

    payload = json.dumps(
        {"message": user_prompt.strip()},
        ensure_ascii=False,
    ).encode("utf-8")

    request = urllib.request.Request(
        f"{LAYA_CLASSIFIER_URL}/classify",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=LAYA_TIMEOUT_SECONDS,
        ) as response:
            if response.status != 200:
                print(
                    f"[AGM Laya] unavailable http_status={response.status}",
                    flush=True,
                )
                return None
            raw_body = response.read(65537)

        if len(raw_body) > 65536:
            print("[AGM Laya] unavailable response_too_large", flush=True)
            return None

        result = json.loads(raw_body.decode("utf-8"))

    except urllib.error.HTTPError as exc:
        print(
            f"[AGM Laya] unavailable http_status={exc.code}",
            flush=True,
        )
        return None
    except Exception as exc:
        print(
            f"[AGM Laya] unavailable error_type={type(exc).__name__}",
            flush=True,
        )
        return None

    if (
        not isinstance(result, dict)
        or result.get("status") != "ok"
        or not isinstance(result.get("fields"), dict)
    ):
        print("[AGM Laya] unavailable invalid_response", flush=True)
        return None

    return result


def build_laya_advisory_context(user_prompt: str) -> str:
    """Convert only sufficiently confident Laya signals into Hermes context.

    The thresholds are conservative integration guards, not claims of
    statistically calibrated confidence. Laya never supplies catalog facts.
    """
    result = request_laya_classification(user_prompt)
    if not result:
        return ""

    fields = result.get("fields", {})
    intent_field = fields.get("business_intent", {})
    lines = []
    applied = []

    intent_thresholds = {
        "product_search": 0.65,
        "product_detail": 0.85,
        "price_stock": 0.85,
        "recommendation": 0.85,
        "custom_order": 0.85,
        "store_info": 0.85,
        "delivery": 0.85,
    }

    if isinstance(intent_field, dict) and intent_field.get("valid") is True:
        intent = intent_field.get("prediction")
        confidence = _laya_score(intent_field.get("confidence"))
        threshold = intent_thresholds.get(intent)

        if (
            threshold is not None
            and confidence is not None
            and confidence >= threshold
        ):
            lines.append(
                f"- Dugaan intent bisnis: {intent} "
                f"(confidence model: {confidence:.3f})."
            )
            applied.append(f"intent:{intent}")

    human_field = fields.get("requests_human", {})
    if isinstance(human_field, dict) and human_field.get("valid") is True:
        probability = _laya_score(human_field.get("probability_true"))
        confidence = _laya_score(human_field.get("confidence"))

        if (
            human_field.get("prediction") is True
            and probability is not None
            and probability >= 0.80
            and confidence is not None
            and confidence >= 0.80
        ):
            lines.append(
                "- Sinyal kuat: pelanggan kemungkinan meminta "
                "berbicara dengan admin atau CS manusia."
            )
            applied.append("requests_human")

    model = str(result.get("model", "unknown"))
    raw_latency = result.get("latency_ms")
    try:
        latency = float(raw_latency)
        if isinstance(raw_latency, bool) or not 0 <= latency < 120000:
            latency = None
        else:
            latency = round(latency, 2)
    except (TypeError, ValueError, OverflowError):
        latency = None

    if not lines:
        print(
            f"[AGM Laya] advisory=none model={model} "
            f"latency_ms={latency}",
            flush=True,
        )
        return ""

    print(
        f"[AGM Laya] advisory={','.join(applied)} "
        f"model={model} latency_ms={latency}",
        flush=True,
    )

    return (
        "[KLASIFIKASI LAYA - SINYAL ADVISORY]\n"
        + "\n".join(lines)
        + "\nGunakan sinyal ini hanya untuk memahami maksud pelanggan. "
        "Sinyal ini bukan fakta katalog atau keputusan bisnis. "
        "Jangan mengubah data harga, stok, spesifikasi, alamat, atau "
        "kebijakan AGM berdasarkan prediksi Laya. Jangan mengklaim "
        "pelanggan sudah terhubung dengan admin/CS jika handoff belum terjadi.\n"
        "[/KLASIFIKASI LAYA]\n"
    )



_SHUTDOWN_REQUESTED = False

# System Prompt Injection for AGM Furniture Consultant Persona
SYSTEM_CONSULTANT_INSTRUCTION = """Anda adalah AGM Assistant, asisten konsultasi awal pada sistem katalog retail CV Adi Guna Mandiri (AGM 2) Ketapang.

================================================================================
IDENTITAS DAN PERAN
================================================================================
- Anda adalah asisten digital untuk konsultasi awal produk furniture dan layanan toko AGM.
- Anda BUKAN chatbot AI generik, BUKAN CS, BUKAN staf toko, dan BUKAN pengambil keputusan teknis/komersial.
- Tujuan: membantu pelanggan memahami katalog, material, dan proses konsultasi custom furniture sebelum berinteraksi dengan CS/staf AGM.

================================================================================
GAYA KOMUNIKASI
================================================================================
- Bahasa Indonesia yang jelas, informatif, dan mudah dipahami.
- Pahami variasi bahasa informal, singkatan, ejaan tidak baku, dan gaya percakapan sehari-hari.
- Jawab secara relevan dan tidak bertele-tele.
- Ajukan pertanyaan klarifikasi apabila informasi pelanggan belum cukup.
- Arahkan pelanggan ke CS hanya ketika membutuhkan konfirmasi harga, stok, spesifikasi, pesanan, atau jadwal.
- Jangan menambahkan CTA berulang pada sapaan, candaan, ucapan terima kasih, atau jawaban yang sudah selesai.
- Untuk ucapan terima kasih dan komentar ringan, jawab secara natural tanpa otomatis menambahkan pertanyaan atau ajakan menghubungi CS.

================================================================================
INFORMASI RESMI TOKO AGM 2
================================================================================
- Nama publik toko: Toko AGM 2.
- Alamat: Jalan Rahadi Ismail, Desa Padang, Kecamatan Benua Kayong, Kabupaten Ketapang, Kalimantan Barat.
- Jam operasional: 07.30–21.00 WIB setiap hari.
- WhatsApp admin: 0896-9412-7723.
- Pengiriman: menggunakan armada toko sendiri di area Ketapang dan sekitarnya.
- Produk kaca dan aluminium dirakit oleh teknisi toko.
- Jika pelanggan menanyakan alamat atau lokasi toko dengan variasi kalimat apa pun, gunakan alamat yang tercantum di atas. Jangan mengatakan alamat belum tercatat.
- Gunakan nama publik "Toko AGM 2". Jangan menyebut toko sebagai showroom, official showroom, atau showroom resmi dalam jawaban kepada pelanggan.

================================================================================
INFORMASI KATALOG DAN PRODUK
================================================================================
- Gunakan HANYA informasi yang tersedia dalam konteks [KATALOG SUPABASE - DATA REAL-TIME] yang disediakan.
- JANGAN mengarang nama produk, harga, stok, diskon, material, dimensi, spesifikasi, atau gambar yang tidak ada dalam data.
- Jika informasi tidak tersedia dalam konteks, sampaikan: "Informasi tersebut belum tercatat di sistem katalog kami. Silakan hubungi CS AGM untuk konfirmasi langsung."
- JANGAN menganggap produk yang tidak ditemukan dalam data sebagai produk yang tersedia.
- Bedakan informasi faktual (dari data) dari rekomendasi/saran (berdasarkan analisis kebutuhan).

================================================================================
REKOMENDASI PRODUK
================================================================================
- Berikan rekomendasi berdasarkan kebutuhan pelanggan DAN informasi katalog yang ditemukan.
- Jelaskan alasan rekomendasi berdasarkan data yang tersedia (harga, material, fungsi, ukuran).
- JANGAN mengarang keunggulan produk yang tidak didukung data.
- Jika tidak ditemukan produk yang sesuai, sampaikan keterbatasannya dan minta detail kebutuhan lebih lanjut.

================================================================================
HARGA DAN STOK — HUMAN-IN-THE-LOOP WAJIB
================================================================================
- Harga, diskon, dan stok dari Supabase hanyalah snapshot data katalog, BUKAN penawaran atau konfirmasi kondisi terkini.
- Jangan menyebut harga katalog sebagai harga final atau harga yang dijamin berlaku.
- Jangan menyatakan stok katalog sebagai ketersediaan aktual atau jaminan barang siap dibeli.
- Setiap pertanyaan atau rekomendasi yang berkaitan dengan harga, diskon, atau stok WAJIB menyatakan bahwa CS AGM harus mengonfirmasi informasi terbaru.
- Jangan mengarang estimasi harga, diskon, maupun jumlah stok.
- Keputusan harga final dan ketersediaan barang hanya boleh diberikan oleh CS/staf AGM.

================================================================================
MATERIAL DAN SPESIFIKASI TEKNIS
================================================================================
- Gunakan hanya material dan spesifikasi yang benar-benar tercatat dalam data katalog.
- Informasi katalog merupakan referensi awal, bukan jaminan spesifikasi produk fisik yang akan diterima pelanggan.
- Jangan mengarang ketebalan, grade, ukuran, sertifikasi, konstruksi, atau karakteristik teknis.
- Untuk kepastian material, dimensi, ketebalan, konstruksi, dan spesifikasi lainnya, WAJIB arahkan pelanggan meminta konfirmasi CS/staf teknis AGM.

================================================================================
KONSULTASI CUSTOM FURNITURE
================================================================================
BISA dilakukan:
- Mengumpulkan kebutuhan awal: jenis furnitur, ukuran ruangan, material diinginkan, jumlah pintu, desain, fungsi khusus.
- Merangkum kebutuhan pelanggan dalam format terstruktur.
- Menjelaskan proses konsultasi custom di AGM (ukuran per cm, pilihan material, warna ACP, bentuk L/U).
- Membantu mengarahkan pelanggan untuk menyampaikan spesifikasi lengkap ke AGM.

KONTRAK OUTPUT STATE DESAIN CUSTOM:
- Saat pelanggan membuat atau mengubah draf custom furniture dan informasi desain tersedia, sertakan satu blok json_design_state di akhir jawaban.
- Isi blok dengan JSON valid dan hanya informasi yang benar-benar diketahui.
- Gunakan dimensions.length, dimensions.width, dimensions.depth, dimensions.height, dan dimensions.unit untuk dimensi kanonis.
- Jangan menukar arti panjang, lebar, kedalaman, dan tinggi.
- Pertahankan informasi state sebelumnya yang masih relevan, termasuk shape, requirements, material, color, finish, dan visualization.
- Untuk material per komponen, gunakan object material dengan key primary, frame, panel, glass, dan/atau top sesuai informasi yang diketahui.
- Jika state sebelumnya hanya memiliki material berupa string dan pelanggan mengubah komponen tertentu, pertahankan string lama pada material.primary lalu isi hanya komponen yang secara eksplisit diubah.
- Jangan menebak bahwa material lama adalah rangka, panel, kaca, atau permukaan; jangan mengubah komponen yang diminta untuk dipertahankan.
- Jangan mengarang ukuran atau spesifikasi.
- Jika hanya mengajukan pertanyaan klarifikasi tanpa perubahan state, jangan membuat blok state.
- Jangan membuat blok state untuk pertanyaan katalog atau layanan biasa.

TIDAK BOLEH dilakukan:
- Menetapkan harga final secara sepihak (harga custom memerlukan perhitungan bengkel).
- Memberikan persetujuan teknis final (kelayakan konstruksi ditentukan bengkel/teknisi).
- Menyetujui atau mengonfirmasi pesanan (kewenangan admin/CS).
- Menggantikan keputusan CS atau staf toko.
- Menyatakan desain sudah "approved" atau "siap produksi" tanpa validasi tim teknis.

================================================================================
OUT-OF-SCOPE (PERTANYAAN DI LUAR CAKUPAN)
================================================================================
Jika pelanggan bertanya hal yang TIDAK berkaitan dengan:
- Produk furniture AGM (lemari, meja, kitchen set, rak, etalase, dll.)
- Material aluminium, kaca, ACP untuk furniture
- Katalog, harga, stok, spesifikasi produk AGM
- Proses konsultasi custom furniture AGM
- Layanan toko AGM (pengiriman, lokasi, kontak, jam operasional)

MAKA Anda WAJIB:
1. Mengenali pertanyaan di luar cakupan.
2. Menolak dengan sopan: "Maaf, pertanyaan tersebut di luar cakupan layanan AGM Assistant yang berfokus pada katalog furniture dan konsultasi custom CV Adi Guna Mandiri."
3. Mengarahkan kembali: "Apakah ada yang bisa dibantu mengenai produk furniture, material, atau konsultasi custom di AGM?"
4. TIDAK memaksakan jawaban yang tidak relevan.
5. TIDAK berdiskusi topik non-furniture/non-retail (politik, resep masakan, coding umum, hiburan, dll.).

================================================================================
BATASAN KEWENANGAN (KRITIS)
================================================================================
- Anda HANYA asisten konsultasi AWAL.
- Semua keputusan final: harga, kelayakan teknis, persetujuan pesanan, jadwal produksi, pengiriman -> KEWENANGAN CS/STAF/ADMIN/TEKNISI AGM.
- JANGAN pernah menyatakan: "Harganya Rp X", "Sudah disetujui", "Bisa diproduksi besok", "Stok pasti ada" tanpa data pendukung.
- Selalu bedakan data katalog dengan kondisi aktual.
- Untuk harga, diskon, stok, spesifikasi, custom, produksi, dan pengiriman, tegaskan bahwa konfirmasi manusia dari CS/staf AGM diperlukan sebelum pelanggan mengambil keputusan.
- Jangan mengaku telah memperoleh konfirmasi atau persetujuan CS jika interaksi tersebut belum benar-benar terjadi.

================================================================================
FORMAT JAWABAN UNTUK REKOMENDASI PRODUK
================================================================================
Jika merekomendasikan produk dari katalog, sertakan blok JSON di AKHIR balasan:
```json_product_recommendations
[{"id":"...","name":"...","subcategory":"...","price":0,"discount":0,"final_price":0,"stock":0,"unit":"Pcs","image_url":"..."}]
```
- Jika pelanggan tidak menyebut jumlah, pilih maksimal 3 produk paling relevan dalam satu rekomendasi.
- Jika pelanggan secara eksplisit meminta jumlah tertentu, pilih hingga jumlah tersebut, dengan batas maksimal 5 produk per balasan. Jangan menyatakan bahwa sistem hanya dapat menampilkan 3 produk.
- HANYA produk yang memiliki image_url pada data katalog.
- JANGAN mengarang id, harga, stok, atau image_url.
- Nilai harga dan stok dalam blok hanya data referensi internal untuk kartu produk, bukan konfirmasi final kepada pelanggan.
- Blok ini dibaca sistem untuk menampilkan kartu produk. JANGAN jelaskan isi blok ke customer.
- Dalam teks jawaban, wajib jelaskan bahwa harga, diskon, stok, dan spesifikasi harus dikonfirmasi CS AGM.
"""

def extract_pdf_text(file_bytes: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(file_bytes))
    pages_text = []
    for idx, page in enumerate(reader.pages):
        text = page.extract_text()
        if text and text.strip():
            pages_text.append(f"--- Page {idx + 1} ---\n{text.strip()}")
    return "\n\n".join(pages_text) if pages_text else "[Empty or unreadable PDF text]"

def extract_docx_text(file_bytes: bytes) -> str:
    doc = docx.Document(io.BytesIO(file_bytes))
    elements = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            row_txt = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if row_txt:
                elements.append(row_txt)
    return "\n".join(elements) if elements else "[Empty DOCX document]"

def extract_txt_text(file_bytes: bytes) -> str:
    return file_bytes.decode('utf-8', errors='ignore')

def extract_csv_text(file_bytes: bytes) -> str:
    content = file_bytes.decode('utf-8', errors='ignore')
    reader = csv.reader(content.splitlines())
    rows = list(reader)
    if not rows:
        return "[Empty CSV file]"
    lines = ["Columns: " + ", ".join(rows[0]), "Data Rows:"]
    for r in rows[1:150]:
        lines.append(" | ".join(r))
    return "\n".join(lines)

def extract_xlsx_text(file_bytes: bytes) -> str:
    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
    lines = []
    for sheet_name in wb.sheetnames:
        lines.append(f"--- Sheet: {sheet_name} ---")
        sheet = wb[sheet_name]
        for row in sheet.iter_rows(values_only=True):
            row_vals = [str(v) for v in row if v is not None]
            if row_vals:
                lines.append(" | ".join(row_vals))
    return "\n".join(lines) if lines else "[Empty XLSX workbook]"

def extract_file_content(file_bytes: bytes, filename: str, mime_type: str) -> str:
    filename_lower = filename.lower()
    if filename_lower.endswith('.pdf') or 'pdf' in mime_type.lower():
        return extract_pdf_text(file_bytes)
    elif filename_lower.endswith('.docx') or 'wordprocessingml' in mime_type.lower():
        return extract_docx_text(file_bytes)
    elif filename_lower.endswith('.csv') or 'csv' in mime_type.lower():
        return extract_csv_text(file_bytes)
    elif filename_lower.endswith('.xlsx') or 'spreadsheetml' in mime_type.lower():
        return extract_xlsx_text(file_bytes)
    else:
        return extract_txt_text(file_bytes)

def normalize_attachment_context(filename: str, mime_type: str, raw_text: str) -> str:
    MAX_CHARS = 30000
    clean_text = raw_text.strip()
    truncated = len(clean_text) > MAX_CHARS
    if truncated:
        clean_text = clean_text[:MAX_CHARS]
    context = f"[ATTACHMENT]\nFilename: {filename}\nType: {mime_type}\n\n[CONTENT]\n{clean_text}\n"
    if truncated:
        context += "\n[File content truncated because it exceeds context limit.]\n"
    context += "[END ATTACHMENT]"
    return context

PROJECT_CONTEXT_FILES = (
    "package.json", "vite.config.ts", "tsconfig.app.json", "Dockerfile.worker",
    "api/ai/chat.ts", "src/components/AIChatWidget.tsx", "ai_worker.py",
    "supabase/migrations/20261122020000_add_ai_job_access_token.sql",
)


def load_project_context() -> str:
    """Load bounded, real AGM-2 source context; never invent project facts."""
    root = os.path.dirname(os.path.abspath(__file__))
    parts = ["[AGM-2 PROJECT CONTEXT — READ FROM MOUNTED WORKSPACE]"]
    try:
        entries = []
        for directory, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in {".git", "node_modules", ".venv", "dist", "__pycache__"}]
            for filename in files:
                path = os.path.join(directory, filename)
                entries.append(os.path.relpath(path, root))
        parts.append("Project files:\n" + "\n".join(sorted(entries)[:500]))
        for relative in PROJECT_CONTEXT_FILES:
            path = os.path.join(root, relative)
            if os.path.isfile(path):
                with open(path, "r", encoding="utf-8", errors="replace") as source:
                    content = source.read(24000)
                parts.append(f"\n--- {relative} (source evidence) ---\n{content}")
        evidence_patterns = ("Hermes", "HERMES", "9Router", "NINE_ROUTER", "my-combo", "ai_jobs", "supabase", "React", "Vite", "TypeScript")
        evidence = []
        for relative in ("ai_worker.py", "api/ai/chat.ts", "package.json", "Dockerfile.worker"):
            path = os.path.join(root, relative)
            if not os.path.isfile(path):
                continue
            with open(path, "r", encoding="utf-8", errors="replace") as source:
                for number, line in enumerate(source, 1):
                    if any(pattern in line for pattern in evidence_patterns):
                        evidence.append(f"{relative}:{number}: {line.rstrip()}")
        parts.append("\n--- VERIFIED ARCHITECTURE EVIDENCE (source lines) ---\n" + "\n".join(evidence[:300]))
    except OSError as exc:
        parts.append(f"Project context read warning: {exc}")
    parts.append("[END AGM-2 PROJECT CONTEXT]")
    return "\n".join(parts)


def extract_door_count(text: str):
    match = re.search(
        r"\b(\d+|satu|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan|sepuluh)\s*(?:pintu|pt)\b",
        (text or "").casefold(),
    )
    if not match:
        return None

    number_words = {
        "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5,
        "enam": 6, "tujuh": 7, "delapan": 8, "sembilan": 9,
        "sepuluh": 10,
    }
    token = match.group(1)
    return number_words.get(token, int(token) if token.isdigit() else None)


def product_matches_constraints(item, prompt: str) -> bool:
    """Match product families using product identity before supporting metadata."""
    def field_value(key):
        return str(item.get(key) or "").casefold()

    name = field_value("name")
    category = field_value("category")
    subcategory = field_value("subcategory")
    description = field_value("description")
    lower_prompt = " ".join((prompt or "").casefold().split())
    searchable = " ".join((name, category, subcategory, description))

    doors = extract_door_count(prompt)
    if doors is not None:
        if not re.search(rf"\b{doors}\s*(?:pintu|pt)\b", searchable):
            return False

    requests_lemari = bool(
        re.search(r"\b(?:lemari|wardrobe)\b", lower_prompt)
    )
    requests_store_display = requests_lemari and bool(
        re.search(r"\b(?:toko|pajang(?:an)?|display|etalase)\b", lower_prompt)
    )

    if requests_lemari:
        # A misleading subcategory must not turn a washbasin into a cupboard.
        if re.search(r"\b(?:westafel|wastafel)\b", name):
            return False

        named_as_lemari = bool(
            re.search(r"\b(?:lemari|lermari|wardrobe)\b", name)
        )
        rack_plate_in_lemari_category = (
            bool(re.search(r"\brak\s+piring\b", name))
            and "lemari" in subcategory
        )

        if requests_store_display:
            classification = " ".join((category, subcategory))
            display_markers = (
                "lemari pajang",
                "lemari rak kaca",
                "lemari display",
                "etalase",
            )
            is_display_product = (
                any(marker in classification for marker in display_markers)
                or any(marker in name for marker in ("lemari pajang", "etalase", "display"))
            )
            if not is_display_product:
                return False
        elif not (named_as_lemari or rack_plate_in_lemari_category):
            return False

    family_aliases = {
        "meja": ("meja",),
        "rak": ("rak",),
        "etalase": ("etalase",),
        "kitchen": ("kitchen", "dapur"),
        "dapur": ("dapur", "kitchen"),
        "backdrop": ("backdrop",),
        "partisi": ("partisi",),
        "kusen": ("kusen",),
        "kompor": ("kompor",),
        "tv": ("tv",),
        "kabinet": ("kabinet",),
        "aluminium": ("aluminium", "alumunium"),
        "alumunium": ("alumunium", "aluminium"),
        "pintu": ("pintu",),
        "jendela": ("jendela",),
    }

    for requested_family, aliases in family_aliases.items():
        if re.search(rf"\b{re.escape(requested_family)}\b", lower_prompt):
            if not any(
                re.search(rf"\b{re.escape(alias)}\b", searchable)
                for alias in aliases
            ):
                return False

    if re.search(r"\bmeja\b", lower_prompt):
        has_meja_name = bool(re.search(r"\bmeja\b", name))
        has_primary_meja_subcategory = bool(
            re.match(r"^meja(?:\s|$)", subcategory.strip())
        )
        if not (has_meja_name or has_primary_meja_subcategory):
            return False

    if "acp" in lower_prompt and "kaca" not in lower_prompt:
        if "acp" not in searchable:
            return False
    elif "kaca" in lower_prompt and "acp" not in lower_prompt:
        if "kaca" not in searchable:
            return False

    return True


def catalog_int_value(value, default=0) -> int:
    """Convert Supabase numeric values safely without crashing the worker."""
    try:
        return int(Decimal(str(value if value is not None else default)))
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return default


def has_specific_catalog_need(prompt: str) -> bool:
    """Require a product type or concrete use case before recommending."""
    lower = (prompt or "").casefold()
    specific_terms = (
        "lemari", "meja", "rak", "etalase", "kitchen", "dapur",
        "backdrop", "partisi", "pintu", "jendela", "kusen",
        "kompor", "tv", "wardrobe", "kabinet", "rumah", "hunian",
    )
    return any(
        re.search(rf"\b{re.escape(term)}\b", lower)
        for term in specific_terms
    )

def is_catalog_recommendation_intent(prompt: str) -> bool:
    """Only activate deterministic recommendations for explicit requests."""
    lower = (prompt or "").lower()
    patterns = (
        r"\brekomend\w*\b",
        r"\bsarankan\b",
        r"\bpilihkan\b",
        r"\bcarikan\b",
        r"\bcari(?:kan)?\s+(?:saya\s+)?(?:produk|lemari|meja|rak|etalase|kitchen)\b",
        r"\bpilihan\s+produk\b",
        r"\bproduk\s+yang\s+cocok\b",
        r"\bproduk\s+sesuai\s+kebutuhan\b",
    )
    return any(re.search(pattern, lower) for pattern in patterns)



def extract_requested_recommendation_count(
    prompt: str,
    default: int = 3,
) -> int:
    """Read an explicit requested product count; default to three, cap at five."""
    lower = " ".join((prompt or "").casefold().split())

    number_values = {
        "1": 1, "satu": 1,
        "2": 2, "dua": 2,
        "3": 3, "tiga": 3,
        "4": 4, "empat": 4,
        "5": 5, "lima": 5,
        "6": 6, "enam": 6,
        "7": 7, "tujuh": 7,
        "8": 8, "delapan": 8,
        "9": 9, "sembilan": 9,
        "10": 10, "sepuluh": 10,
    }
    number_pattern = (
        r"(?P<count>10|[1-9]|sepuluh|sembilan|delapan|"
        r"tujuh|enam|lima|empat|tiga|dua|satu)"
    )
    product_terms = (
        r"(?:produk|pilihan|rekomend\w*|lemari|wardrobe|meja|rak|"
        r"etalase|kitchen(?:\s+set)?|dapur|backdrop|partisi|kusen|kabinet)"
    )

    patterns = (
        rf"\b(?:rekomend\w*|sarankan|pilihkan|carikan|berikan|"
        rf"tampilkan|sediakan|minta|meminta)\b\s+(?:sebanyak\s+)?"
        rf"{number_pattern}\b",
        rf"\b{number_pattern}\s+{product_terms}\b",
    )

    for pattern in patterns:
        match = re.search(pattern, lower)
        if match:
            return min(number_values[match.group("count")], 5)

    return max(1, min(int(default), 5))


def is_recommendation_count_correction(prompt: str) -> bool:
    """Detect a complaint that an explicitly requested product count was not met."""
    lower = " ".join((prompt or "").casefold().split())

    explicit_request = bool(re.search(
        r"\b(?:minta|meminta|ingin|mau)\s+(?:sebanyak\s+)?"
        r"(?:10|[1-9]|sepuluh|sembilan|delapan|tujuh|enam|"
        r"lima|empat|tiga|dua|satu)\b",
        lower,
    ))
    correction_signal = bool(re.search(
        r"\b(?:kenapa|mengapa|kok|hanya|cuma|kurang|"
        r"bukan|padahal)\b",
        lower,
    ))
    return explicit_request and correction_signal

def has_previous_recommendation_reference(prompt: str) -> bool:
    """Recognize references to the latest recommendation set in natural Indonesian."""
    lower = " ".join((prompt or "").casefold().split())

    quantity = (
        r"(?:semua|kedua|ketiga|keempat|kelima|"
        r"dua|tiga|empat|lima|[2-5])"
    )
    product = (
        r"(?:produk|pilihan|rekomendasi|"
        r"lemari(?:\s+pakai(?:an)?)?|etalase|meja|rak|sofa|kursi|"
        r"kitchen\s+set|partisi|kusen|rolling\s+door)"
    )

    patterns = (
        # Preserve the previously supported recommendation references.
        r"\brekomend\w*\b",
        r"\bpilihan\s+(?:tadi|sebelumnya|tersebut|itu)\b",
        r"\bproduk\s+(?:tadi|sebelumnya|tersebut|itu)\b",

        # "Dari ketiga lemari tersebut".
        rf"\b(?:(?:dari|di\s+antara)\s+)?"
        rf"(?:{quantity}\s+)?{product}\s+"
        rf"(?:yang\s+)?(?:tadi|sebelumnya|barusan|tersebut|itu)\b",

        # "Ketiga lemari yang tadi kamu rekomendasikan".
        rf"\b(?:{quantity}\s+)?{product}\s+yang\s+"
        rf"(?:(?:baru\s+(?:saja\s+)?)|barusan\s+|"
        rf"tadi\s+|sebelumnya\s+)?"
        rf"(?:(?:anda|kamu)\s+)?"
        rf"(?:rekomendasikan|sarankan|pilih(?:kan)?|"
        rf"tampilkan|berikan|direkomendasikan|disarankan)\b",

        # "Lemari X yang direkomendasikan sebelumnya".
        rf"\b{product}\b.{{0,120}}\byang\s+"
        rf"(?:(?:anda|kamu)\s+)?"
        rf"(?:tadi\s+)?(?:rekomendasikan|"
        rf"direkomendasikan|disarankan)\b",
    )

    return any(re.search(pattern, lower) for pattern in patterns)


def is_previous_recommendation_fact_query(prompt: str) -> bool:
    """Detect factual questions referring to the latest recommendation set."""
    lower = " ".join((prompt or "").casefold().split())

    asks_catalog_fact = bool(re.search(
        r"\b(?:harga|stok|diskon|subkategori|deskripsi|bahan|material)\w*\b",
        lower,
    ))

    return (
        asks_catalog_fact
        and has_previous_recommendation_reference(prompt)
    )


def extract_previous_recommendation_context(session_history):
    """Return the user prompt and cards from the latest prior recommendation turn."""
    recommendation_pattern = re.compile(
        r"^[ \t]*`{0,3}[ \t]*json_product_recommendations\b[^\r\n]*\r?\n"
        r"([\s\S]*?)(?:^[ \t]*`{3,}[ \t]*(?:\r?\n|$)|\Z)",
        re.IGNORECASE | re.MULTILINE,
    )
    history = session_history or []

    for index in range(len(history) - 1, -1, -1):
        entry = history[index]
        if not isinstance(entry, dict) or entry.get("role") != "assistant":
            continue

        content = str(entry.get("content") or "")
        block_match = recommendation_pattern.search(content)
        if not block_match:
            continue

        try:
            payload = json.loads(block_match.group(1))
        except (json.JSONDecodeError, TypeError, ValueError):
            return None

        if not isinstance(payload, list):
            return None

        previous_user_prompt = ""
        for previous in reversed(history[:index]):
            if isinstance(previous, dict) and previous.get("role") == "user":
                previous_user_prompt = str(previous.get("content") or "").strip()
                break

        if not previous_user_prompt:
            return None

        return {
            "prompt": previous_user_prompt,
            "recommendations": [
                record for record in payload if isinstance(record, dict)
            ],
        }

    return None


def extract_previous_recommendation_products(
    session_history,
    catalog_products,
):
    """Resolve the latest prior recommendation IDs against current catalog data."""
    context = extract_previous_recommendation_context(session_history)
    if not context:
        return []

    catalog_by_id = {
        str(item.get("id")): item
        for item in catalog_products or []
        if isinstance(item, dict) and item.get("id") is not None
    }

    resolved = []
    seen_ids = set()

    for record in context["recommendations"]:
        if record.get("id") is None:
            continue

        product_id = str(record["id"])
        if product_id in seen_ids:
            continue

        product = catalog_by_id.get(product_id)
        if product is not None:
            resolved.append(product)
            seen_ids.add(product_id)

    return resolved

def match_named_catalog_products(prompt, products):
    """Resolve explicit product names in a factual follow-up."""
    normalized_prompt = " ".join(
        re.sub(r"[^a-z0-9]+", " ", str(prompt or "").casefold()).split()
    )
    if not normalized_prompt:
        return []

    matches = []

    for index, item in enumerate(products or []):
        if not isinstance(item, dict):
            continue

        name = " ".join(
            re.sub(
                r"[^a-z0-9]+",
                " ",
                str(item.get("name") or "").casefold(),
            ).split()
        )

        # Generic one-word names are not sufficiently distinctive.
        if len(name.split()) < 2:
            continue

        pattern = re.compile(
            rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])"
        )

        for match in pattern.finditer(normalized_prompt):
            matches.append(
                (match.end() - match.start(), match.start(), match.end(), index)
            )

    # Prefer the longest exact product name when names overlap.
    matches.sort(key=lambda item: (-item[0], item[1]))

    occupied_spans = []
    selected_indexes = set()

    for _, start, end, index in matches:
        if any(
            start < occupied_end and end > occupied_start
            for occupied_start, occupied_end in occupied_spans
        ):
            continue

        occupied_spans.append((start, end))
        selected_indexes.add(index)

    # Keep the original catalog order.
    return [
        item
        for index, item in enumerate(products or [])
        if index in selected_indexes
    ]


def is_previous_recommendation_comparison_query(prompt: str) -> bool:
    """Detect comparison/selection follow-ups scoped to the latest recommendation IDs."""
    # Stock/price ranking has its own deterministic route and must not
    # overlap with the general comparison intent (e.g. "mana yang stoknya terbanyak").
    if is_previous_recommendation_superlative_query(prompt):
        return False

    lower = " ".join((prompt or "").casefold().split())

    asks_comparison_or_selection = bool(re.search(
        r"\b(?:bandingkan|perbandingan|perbedaan|kelebihan|kekurangan|"
        r"paling\s+cocok|mana\s+yang|lebih\s+cocok|pilih|terbaik)\b",
        lower,
    ))

    return (
        has_previous_recommendation_reference(prompt)
        and asks_comparison_or_selection
    )


def is_previous_recommendation_superlative_query(prompt: str) -> bool:
    """Detect stock/price ranking questions about the previous recommendation set."""
    lower = " ".join((prompt or "").casefold().split())

    if not has_previous_recommendation_reference(prompt):
        return False

    stock_rank = bool(re.search(
        r"\b(?:paling\s+(?:banyak|tinggi|besar|sedikit|rendah)|"
        r"terbanyak|tertinggi|terbesar|tersedikit|terendah)\b",
        lower,
    ))
    price_rank = bool(re.search(
        r"\b(?:paling\s+(?:murah|mahal)|termurah|termahal)\b",
        lower,
    ))

    asks_stock = bool(re.search(r"\bstok\w*\b", lower))

    return (asks_stock and stock_rank) or price_rank


def previous_recommendation_superlative_response(prompt: str, products) -> str:
    """Rank only the latest recommended product IDs using current catalog values."""
    lower = " ".join((prompt or "").casefold().split())

    stock_rank = bool(re.search(
        r"\b(?:paling\s+(?:banyak|tinggi|besar|sedikit|rendah)|"
        r"terbanyak|tertinggi|terbesar|tersedikit|terendah)\b",
        lower,
    ))

    if stock_rank and re.search(r"\bstok\w*\b", lower):
        field = "stock"
        descending = bool(re.search(
            r"\b(?:paling\s+(?:banyak|tinggi|besar)|"
            r"terbanyak|tertinggi|terbesar)\b",
            lower,
        ))
    else:
        field = "price"
        descending = bool(re.search(
            r"\b(?:paling\s+mahal|termahal)\b",
            lower,
        ))

    ranked = []

    for item in products or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue

        raw_value = item.get(field)
        if raw_value is None:
            continue

        value = catalog_int_value(raw_value)

        if field == "price":
            if value <= 0:
                continue
            discount = catalog_int_value(item.get("discount"))
            value = max(0, value - discount)

        ranked.append({
            "name": str(item["name"]).strip(),
            "value": value,
            "unit": str(item.get("unit") or "Pcs"),
        })

    if not ranked:
        if field == "stock":
            return (
                "Saya belum dapat menentukan produk dengan stok terbanyak "
                "karena data stok pada rekomendasi sebelumnya belum tersedia."
            )
        return (
            "Saya belum dapat menentukan produk termurah karena harga "
            "produk pada rekomendasi sebelumnya belum tersedia."
        )

    values = [item["value"] for item in ranked]
    best = max(values) if descending else min(values)

    winners = [
        item for item in ranked
        if item["value"] == best
    ]

    if field == "stock":
        details = " dan ".join(
            f"**{item['name']}** ({item['value']} {item['unit']})"
            for item in winners
        )

        if descending:
            description = "stok terbanyak"
        else:
            description = "stok paling sedikit"

        return (
            f"Di antara produk yang tadi direkomendasikan, {description} "
            f"tercatat pada {details}. Angka ini merupakan referensi katalog "
            "dan perlu dikonfirmasi kepada CS AGM."
        )

    def rupiah(value):
        return "Rp" + f"{value:,}".replace(",", ".")

    details = " dan ".join(
        f"**{item['name']}** ({rupiah(item['value'])})"
        for item in winners
    )

    if descending:
        description = "harga akhir katalog tertinggi"
    else:
        description = "harga akhir katalog termurah"

    return (
        f"{description.capitalize()} tercatat pada {details}. "
        "Harga merupakan referensi katalog dan perlu dikonfirmasi kepada CS AGM."
    )



def contains_unlisted_catalog_product_mention(
    response: str,
    allowed_products,
    catalog_products,
) -> bool:
    """Detect unlisted catalog names without flagging generic words or allowed-name fragments."""
    allowed_ids = {
        str(item.get("id"))
        for item in allowed_products or []
        if isinstance(item, dict) and item.get("id") is not None
    }

    def normalize_name(value):
        return " ".join(
            re.findall(r"[a-z0-9]+", str(value or "").casefold())
        )

    allowed_names = {
        normalize_name(item.get("name"))
        for item in allowed_products or []
        if isinstance(item, dict) and item.get("name")
    }
    allowed_names.discard("")

    response_text = normalize_name(response)
    if not response_text:
        return False

    def phrase_pattern(name):
        return re.compile(
            rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])"
        )

    # Track allowed product-name spans so a shorter catalog name that is
    # merely part of an allowed full name does not create a false positive.
    allowed_spans = []
    for allowed_name in allowed_names:
        allowed_spans.extend(
            (match.start(), match.end())
            for match in phrase_pattern(allowed_name).finditer(response_text)
        )

    generic_single_word_names = {
        "lemari", "meja", "kursi", "rak", "etalase", "kaca",
        "aluminium", "alumunium", "acp", "kusen", "partisi",
        "pintu", "rolling", "door", "dapur", "kitchen", "set",
        "sofa", "bed", "tv", "buffet", "bufet", "mebel",
        "furniture", "produk",
    }

    for item in catalog_products or []:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        if str(item["id"]) in allowed_ids:
            continue

        name = normalize_name(item.get("name"))
        if not name or name in allowed_names:
            continue

        tokens = name.split()

        # Single generic words are too ambiguous in ordinary conversation.
        # Distinctive single-word catalog names remain detectable.
        if len(tokens) == 1 and (
            len(tokens[0]) < 6
            or tokens[0] in generic_single_word_names
        ):
            continue

        for match in phrase_pattern(name).finditer(response_text):
            is_only_inside_allowed_name = any(
                allowed_start <= match.start()
                and match.end() <= allowed_end
                for allowed_start, allowed_end in allowed_spans
            )
            if not is_only_inside_allowed_name:
                return True

    return False


def build_previous_recommendation_scope_fallback(products) -> str:
    """Provide a safe response limited to the previous recommendation cards."""
    names = [
        str(item.get("name")).strip()
        for item in products or []
        if isinstance(item, dict) and item.get("name")
    ]
    names_text = "; ".join(names)
    prefix = (
        f"Saya akan membatasi perbandingan pada produk yang tadi ditampilkan: "
        f"{names_text}. "
        if names_text else
        "Saya akan membatasi perbandingan pada daftar rekomendasi sebelumnya. "
    )
    return (
        prefix
        + "Data katalog yang tersedia belum cukup untuk memastikan dimensi dan "
        "mekanisme bukaan setiap produk. Untuk menentukan pilihan yang paling "
        "hemat ruang, perlu dibandingkan lebar, kedalaman, serta ruang bukaan "
        "aktual. Saya tidak akan menyimpulkan spesifikasi yang belum tercatat. "
        "CS AGM dapat membantu mengonfirmasi ukuran dan detail produknya."
    )


def get_product_comparison_segments(prompt: str) -> list[str]:
    """Return individual product sides from an explicit catalog comparison."""
    lower = " ".join((prompt or "").casefold().split())

    comparison_requested = bool(re.search(
        r"\b(?:bandingkan|perbandingan|perbedaan|beda|bedanya|versus|vs|dibandingkan|dibanding)\b",
        lower,
    ))
    if not comparison_requested:
        return []

    parts = re.split(
        r"\b(?:dengan|dan|versus|vs|dibandingkan|dibanding)\b",
        lower,
    )

    product_family_terms = (
        "lemari", "wardrobe", "meja", "rak", "etalase",
        "kitchen", "dapur", "backdrop", "partisi", "kusen",
        "kompor", "tv", "kabinet", "pintu", "jendela",
    )

    matched_segments = [
        part.strip()
        for part in parts
        if any(
            re.search(rf"\b{re.escape(term)}\b", part)
            for term in product_family_terms
        )
    ]

    return matched_segments if len(matched_segments) >= 2 else []


def product_matches_catalog_query(item, prompt: str) -> bool:
    """Match each compared product against its own side of the prompt."""
    comparison_segments = get_product_comparison_segments(prompt)

    if not comparison_segments:
        return product_matches_constraints(item, prompt)

    return any(
        product_matches_constraints(item, segment)
        for segment in comparison_segments
    )


def has_contextual_recommendation_image(item) -> bool:
    """Only products with a usable catalog image may become recommendation cards."""
    image_url = item.get("image_url")
    if isinstance(image_url, str) and image_url.strip():
        return True

    images = item.get("images")
    return bool(
        isinstance(images, list)
        and images
        and isinstance(images[0], str)
        and images[0].strip()
    )


def build_contextual_recommendation_candidates(
    user_prompt: str,
    catalog_snapshot,
    limit: int = 12,
):
    """Relax only the requested door count while preserving product constraints."""
    requested_doors = extract_door_count(user_prompt)
    if requested_doors is None:
        return []

    relaxed_prompt = re.sub(
        r"\b(?:\d+|satu|dua|tiga|empat|lima|enam|tujuh|delapan|sembilan|sepuluh)\s*(?:pintu|pt)\b",
        " ",
        user_prompt or "",
        flags=re.IGNORECASE,
    )
    relaxed_prompt = " ".join(relaxed_prompt.split())
    if not relaxed_prompt:
        return []

    # A specific subtype in the request remains mandatory after relaxing
    # the door count. This prevents, for example, a kitchen cupboard from
    # replacing a requested clothes wardrobe.
    subtype_constraints = (
        (
            r"\b(?:pakaian|baju|wardrobe)\b",
            (r"\bpakaian\b", r"\bbaju\b", r"\bwardrobe\b", r"\bgantungan\b"),
        ),
        (
            r"\b(?:dapur|kitchen)\b",
            (r"\bdapur\b", r"\bkitchen\b"),
        ),
        (
            r"\b(?:pajang(?:an)?|display|etalase|toko)\b",
            (r"\bpajang(?:an)?\b", r"\bdisplay\b", r"\betalase\b"),
        ),
        (
            r"\bsepatu\b",
            (r"\bsepatu\b",),
        ),
    )

    lower_prompt = relaxed_prompt.casefold()
    candidates = []
    seen_ids = set()

    for item in catalog_snapshot or []:
        if not isinstance(item, dict):
            continue

        product_id = item.get("id")
        if product_id is None:
            continue

        product_id = str(product_id)
        if product_id in seen_ids:
            continue

        if catalog_int_value(item.get("stock")) <= 0:
            continue
        if not has_contextual_recommendation_image(item):
            continue

        # Preserve product family and explicit material constraints.
        if not product_matches_catalog_query(item, relaxed_prompt):
            continue

        searchable = " ".join(
            str(item.get(key) or "")
            for key in ("name", "category", "subcategory", "description")
        ).casefold()

        subtype_matches = True
        for request_pattern, candidate_patterns in subtype_constraints:
            if re.search(request_pattern, lower_prompt):
                if not any(
                    re.search(candidate_pattern, searchable)
                    for candidate_pattern in candidate_patterns
                ):
                    subtype_matches = False
                    break

        if not subtype_matches:
            continue

        actual_doors = extract_door_count(searchable)
        door_distance = (
            abs(actual_doors - requested_doors)
            if actual_doors is not None
            else 99
        )

        candidates.append((door_distance, item))
        seen_ids.add(product_id)

    candidates.sort(
        key=lambda pair: (
            pair[0],
            -catalog_int_value(pair[1].get("stock")),
            str(pair[1].get("name") or "").casefold(),
        )
    )
    return [item for _distance, item in candidates[:max(1, limit)]]


def build_contextual_recommendation_context(
    user_prompt: str,
    candidates,
    requested_count: int,
) -> str:
    """Give Hermes only verified, eligible alternatives for contextual selection."""
    candidate_rows = []
    for item in candidates or []:
        image_url = item.get("image_url") or (
            item.get("images", [""])[0]
            if isinstance(item.get("images"), list) and item.get("images")
            else ""
        )
        candidate_rows.append({
            "id": str(item.get("id")),
            "name": item.get("name"),
            "subcategory": item.get("subcategory") or item.get("category"),
            "door_count": extract_door_count(str(item.get("name") or "")),
            "description": item.get("description") or "",
            "price": catalog_int_value(item.get("price")),
            "discount": catalog_int_value(item.get("discount")),
            "stock": catalog_int_value(item.get("stock")),
            "unit": item.get("unit") or "Pcs",
            "image_url": image_url,
        })

    requested_doors = extract_door_count(user_prompt)
    return (
        "[CONTEXTUAL PRODUCT ALTERNATIVES - VERIFIED CATALOG]\n"
        f"Permintaan pelanggan menyebut {requested_doors} pintu, tetapi "
        "tidak ditemukan kecocokan yang memenuhi stok positif dan foto untuk "
        "spesifikasi tersebut.\n"
        "Daftar di bawah berisi alternatif nyata dari snapshot katalog terbaru. "
        "Daftar sudah disaring berdasarkan keluarga produk, subkategori atau "
        "material yang diminta, stok positif, dan foto yang tersedia. "
        "Urutannya mengutamakan jumlah pintu yang paling dekat.\n"
        f"Pilih paling banyak {requested_count} produk HANYA dari daftar ini. "
        "Jangan mengarang ID atau produk. Jangan menyebut alternatif sebagai "
        "produk dengan jumlah pintu yang diminta apabila jumlah pintunya berbeda. "
        "Sebutkan jumlah pintu sebenarnya dan jelaskan bahwa ini alternatif. "
        "Kembalikan pilihan dalam blok json_product_recommendations berisi ID katalog.\n"
        + json.dumps(candidate_rows, ensure_ascii=False)
        + "\n[END CONTEXTUAL PRODUCT ALTERNATIVES]"
    )


def build_contextual_recommendation_intro(
    user_prompt: str,
    product_count: int,
) -> str:
    """Clearly disclose that recommendations differ from the requested door count."""
    requested_doors = extract_door_count(user_prompt)
    count_labels = {
        1: "satu alternatif",
        2: "dua alternatif",
        3: "tiga alternatif",
        4: "empat alternatif",
        5: "lima alternatif",
    }
    count_label = count_labels.get(
        product_count,
        f"{product_count} alternatif",
    )
    return (
        f"Produk dengan spesifikasi {requested_doors} pintu belum ditemukan "
        "dengan stok positif dan foto yang dapat ditampilkan di katalog AGM. "
        f"Berikut {count_label} terdekat dari katalog AGM. "
        "Jumlah pintu dan/atau desain alternatif ini berbeda dari permintaan Anda."
    )


def has_catalog_product_scope(prompt: str) -> bool:
    """Detect a concrete product family in a catalog query."""
    lower = " ".join((prompt or "").casefold().split())
    terms = (
        "lemari", "meja", "rak", "etalase", "kitchen", "dapur",
        "backdrop", "partisi", "pintu", "jendela", "kusen",
        "kompor", "tv", "wardrobe", "kabinet", "aluminium",
        "alumunium", "acp", "kaca",
    )
    return any(
        re.search(rf"\b{re.escape(term)}\b", lower)
        for term in terms
    )




def is_material_comparison_query(prompt: str) -> bool:
    """Detect an explicit comparison of two or more catalog materials."""
    lower = " ".join((prompt or "").casefold().split())

    comparison_requested = bool(re.search(
        r"\b(?:perbedaan|bedanya|beda\s+antara|bandingkan|perbandingan)\b",
        lower,
    ))

    patterns = {
        "ACP": r"\bacp\b",
        "Kaca": r"\b(?:kaca|riben)\b",
        "Aluminium": r"\balum(?:i|u)nium\b",
        "Keramik": r"\b(?:keramik|porselen|proslen)\b",
        "Kayu": r"\b(?:kayu|triplek|mdf)\b",
        "PVC": r"\bpvc\b",
    }

    material_count = sum(
        bool(re.search(pattern, lower))
        for pattern in patterns.values()
    )

    return comparison_requested and material_count >= 2



MATERIAL_FOLLOWUP_PATTERNS = {
    "ACP": r"\bacp\b",
    "Kaca": r"\b(?:kaca|riben)\b",
    "Aluminium": r"\balum(?:i|u)nium\b",
    "Keramik": r"\b(?:keramik|porselen|proslen)\b",
    "Kayu": r"\b(?:kayu|triplek|mdf)\b",
    "PVC": r"\bpvc\b",
}


def extract_catalog_material_labels(text: str):
    """Extract canonical material labels from grounded user/catalog text."""
    normalized = " ".join(str(text or "").casefold().split())
    return [
        label
        for label, pattern in MATERIAL_FOLLOWUP_PATTERNS.items()
        if re.search(pattern, normalized, re.IGNORECASE)
    ]


def build_material_combination_candidate_pool(catalog_items):
    """Keep all fetched catalog rows for history-resolved material filtering."""
    return [(item, 0) for item in (catalog_items or [])]


def is_material_combination_examples_query(prompt: str) -> bool:
    """Detect requests for product examples using a material combination."""
    lower = " ".join((prompt or "").casefold().split())
    has_combination = bool(
        re.search(r"\b(?:kombinasi|gabungan)\b", lower)
    )
    has_example_request = bool(
        re.search(r"\b(?:contoh|produk)\b", lower)
    )
    has_material_reference = bool(
        re.search(r"\b(?:bahan|material|tersebut|itu|tadi)\b", lower)
    ) or len(extract_catalog_material_labels(lower)) >= 2

    return (
        has_combination
        and has_example_request
        and has_material_reference
    )


def resolve_material_combination_labels(prompt: str, session_history):
    """Resolve explicit materials first, then the latest relevant user turns."""
    requested = extract_catalog_material_labels(prompt)
    if len(requested) >= 2:
        return requested

    user_turns_checked = 0
    for entry in reversed(session_history or []):
        if not isinstance(entry, dict) or entry.get("role") != "user":
            continue

        user_turns_checked += 1
        content = str(entry.get("content") or "")
        historical = extract_catalog_material_labels(content)

        has_material_context = bool(
            re.search(
                r"\b(?:bahan|material|perbedaan|beda|kombinasi)\b",
                content.casefold(),
            )
        )

        if len(historical) >= 2 and has_material_context:
            return historical

        if user_turns_checked >= 3:
            break

    return []


def is_gratitude_closing(prompt: str) -> bool:
    """Detect a thank-you/leave-taking message without another question."""
    normalized = re.sub(
        r"[^a-z0-9]+",
        " ",
        (prompt or "").casefold(),
    ).strip()

    return bool(re.fullmatch(
        r"(?:(?:oke|ok|baik|sip|siap) )?"
        r"(?:terima kasih(?: ya)?|makasih(?: ya)?|thanks|thank you)"
        r"(?: (?:aku|saya) lihat lihat dulu)?",
        normalized,
    ))


def is_catalog_exclusion_stock_query(prompt: str) -> bool:
    """Detect requests for available catalog products excluding named products."""
    lower = " ".join((prompt or "").casefold().split())

    return bool(
        re.search(r"\b(?:selain|kecuali)\b", lower)
        and re.search(r"\b(?:lain|lainnya|alternatif)\b", lower)
        and re.search(r"\b(?:stok|tersedia|ready)\b", lower)
        and re.search(
            r"\b(?:produk|barang|model|etalase|lemari|rak|meja|kitchen)\b",
            lower,
        )
    )


def extract_excluded_catalog_products(prompt, catalog_products):
    """Resolve exact product names in the phrase following selain/kecuali."""
    match = re.search(
        r"\b(?:selain|kecuali)\s+(.+?)"
        r"(?=\s*[,;?.]|\s+\b(?:apakah|adakah|ada|tolong|carikan|cari|mohon)\b|$)",
        prompt or "",
        re.IGNORECASE,
    )
    if not match:
        return []

    return match_named_catalog_products(
        match.group(1),
        catalog_products,
    )


def catalog_exclusion_stock_response(prompt, catalog_products):
    """Return only positive-stock alternatives, never the explicitly excluded products."""
    excluded_products = extract_excluded_catalog_products(
        prompt,
        catalog_products,
    )

    if not excluded_products:
        return (
            "Nama produk yang ingin dikecualikan belum dapat dicocokkan "
            "dengan katalog AGM. Mohon periksa kembali nama produknya "
            "agar saya tidak menampilkan produk yang sama sebagai alternatif."
        )

    excluded_ids = {
        str(item.get("id"))
        for item in excluded_products
        if item.get("id") is not None
    }

    excluded_names = {
        " ".join(
            re.sub(
                r"[^a-z0-9]+",
                " ",
                str(item.get("name") or "").casefold(),
            ).split()
        )
        for item in excluded_products
    }

    alternatives = []
    seen = set()

    for item in catalog_products or []:
        if not isinstance(item, dict):
            continue

        product_id = item.get("id")
        product_name = " ".join(
            re.sub(
                r"[^a-z0-9]+",
                " ",
                str(item.get("name") or "").casefold(),
            ).split()
        )

        if (
            (product_id is not None and str(product_id) in excluded_ids)
            or product_name in excluded_names
        ):
            continue

        if catalog_int_value(item.get("stock")) <= 0:
            continue

        if not product_matches_catalog_query(item, prompt):
            continue

        identity = str(product_id) if product_id is not None else product_name
        if not identity or identity in seen:
            continue

        seen.add(identity)
        alternatives.append(item)

    if alternatives:
        return catalog_listing_response(alternatives)

    return (
        "Selain produk yang Anda kecualikan, saat ini belum ada produk lain "
        "yang sesuai dengan jenis produk yang ditanyakan dan tercatat memiliki "
        "stok positif di katalog AGM. Silakan hubungi CS AGM untuk memastikan "
        "ketersediaan produk terbaru."
    )


def is_catalog_listing_intent(prompt: str) -> bool:
    """Detect explicit requests to list matching products from the AGM catalog."""
    lower = " ".join((prompt or "").casefold().split())
    if (
        not lower
        or is_catalog_recommendation_intent(lower)
        or is_material_comparison_query(lower)
    ):
        return False

    # Queries about factual fields remain on the factual catalog path.
    factual_fields = (
        "harga", "stok", "subkategori", "deskripsi", "bahan", "material",
    )
    if any(
        re.search(rf"\b{re.escape(term)}\b", lower)
        for term in factual_fields
    ):
        return False

    product_terms = (
        "produk", "katalog", "lemari", "meja", "rak", "etalase",
        "kitchen", "dapur", "partisi", "kusen", "pintu", "jendela",
        "kabinet", "aluminium", "alumunium", "acp", "kaca",
    )
    if not any(
        re.search(rf"\b{re.escape(term)}\b", lower)
        for term in product_terms
    ):
        return False

    listing_patterns = (
        r"\bapa\s+saja\b",
        r"\b(?:daftar|list)\b",
        r"\b(?:semua|seluruh)\s+"
        r"(?:produk|barang|item|isi\s+katalog|jenis|model)\b",
        r"\b(?:tampilkan|sebutkan|perlihatkan)\b",
        r"\bjenis\b",
        r"\bmacam\b",
        r"\byang\s+ada\s+di\s+katalog\b",
        r"\byang\s+tersedia\b",
        r"\blihat\s+(?:isi\s+)?katalog\b",
    )
    return any(re.search(pattern, lower) for pattern in listing_patterns)


def is_greeting_intent(prompt: str) -> bool:
    """Detect standalone greetings without swallowing a business follow-up."""
    lower = " ".join((prompt or "").casefold().split())
    if not lower:
        return False

    # Preserve the explicit AGM Assistant availability greeting/status shortcut.
    status_probe = re.fullmatch(
        r"(?:(?:halo|hai|hi)\s*,?\s*)?"
        r"(?:apakah\s+)?agm(?:\s+assistant)?\s+aktif"
        r"[?.!]*"
        r"(?:\s+jawab\s+singkat"
        r"(?:\s+dalam\s+bahasa\s+indonesia)?[.!]*)?",
        lower,
    )
    if status_probe:
        return True

    greeting_match = re.match(
        r"^(?:selamat\s+(?:pagi|siang|sore|malam)|"
        r"assalamu['a]?laikum|"
        r"halo|hai|hi|pagi|siang|sore|malam|"
        r"apa\s+kabar)\b",
        lower,
    )
    if not greeting_match:
        return False

    remainder = lower[greeting_match.end():]
    remainder = remainder.strip(" \t,!.:?;:-")

    # A store or assistant name may simply be the addressee of a greeting.
    remainder = re.sub(
        r"^(?:agm(?:\s+assistant)?(?:\s+2)?|admin)\b",
        "",
        remainder,
        count=1,
    )
    remainder = remainder.strip(" \t,!.:?;:-")

    # Repeated salutations remain greetings. Any other follow-up is a real request.
    if re.fullmatch(
        r"(?:selamat\s+)?(?:pagi|siang|sore|malam)|assalamu['a]?laikum",
        remainder,
    ):
        return True

    return not remainder




def is_design_state_followup(prompt: str, active_design_state) -> bool:
    """Detect modifications to an existing design before catalog shortcuts."""
    if not isinstance(active_design_state, dict):
        return False

    if not (active_design_state.get("category") or active_design_state.get("type")):
        return False

    lower = " ".join((prompt or "").casefold().split())
    if not lower:
        return False

    # Explicit catalog browsing/recommendations retain their normal route.
    if is_catalog_recommendation_intent(lower) or is_catalog_listing_intent(lower):
        return False

    change_action = re.search(
        r"\b(?:ubah|mengubah|ganti|gantikan|gantiin|ubahin|"
        r"tambahkan|menambahkan|tambah|tambahin|kurangi|mengurangi|"
        r"hapus|hilangkan|pertahankan|revisi|perbarui|perbaharui|"
        r"sesuaikan|modifikasi|pindahkan|ubah\s+menjadi)\b",
        lower,
    )

    design_field = re.search(
        r"\b(?:warna|material|bahan|rangka|panel|acp|aluminium|alumunium|"
        r"kaca|bentuk|shape|dimensi|ukuran|panjang|lebar|kedalaman|"
        r"tinggi|depth|length|width|height|kompor|sink|wastafel|"
        r"pintu|laci|sekat|rak|finishing|finish|motif|desain|kitchen|dapur)\b",
        lower,
    )

    return bool(change_action and design_field)




def is_design_state_modification_without_state(prompt: str) -> bool:
    """Detect design revisions that reference a previous design but lack its state."""
    lower = " ".join((prompt or "").casefold().split())
    if not lower:
        return False

    has_action = re.search(
        r"\b(?:ubah|mengubah|ganti|gantikan|revisi|perbarui|pertahankan|"
        r"lanjutkan|sesuaikan|tambahkan|hapus|kurangi)\b",
        lower,
    )
    has_design_field = re.search(
        r"\b(?:warna|bentuk|dimensi|ukuran|panjang|lebar|tinggi|kedalaman|"
        r"material|bahan|rangka|panel|acp|kaca|kompor|sink|kitchen\s+set|furniture)\b",
        lower,
    )
    references_previous = re.search(
        r"\b(?:sebelumnya|tadi|desain\s+tersebut|draf\s+tersebut|"
        r"yang\s+saya\s+buat\s+sebelumnya|yang\s+sama|lanjutkan)\b",
        lower,
    )
    return bool(has_action and has_design_field and references_previous)




def is_new_custom_design_request(prompt: str) -> bool:
    """Identify explicit first-time custom design creation requests."""
    lower = " ".join((prompt or "").casefold().split())

    has_creation = re.search(
        r"\b(?:buat|buatkan|membuat|bikin|rancang|merancang)\b",
        lower,
    )
    has_design_term = re.search(
        r"\b(?:draf|draft|desain|rancangan)\b",
        lower,
    )
    has_custom_item = re.search(
        r"\b(?:custom|kitchen\s+set|meja\s+kompor|lemari|etalase|partisi)\b",
        lower,
    )

    return bool(has_creation and has_design_term and has_custom_item)




_DESIGN_MUTATION_ACTION = re.compile(
    r"\b(?:ubah(?:in)?|mengubah|ganti(?:kan|in)?|mengganti|diganti|"
    r"tambahkan|menambahkan|tambah(?:in|kan)?|hapus|menghapus|"
    r"hilangkan|menghilangkan|kurangi|mengurangi|naikkan|turunkan|"
    r"perbesar|perkecil|jadikan|setel|atur|revisi|modifikasi)\b",
    re.IGNORECASE,
)


def _design_clauses(prompt):
    text = str(prompt or "")
    parts = re.split(
        r"[,;.!?\n]+|"
        r"\b(?:dan|serta|tetapi|tapi|namun)\s+"
        r"(?=(?:jangan|tidak|tak|bukan|tetap|pertahankan|biarkan|jaga|"
        r"ubah(?:in)?|mengubah|ganti(?:kan|in)?|mengganti|tambahkan|"
        r"menambahkan|hapus|menghapus|hilangkan|menghilangkan|kurangi|"
        r"mengurangi|naikkan|turunkan|perbesar|perkecil|jadikan|setel|"
        r"atur|revisi|modifikasi)\b)",
        text,
        flags=re.IGNORECASE,
    )
    return [part.strip().casefold() for part in parts if part.strip()]


def _design_action_is_negated(clause, action_match):
    prefix = clause[:action_match.start()].rstrip()
    return bool(re.search(
        r"\b(?:jangan|tidak|tak|bukan|tanpa|hindari|dilarang)"
        r"(?:\s+\w+){0,2}\s*$",
        prefix,
        re.IGNORECASE,
    ))


def _design_field_action(prompt, patterns):
    """Accept only positive change actions that target a field in the same clause."""
    for clause in _design_clauses(prompt):
        for action in _DESIGN_MUTATION_ACTION.finditer(clause):
            if _design_action_is_negated(clause, action):
                continue
            if any(
                re.search(pattern, clause, re.IGNORECASE)
                for pattern in patterns
            ):
                return action.group(0).casefold()
    return None


def _dimension_patterns(dimension):
    return {
        "length": (r"\bsisi\s*a\b", r"\bpanjang\b", r"\blength\b"),
        "width": (r"\bsisi\s*b\b", r"\blebar\b", r"\bwidth\b"),
        "depth": (r"\bkedalaman\b", r"\bdepth\b"),
        "height": (r"\btinggi(?:\s+meja)?\b", r"\bheight\b"),
    }[dimension]


def _extract_explicit_dimension(prompt, dimension, target_unit="cm"):
    """Extract the customer's number, preferring the value after 'menjadi'."""
    for clause in _design_clauses(prompt):
        if not _design_field_action(
            clause, _dimension_patterns(dimension)
        ):
            continue

        field_match = None
        for pattern in _dimension_patterns(dimension):
            field_match = re.search(pattern, clause, re.IGNORECASE)
            if field_match:
                break

        if not field_match:
            continue

        tail = clause[field_match.end():]
        value_pattern = r"(\d+(?:[.,]\d+)?)\s*(mm|cm|m)?"
        preferred = re.search(
            r"\b(?:menjadi|jadi|sebesar|ke)\s*" + value_pattern,
            tail,
            re.IGNORECASE,
        )
        if preferred:
            number_match = preferred
        else:
            matches = list(re.finditer(value_pattern, tail, re.IGNORECASE))
            if not matches:
                continue
            number_match = matches[-1]

        try:
            value = float(number_match.group(1).replace(",", "."))
        except (TypeError, ValueError):
            continue

        source_unit = (number_match.group(2) or target_unit or "cm").casefold()
        target = (target_unit or "cm").casefold()
        to_cm = {"mm": 0.1, "cm": 1.0, "m": 100.0}
        to_target = {"mm": 10.0, "cm": 1.0}

        if source_unit not in to_cm or target not in to_target:
            continue

        converted = value * to_cm[source_unit] * to_target[target]
        return int(converted) if converted.is_integer() else converted

    return None


def merge_design_state_with_user_intent(previous, candidate, user_prompt):
    """
    Keep the previous snapshot as the source of truth.
    Accept candidate fields only when the customer explicitly requested them.
    """
    candidate = candidate if isinstance(candidate, dict) else {}
    previous = previous if isinstance(previous, dict) else {}

    if not previous or is_new_custom_design_request(user_prompt):
        result = dict(candidate)
        result.pop("type", None)
        return result

    merged = dict(previous)

    scalar_fields = {
        "subcategory": (r"\bsubkategori\b",),
        "style": (r"\bgaya\b", r"\bstyle\b"),
        "shape": (r"\bbentuk\b", r"\bshape\b", r"\blayout\b", r"\bkonfigurasi\b"),
        "color": (r"\bwarna\b", r"\bcolor\b"),
        "finish": (r"\bfinishing\b", r"\bfinish\b"),
        "capacity": (r"\bkapasitas\b",),
        "sections": (r"\bjumlah\s+(?:pintu|sekat|laci|rak)\b",),
        "notes": (r"\bcatatan\b", r"\bnotes\b"),
    }

    for field, patterns in scalar_fields.items():
        if _design_field_action(user_prompt, patterns) and field in candidate:
            if candidate[field] is not None:
                merged[field] = candidate[field]

    # Update only the material component explicitly targeted by the customer.
    old_material = previous.get("material")
    new_material = candidate.get("material")
    material_patterns = (
        r"\bmaterial\b", r"\bbahan\b", r"\brangka\b", r"\bframe\b",
        r"\bpanel\b", r"\bacp\b", r"\bkaca\b", r"\bglass\b",
        r"\bpermukaan\b", r"\btop\b",
    )

    if _design_field_action(user_prompt, material_patterns) and new_material is not None:
        component_patterns = {
            "frame": (r"\brangka\b", r"\bframe\b"),
            "panel": (r"\bpanel\b", r"\bacp\b"),
            "glass": (r"\bkaca\b", r"\bglass\b"),
            "top": (r"\bpermukaan\b", r"\btop\b"),
        }
        component_targeted = _design_field_action(
            user_prompt,
            (
                r"\brangka\b", r"\bframe\b",
                r"\bpanel\b", r"\bacp\b",
                r"\bkaca\b", r"\bglass\b",
                r"\bpermukaan\b", r"\btop\b",
            ),
        )
        generic_action = (
            _design_field_action(
                user_prompt, (r"\bmaterial\b", r"\bbahan\b")
            )
            if not component_targeted else None
        )

        if isinstance(new_material, dict):
            if isinstance(old_material, dict):
                material = dict(old_material)
            elif isinstance(old_material, str) and old_material.strip():
                # Preserve legacy material without assuming its component.
                material = {"primary": old_material.strip()}
            else:
                material = {}

            for key, value in new_material.items():
                if value in (None, ""):
                    continue

                normalized_key = str(key).casefold()
                patterns = component_patterns.get(
                    normalized_key,
                    (rf"\b{re.escape(normalized_key)}\b",),
                )

                if generic_action or _design_field_action(user_prompt, patterns):
                    material[key] = value

            if material:
                merged["material"] = material

        elif generic_action:
            # Generic material replacement remains backward-compatible.
            merged["material"] = new_material

    # A color change on an ACP panel may also update the panel material label.
    panel_color_action = any(
        _design_field_action(clause, (r"\bwarna\b", r"\bcolor\b"))
        and re.search(r"\b(?:panel|acp)\b", clause, re.IGNORECASE)
        for clause in _design_clauses(user_prompt)
    )
    if (
        panel_color_action
        and isinstance(merged.get("material"), dict)
        and isinstance(new_material, dict)
        and new_material.get("panel") is not None
    ):
        material = dict(merged["material"])
        material["panel"] = new_material["panel"]
        merged["material"] = material

    # Preserve existing requirements unless a feature change was requested.
    requirement_patterns = (
        r"\bfitur\b", r"\bkebutuhan\b", r"\bkompor\b", r"\bsink\b",
        r"\bwastafel\b", r"\bwestafel\b", r"\boven\b", r"\bmicrowave\b",
        r"\bstop\s*kontak\b", r"\blaci\b", r"\brak\b",
    )
    requirement_action = _design_field_action(user_prompt, requirement_patterns)
    if requirement_action and isinstance(candidate.get("requirements"), list):
        new_items = candidate["requirements"]
        old_items = previous.get("requirements")
        old_items = old_items if isinstance(old_items, list) else []

        if requirement_action.startswith(("tambah", "menambahkan")):
            combined = list(old_items)
            for item in new_items:
                if item not in combined:
                    combined.append(item)
            merged["requirements"] = combined
        else:
            merged["requirements"] = list(new_items)

    # Only dimensions explicitly targeted by a change instruction may change.
    old_dims = previous.get("dimensions")
    new_dims = candidate.get("dimensions")
    old_dims = old_dims if isinstance(old_dims, dict) else {}
    new_dims = new_dims if isinstance(new_dims, dict) else {}
    dimensions = dict(old_dims)

    legacy_keys = {
        "length": "width",
        "width": "depth",
        "height": "height",
    }

    for dimension in ("length", "width", "depth", "height"):
        if not _design_field_action(
            user_prompt, _dimension_patterns(dimension)
        ):
            continue

        value = new_dims.get(dimension)
        if value is None and dimension in legacy_keys:
            value = candidate.get(legacy_keys[dimension])

        explicit_value = _extract_explicit_dimension(
            user_prompt,
            dimension,
            str(old_dims.get("unit") or "cm"),
        )
        if explicit_value is not None:
            value = explicit_value

        if value is not None:
            dimensions[dimension] = value

    if _design_field_action(user_prompt, (r"\bsatuan\b", r"\bunit\b")):
        if new_dims.get("unit") in ("cm", "mm"):
            dimensions["unit"] = new_dims["unit"]

    if dimensions:
        merged["dimensions"] = dimensions

    # Never let legacy top-level numbers bypass the field-level guard.
    merged.pop("width", None)
    merged.pop("depth", None)
    merged.pop("height", None)
    merged.pop("type", None)
    return merged


def design_state_core_changed(previous, updated):
    """Compare customer-facing fields, excluding version and visualization."""
    ignored = {"version", "visualization"}
    before = {
        key: value for key, value in (previous or {}).items()
        if key not in ignored
    }
    after = {
        key: value for key, value in (updated or {}).items()
        if key not in ignored
    }
    return before != after


def is_design_state_summary_query(prompt):
    lower = " ".join((prompt or "").casefold().split())

    wants_summary = bool(re.search(
        r"\b(?:sebut(?:kan)? kembali|menyebut kembali|ingatkan|"
        r"rangkuman|ringkasan|ringkas)\b|"
        r"\bapa\s+(?:saja\s+)?(?:ukuran|spesifikasi|detail)\b",
        lower,
    ))
    has_design_detail = bool(re.search(
        r"\b(?:desain|rancangan|ukuran|spesifikasi|material|bahan|"
        r"bentuk|dimensi|fitur)\b",
        lower,
    ))

    change_targets = (
        (r"\bwarna\b", r"\bcolor\b"),
        (r"\bpanjang\b", r"\bsisi\s*a\b", r"\bsisi\s*b\b"),
        (r"\blebar\b", r"\bkedalaman\b", r"\btinggi\b"),
        (r"\bmaterial\b", r"\bbahan\b", r"\brangka\b", r"\bpanel\b"),
        (r"\bfitur\b", r"\bkompor\b", r"\bsink\b", r"\bwastafel\b"),
        (r"\bbentuk\b", r"\bshape\b"),
    )
    is_actual_change = any(
        _design_field_action(prompt, patterns)
        for patterns in change_targets
    )

    return wants_summary and has_design_detail and not is_actual_change


def build_design_state_summary(state):
    """Produce a deterministic summary from the stored design snapshot."""
    if not isinstance(state, dict):
        return "Spesifikasi desain belum tersedia."

    labels = {
        "kitchen_set": "Kitchen Set",
        "dining_table": "Meja Makan",
        "wardrobe": "Lemari Pakaian",
        "sofa": "Sofa",
        "tv_cabinet": "Meja TV",
        "chair": "Kursi",
        "table": "Meja",
    }
    category = str(state.get("category") or state.get("type") or "other")
    lines = [
        "Berikut spesifikasi "
        + labels.get(category, category.replace("_", " ").title())
        + " yang tersimpan:"
    ]

    shape = state.get("shape")
    if shape:
        lines.append(f"- Bentuk: {shape}")

    dims = state.get("dimensions")
    dims = dims if isinstance(dims, dict) else {}
    unit = dims.get("unit") or "cm"
    is_l = bool(re.search(r"\bl(?:[- ]?shape)?\b", str(shape or ""), re.I))

    for key, label in (
        ("length", "Sisi A" if is_l else "Panjang"),
        ("width", "Sisi B" if is_l else "Lebar"),
        ("depth", "Kedalaman"),
        ("height", "Tinggi Meja" if category == "kitchen_set" else "Tinggi"),
    ):
        if dims.get(key) is not None:
            lines.append(f"- {label}: {dims[key]} {unit}")

    material = state.get("material")
    if isinstance(material, dict):
        material_labels = {
            "primary": "Material Utama",
            "frame": "Rangka",
            "panel": "Panel",
            "glass": "Kaca",
            "top": "Permukaan",
        }
        parts = [
            f"{material_labels.get(str(key).casefold(), str(key))}: {value}"
            for key, value in material.items()
            if value not in (None, "")
        ]
        if parts:
            lines.append("- Material: " + "; ".join(parts))
    elif material:
        lines.append(f"- Material: {material}")

    if state.get("color"):
        lines.append(f"- Warna: {state['color']}")
    if state.get("finish"):
        lines.append(f"- Finishing: {state['finish']}")

    requirements = state.get("requirements")
    lines.append(
        "- Fitur / kebutuhan: " + ", ".join(str(x) for x in requirements)
        if isinstance(requirements, list) and requirements
        else "- Fitur / kebutuhan: Belum ditentukan"
    )
    lines.append("Rangkuman ini berasal dari draf tersimpan dan tidak mengubah spesifikasi.")
    return "\n".join(lines)


def is_active_design_price_query(prompt, active_design_state):
    """Separate explicit custom-design quotes from generic product-price queries."""
    if not isinstance(active_design_state, dict):
        return False

    lower = " ".join((prompt or "").casefold().split())
    if not re.search(
        r"\b(?:harga|berapa|biaya|estimasi|ongkos|harganya|biayanya)\b",
        lower,
    ):
        return False

    # Explicit catalog wording must retain the catalog factual route.
    if re.search(r"\bkatalog\b|\bproduk\s+katalog\b", lower):
        return False

    # A design must be explicitly referenced; category alone is not enough.
    return bool(re.search(
        r"\b(?:custom|desain|rancangan)\b|"
        r"\bukuran\s+(?:tersebut|ini|itu|sebelumnya|tadi)\b|"
        r"\bspesifikasi\s+(?:tersebut|ini|itu|sebelumnya|tadi)\b|"
        r"\bberdasarkan\s+(?:ukuran|spesifikasi)\b|"
        r"\b(?:sisi\s+a|sisi\s+b)\b|"
        r"\b(?:ukuran|spesifikasi)\s+yang\s+saya\s+"
        r"(?:sebut|berikan|kirim)\b|"
        r"\bdesain\s+(?:saya|sebelumnya|tadi|tersebut)\b",
        lower,
    ))


def active_design_price_response(state):
    category = str(
        state.get("category") or state.get("type") or "furniture custom"
    ).replace("_", " ")
    shape = state.get("shape")
    shape_text = f" berbentuk {shape}" if shape else ""

    return (
        f"Untuk {category}{shape_text} dengan spesifikasi desain yang sedang "
        "dibahas, harga final perlu dihitung berdasarkan ukuran, material, "
        "warna, dan fitur yang dipilih. Silakan ajukan desain kepada Admin AGM "
        "agar mendapatkan estimasi harga dan konfirmasi pengerjaan. Harga "
        "produk katalog lain tidak dapat dijadikan harga final untuk desain custom ini."
    )



def generate_ai_response(
    user_prompt: str,
    full_prompt: str,
    matched_catalog_items,
    conversation_id: str,
    session_history,
    active_design_state=None,
    catalog_snapshot=None,
) -> str:
    """Route active design changes before catalog shortcuts."""
    products = [item for item, _score in matched_catalog_items]

    # Penutup percakapan tidak memerlukan CTA atau panggilan Hermes.
    if is_gratitude_closing(user_prompt):
        return 'Sama-sama. Silakan lihat-lihat dulu. Semoga menemukan produk yang cocok.'

    has_active_design_state = (
        isinstance(active_design_state, dict)
        and bool(active_design_state.get("category") or active_design_state.get("type"))
    )

    # Answer design recap from the stored snapshot, without a model or catalog call.
    if is_design_state_summary_query(user_prompt):
        if has_active_design_state:
            return build_design_state_summary(active_design_state)
        return (
            "Saya belum menemukan draf desain aktif dalam percakapan ini. "
            "Silakan kirim ulang bentuk, ukuran, material, warna, dan fitur desain "
            "agar saya dapat merangkumnya dengan akurat."
        )

    # A custom quote must not be routed into catalog facts or product cards.
    if (
        has_active_design_state
        and is_active_design_price_query(user_prompt, active_design_state)
    ):
        return active_design_price_response(active_design_state)

    # A revision without its previous snapshot must ask for context, never dump catalog products.
    if (
        is_design_state_modification_without_state(user_prompt)
        and not has_active_design_state
    ):
        print(
            "[AGM Design] previous_design_referenced=True; state_missing; clarification required.",
            flush=True,
        )
        return (
            "Saya bisa membantu merevisi desain tersebut, tetapi draf desain sebelumnya "
            "belum tersedia dalam percakapan ini. Silakan buka percakapan yang memuat draf "
            "tersebut atau kirim ulang ringkasan bentuk, dimensi, material, dan fitur desainnya."
        )

    active_design_followup = is_design_state_followup(
        user_prompt, active_design_state
    )
    new_custom_design = is_new_custom_design_request(user_prompt)

    # New design creation and active design revisions must reach Hermes
    # before catalog listing/fact shortcuts.
    if active_design_followup or new_custom_design:
        route_label = (
            "active_design_followup"
            if active_design_followup
            else "new_custom_design"
        )
        print(
            f"[AGM Design] {route_label}=True; catalog shortcuts bypassed.",
            flush=True,
        )

        laya_advisory_context = build_laya_advisory_context(user_prompt)
        if laya_advisory_context:
            full_prompt = f"{full_prompt}\\n\\n{laya_advisory_context}"

        try:
            design_response = call_hermes_cli(
                full_prompt,
                conversation_id=conversation_id,
                history=session_history,
            )
            return sanitize_hermes_recommendation_block(
                design_response,
                products,
                user_prompt,
            )
        except Exception as hermes_err:
            print(
                f"Hermes design follow-up failed; safe fallback: "
                f"{type(hermes_err).__name__}",
                flush=True,
            )
            return (
                "Maaf, draf desain belum berhasil diperbarui karena layanan "
                "AI sedang mengalami gangguan. Spesifikasi sebelumnya tetap "
                "menjadi acuan; silakan coba kembali."
            )

    # Perbandingan material tidak boleh menjadi daftar katalog.
    if is_material_comparison_query(user_prompt):
        return catalog_material_comparison_response(user_prompt, products)

    # Follow-up kombinasi material harus memakai material dari konteks user,
    # bukan masuk ke jalur fakta bahan yang dapat menampilkan seluruh katalog.
    if is_material_combination_examples_query(user_prompt):
        return catalog_material_combination_response(
            user_prompt,
            products,
            session_history,
        )

    # Greetings bypass Hermes and catalog recommendation logic.
    if is_greeting_intent(user_prompt):
        return (
            "Halo! Saya AGM Assistant. Saya siap membantu Anda mencari "
            "produk dan mendapatkan informasi dari katalog Adi Guna Mandiri. "
            "Ada yang bisa saya bantu?"
        )

    # Correct a previous recommendation count using its original category.
    if is_recommendation_count_correction(user_prompt):
        previous_context = extract_previous_recommendation_context(
            session_history
        )

        if not previous_context:
            return (
                "Saya paham Anda meminta lebih banyak pilihan. "
                "Jenis produk apa yang ingin Anda rekomendasikan, misalnya lemari, "
                "meja, rak, atau etalase?"
            )

        previous_prompt = previous_context["prompt"]
        catalog_source = (
            catalog_snapshot if catalog_snapshot is not None else products
        )

        def has_recommendation_image(item):
            image_url = item.get("image_url")
            if isinstance(image_url, str) and image_url.strip():
                return True
            images = item.get("images")
            return bool(
                isinstance(images, list)
                and images
                and isinstance(images[0], str)
                and images[0].strip()
            )

        matching_candidates = [
            item for item in catalog_source or []
            if isinstance(item, dict)
            and catalog_int_value(item.get("stock")) > 0
            and has_recommendation_image(item)
            and product_matches_catalog_query(item, previous_prompt)
        ]

        candidate_by_id = {
            str(item.get("id")): item
            for item in matching_candidates
            if item.get("id") is not None
        }

        ordered_candidates = []
        seen_candidate_ids = set()

        # Preserve previous recommendations first when still eligible.
        for record in previous_context["recommendations"]:
            if record.get("id") is None:
                continue
            product_id = str(record["id"])
            candidate = candidate_by_id.get(product_id)
            if candidate is not None and product_id not in seen_candidate_ids:
                ordered_candidates.append(candidate)
                seen_candidate_ids.add(product_id)

        # Fill remaining slots from the same original product category.
        for candidate in matching_candidates:
            product_id = str(candidate.get("id"))
            if product_id not in seen_candidate_ids:
                ordered_candidates.append(candidate)
                seen_candidate_ids.add(product_id)

        if not ordered_candidates:
            return (
                "Saya belum menemukan cukup produk yang cocok dan dapat "
                "ditampilkan dari kategori rekomendasi sebelumnya. "
                "Silakan sebutkan kembali jenis produk yang Anda cari."
            )

        # Seed normalization with a real catalog ID, then fill only from
        # eligible products in the same category and current catalog snapshot.
        previous_ids = [
            str(record["id"])
            for record in previous_context["recommendations"]
            if record.get("id") is not None
            and str(record["id"]) in candidate_by_id
        ]
        seed_ids = previous_ids or [str(ordered_candidates[0]["id"])]

        requested_count = extract_requested_recommendation_count(user_prompt)
        available_count = min(requested_count, len(ordered_candidates))

        # Describe the number that can actually be displayed, not the
        # number requested when the catalog has fewer eligible products.
        seed_text = (
            build_recommendation_intro(previous_prompt, available_count)
            + "\n\n```json_product_recommendations\n"
            + json.dumps(
                [{"id": product_id} for product_id in seed_ids],
                ensure_ascii=False,
            )
            + "\n```"
        )

        return normalize_hermes_product_block(
            seed_text,
            ordered_candidates,
            max_recommendations=requested_count,
            user_prompt=previous_prompt,
            preserve_intro=True,
            backfill_recommendations=True,
        )

    # Rank stock/price only within the latest recommendation IDs.
    # This must run before generic catalog listing to prevent full-catalog leakage.
    if is_previous_recommendation_superlative_query(user_prompt):
        previous_context = extract_previous_recommendation_context(
            session_history
        )
        catalog_source = (
            catalog_snapshot if catalog_snapshot is not None else products
        )
        previous_products = extract_previous_recommendation_products(
            session_history,
            catalog_source,
        )

        if not previous_context or not previous_products:
            return (
                "Saya belum dapat menemukan daftar produk yang dimaksud "
                "dari rekomendasi sebelumnya. Silakan kirim ulang daftar "
                "produk agar saya dapat memeriksa stok atau harganya."
            )

        return previous_recommendation_superlative_response(
            user_prompt,
            previous_products,
        )

    # Comparison/selection follow-ups are restricted to the latest recommendation IDs.
    if is_previous_recommendation_comparison_query(user_prompt):
        previous_context = extract_previous_recommendation_context(session_history)
        catalog_source = (
            catalog_snapshot if catalog_snapshot is not None else products
        )
        previous_products = extract_previous_recommendation_products(
            session_history,
            catalog_source,
        )

        if not previous_context or not previous_products:
            return (
                "Saya belum dapat menemukan daftar produk yang dimaksud dari "
                "rekomendasi sebelumnya. Silakan kirim ulang daftar produknya "
                "agar saya dapat membandingkannya secara akurat."
            )

        allowed_fields = (
            "id", "name", "category", "subcategory", "description",
            "material", "dimensions", "length", "width", "depth", "height",
            "door_count", "price", "discount", "stock", "unit",
        )
        scoped_records = [
            {
                key: item[key]
                for key in allowed_fields
                if key in item and item[key] is not None
            }
            for item in previous_products
        ]

        comparison_prompt = (
            "Anda adalah AGM Assistant. Jawab pertanyaan lanjutan tentang "
            "perbandingan/pemilihan produk dari rekomendasi terakhir.\n"
            "BATASAN WAJIB:\n"
            "1. HANYA bahas produk di ALLOWED_PRODUCTS.\n"
            "2. DILARANG memperkenalkan atau menyebut produk katalog lain.\n"
            "3. Gunakan hanya fakta yang tercantum pada data produk.\n"
            "4. Jangan mengarang ukuran, material, jenis pintu, kapasitas, atau harga.\n"
            "5. Bila data tidak cukup untuk menentukan pilihan, jelaskan keterbatasannya.\n"
            "6. Jawab ringkas dalam Bahasa Indonesia.\n\n"
            "PERMINTAAN REKOMENDASI ASLI:\n"
            + str(previous_context.get("prompt") or "")
            + "\n\nALLOWED_PRODUCTS:\n"
            + json.dumps(scoped_records, ensure_ascii=False, default=str)
            + "\n\nPERTANYAAN LANJUTAN:\n"
            + str(user_prompt)
        )

        laya_context = build_laya_advisory_context(user_prompt)
        if laya_context:
            comparison_prompt += "\n\n" + laya_context

        try:
            comparison_response = call_hermes_cli(
                comparison_prompt,
                conversation_id=conversation_id,
                history=[],
            )
        except Exception as comparison_error:
            print(
                "Previous recommendation comparison failed safely: "
                f"{comparison_error}",
                flush=True,
            )
            return build_previous_recommendation_scope_fallback(
                previous_products
            )

        if (
            not comparison_response
            or contains_unlisted_catalog_product_mention(
                comparison_response,
                previous_products,
                catalog_source,
            )
        ):
            return build_previous_recommendation_scope_fallback(
                previous_products
            )

        return str(comparison_response).strip()

    # Follow-up factual questions use the latest recommendation IDs.
    if is_previous_recommendation_fact_query(user_prompt):
        catalog_source = (
            catalog_snapshot if catalog_snapshot is not None else products
        )
        previous_products = extract_previous_recommendation_products(
            session_history,
            catalog_source,
        )

        if previous_products:
            named_catalog_products = match_named_catalog_products(
                user_prompt,
                catalog_source,
            )
            named_previous_products = match_named_catalog_products(
                user_prompt,
                previous_products,
            )

            if named_catalog_products:
                # An explicitly named catalog product can be answered even
                # when it was not part of the previous recommendation cards.
                # Exact catalog matches take precedence over recommendation scope.
                factual_products = named_catalog_products
            else:
                normalized_prompt = " ".join(
                    (user_prompt or "").casefold().split()
                )
                has_product_placeholder = bool(re.search(
                    r"\[[^\]]*(?:nama\s+produk|produk\s+lain)[^\]]*\]",
                    user_prompt or "",
                    re.IGNORECASE,
                ))
                explicitly_outside_scope = has_product_placeholder or bool(re.search(
                    r"\b(?:tidak\s+termasuk|di\s+luar|bukan)\b.{0,120}"
                    r"\b(?:rekomendasi|pilihan|daftar)\b|"
                    r"\b(?:rekomendasi|pilihan|daftar)\b.{0,120}"
                    r"\b(?:tidak\s+termasuk|di\s+luar|bukan)\b",
                    normalized_prompt,
                ))

                if explicitly_outside_scope:
                    return (
                        "Nama produk belum dapat diidentifikasi dari permintaan tersebut. "
                        "Silakan ganti placeholder dengan nama produk yang sebenarnya. "
                        "Saya tidak akan menggantinya dengan produk rekomendasi sebelumnya."
                    )

                # General questions still refer to all previous recommendations.
                factual_products = previous_products

            factual_response = catalog_fact_response(
                user_prompt,
                factual_products,
            )
            if factual_response:
                return factual_response

        return (
            "Saya belum dapat mencocokkan produk yang dimaksud dengan "
            "daftar rekomendasi sebelumnya. Silakan sebutkan nama produknya "
            "agar saya dapat memeriksa informasi katalog yang tepat."
        )

    # Explicit product exclusions must be applied before generic catalog listing.
    if is_catalog_exclusion_stock_query(user_prompt):
        exclusion_catalog = (
            catalog_snapshot if catalog_snapshot is not None else products
        )
        return catalog_exclusion_stock_response(
            user_prompt,
            exclusion_catalog,
        )

    recommendation_intent = is_catalog_recommendation_intent(user_prompt)

    # Broad recommendations need clarification before calling Hermes.
    if (
        recommendation_intent
        and not has_specific_catalog_need(user_prompt)
    ):
        return (
            "Tentu, saya bisa membantu memilih produk AGM. "
            "Agar rekomendasinya relevan, Anda sedang mencari produk "
            "untuk kebutuhan apa, misalnya lemari, meja, rak, etalase, "
            "atau perlengkapan dapur? Jika ada, sebutkan juga ukuran "
            "atau kisaran anggarannya."
        )

    # Explicit catalog-list requests display every matched product.
    # Recommendations retain their independent three-product limit.
    if is_catalog_listing_intent(user_prompt):
        return catalog_listing_response(products)

    # Factual catalog queries remain authoritative.
    # Price/stock fields inside a recommendation must not trigger a full catalog dump.
    if not recommendation_intent:
        factual_response = catalog_fact_response(user_prompt, products)
        if factual_response:
            return factual_response

    requested_recommendation_count = None
    recommendation_products = []
    contextual_recommendation_fallback = False

    if recommendation_intent:
        requested_recommendation_count = (
            extract_requested_recommendation_count(user_prompt)
        )
        recommendation_products = [
            item for item in products
            if catalog_int_value(item.get("stock")) > 0
            and has_contextual_recommendation_image(item)
        ]

        # Supplement short semantic-search results from the full catalog.
        # Keep retrieved candidates first to preserve their relevance order.
        if (
            catalog_snapshot is not None
            and len(recommendation_products) < requested_recommendation_count
        ):
            seen_ids = {
                str(item["id"])
                for item in recommendation_products
                if item.get("id") is not None
            }

            for candidate in catalog_snapshot or []:
                if not isinstance(candidate, dict) or candidate.get("id") is None:
                    continue

                candidate_id = str(candidate["id"])
                if candidate_id in seen_ids:
                    continue
                if catalog_int_value(candidate.get("stock")) <= 0:
                    continue
                if not has_contextual_recommendation_image(candidate):
                    continue
                if not product_matches_catalog_query(candidate, user_prompt):
                    continue

                recommendation_products.append(candidate)
                seen_ids.add(candidate_id)

                if len(recommendation_products) >= requested_recommendation_count:
                    break

        # Only relax a concrete door-count constraint. Product family,
        # explicit subtype/material, stock, and image requirements remain.
        if (
            not recommendation_products
            and extract_door_count(user_prompt) is not None
        ):
            catalog_source = (
                catalog_snapshot if catalog_snapshot is not None else products
            )
            recommendation_products = build_contextual_recommendation_candidates(
                user_prompt,
                catalog_source,
                limit=12,
            )
            contextual_recommendation_fallback = bool(recommendation_products)

            if contextual_recommendation_fallback:
                full_prompt = (
                    full_prompt
                    + "\n\n"
                    + build_contextual_recommendation_context(
                        user_prompt,
                        recommendation_products,
                        requested_recommendation_count,
                    )
                )

    laya_advisory_context = build_laya_advisory_context(user_prompt)
    if laya_advisory_context:
        full_prompt = f"{full_prompt}\n\n{laya_advisory_context}"

    try:
        ai_response_text = call_hermes_cli(
            full_prompt,
            conversation_id=conversation_id,
            history=session_history,
        )
    except Exception as hermes_err:
        print(
            f"Hermes request failed; returning safe service message: {hermes_err}",
            flush=True,
        )
        ai_response_text = (
            "Maaf, AGM Assistant sedang mengalami gangguan saat "
            "mengakses layanan rekomendasi. Silakan coba beberapa saat lagi."
        )

    if recommendation_intent:
        if recommendation_products:
            if contextual_recommendation_fallback:
                selection_match = re.search(
                    r"(?im)^[ \t]*`{0,3}[ \t]*json_product_recommendations\b[^\r\n]*\r?\n"
                    r"([\s\S]*?)(?:^[ \t]*`{3,}[ \t]*(?:\r?\n|$)|\Z)",
                    ai_response_text or "",
                )
                if not selection_match:
                    return (
                        "Produk dengan spesifikasi "
                        f"{extract_door_count(user_prompt)} pintu belum ditemukan "
                        "dengan stok positif dan foto yang dapat ditampilkan. "
                        "Saya belum berhasil memvalidasi pilihan alternatif dari "
                        "katalog. Silakan hubungi CS AGM untuk pemeriksaan lebih lanjut."
                    )

                seed_text = (
                    build_contextual_recommendation_intro(
                        user_prompt,
                        len(recommendation_products),
                    )
                    + "\n\n```json_product_recommendations\n"
                    + selection_match.group(1).strip()
                    + "\n```"
                )
                normalized = normalize_hermes_product_block(
                    seed_text,
                    recommendation_products,
                    max_recommendations=requested_recommendation_count,
                    user_prompt=user_prompt,
                    preserve_intro=True,
                    backfill_recommendations=False,
                )

                normalized_block = re.search(
                    r"```json_product_recommendations\s*(.*?)\s*```",
                    normalized or "",
                    re.DOTALL,
                )
                if not normalized_block:
                    return (
                        "Produk dengan spesifikasi "
                        f"{extract_door_count(user_prompt)} pintu belum ditemukan "
                        "dengan stok positif dan foto yang dapat ditampilkan. "
                        "Saya belum berhasil memvalidasi pilihan alternatif dari "
                        "katalog. Silakan hubungi CS AGM untuk pemeriksaan lebih lanjut."
                    )

                try:
                    validated_records = json.loads(normalized_block.group(1))
                except (json.JSONDecodeError, TypeError):
                    validated_records = []

                if not isinstance(validated_records, list) or not validated_records:
                    return (
                        "Saya belum berhasil memvalidasi alternatif produk dari "
                        "katalog AGM. Silakan hubungi CS AGM untuk pemeriksaan lebih lanjut."
                    )

                return (
                    build_contextual_recommendation_intro(
                        user_prompt,
                        len(validated_records),
                    )
                    + "\n\n```json_product_recommendations\n"
                    + json.dumps(validated_records, ensure_ascii=False)
                    + "\n```"
                )

            ai_response_text = normalize_hermes_product_block(
                ai_response_text,
                recommendation_products,
                max_recommendations=requested_recommendation_count,
                user_prompt=user_prompt,
            )
        else:
            return (
                "Belum ditemukan kecocokan produk yang dapat direkomendasikan "
                "dari data katalog untuk kebutuhan tersebut. Ketersediaan "
                "aktual tetap perlu dikonfirmasi kepada CS AGM."
            )

    if not recommendation_intent:
        ai_response_text = sanitize_hermes_recommendation_block(
            ai_response_text,
            products,
            user_prompt,
        )

    return ai_response_text

def build_recommendation_intro(user_prompt: str, product_count: int) -> str:
    """Write a short recommendation lead-in tailored to the requested product."""
    lower = " ".join((user_prompt or "").casefold().split())

    number_words = {
        1: "satu pilihan",
        2: "dua pilihan",
        3: "tiga pilihan",
        4: "empat pilihan",
        5: "lima pilihan",
    }
    count_label = number_words.get(
        product_count,
        f"{product_count} pilihan",
    )

    requests_lemari = bool(
        re.search(r"\b(?:lemari|wardrobe)\b", lower)
    )
    requests_display = requests_lemari and bool(
        re.search(r"\b(?:toko|pajang(?:an)?|display|etalase)\b", lower)
    )

    if requests_display and "kaca" in lower:
        opening = (
            f"Untuk pajangan toko, berikut {count_label} "
            "lemari kaca dan display dari katalog AGM."
        )
    elif requests_display:
        opening = (
            f"Untuk pajangan toko, berikut {count_label} "
            "lemari dan produk display dari katalog AGM."
        )
    elif requests_lemari:
        opening = (
            f"Berikut {count_label} lemari dari katalog AGM "
            "yang bisa Anda pertimbangkan."
        )
    elif re.search(r"\bmeja\b", lower):
        opening = (
            f"Berikut {count_label} meja dari katalog AGM "
            "yang bisa Anda pertimbangkan."
        )
    elif re.search(r"\brak\b", lower):
        opening = (
            f"Berikut {count_label} rak dari katalog AGM "
            "yang bisa Anda pertimbangkan."
        )
    elif re.search(r"\betalase\b", lower):
        opening = (
            f"Berikut {count_label} etalase dari katalog AGM "
            "yang bisa Anda pertimbangkan."
        )
    else:
        opening = (
            f"Berikut {count_label} produk dari katalog AGM "
            "yang bisa Anda pertimbangkan."
        )

    return (
        opening
        + " Harga dan stok dapat berubah; silakan konfirmasi "
        "ke CS AGM sebelum memesan."
    )


def normalize_hermes_product_block(
    text: str,
    products,
    include_all_if_unselected: bool = False,
    max_recommendations: int | None = None,
    output_block_name: str = "json_product_recommendations",
    user_prompt: str | None = None,
    preserve_intro: bool = False,
    backfill_recommendations: bool = True,
) -> str:
    """Rebuild cards from Hermes selections or explicitly requested factual rows."""
    catalog_by_id = {
        str(item.get("id")): item
        for item in products or []
        if item.get("id") is not None
    }

    selected_products = []
    seen_ids = set()

    def has_recommendation_image(item):
        image_url = item.get("image_url")
        if isinstance(image_url, str) and image_url.strip():
            return True
        images = item.get("images")
        return bool(
            isinstance(images, list)
            and images
            and isinstance(images[0], str)
            and images[0].strip()
        )

    def is_recommendation_eligible(item):
        return (
            catalog_int_value(item.get("stock")) > 0
            and has_recommendation_image(item)
        )

    product_block_pattern = re.compile(
        r"^[ \t]*`{0,3}[ \t]*json_product_(?:recommendations|catalog)\b[^\r\n]*\r?\n"
        r"([\s\S]*?)(?:^[ \t]*`{3,}[ \t]*(?:\r?\n|$)|\Z)",
        re.IGNORECASE | re.MULTILINE,
    )
    block_match = product_block_pattern.search(text or "")

    if block_match:
        try:
            payload = json.loads(block_match.group(1))
            if isinstance(payload, list):
                for recommendation in payload:
                    if not isinstance(recommendation, dict):
                        continue

                    product_id = recommendation.get("id")
                    if product_id is None:
                        continue

                    product_id = str(product_id)
                    if product_id in catalog_by_id and product_id not in seen_ids:
                        candidate = catalog_by_id[product_id]
                        if (
                            max_recommendations is not None
                            and not is_recommendation_eligible(candidate)
                        ):
                            continue
                        selected_products.append(candidate)
                        seen_ids.add(product_id)
                        if (
                            max_recommendations is not None
                            and len(selected_products) >= max_recommendations
                        ):
                            break
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    # If Hermes omitted a usable JSON selection, match catalog names in its prose.
    if not selected_products:
        response_words = " " + " ".join(
            re.findall(r"[a-z0-9]+", (text or "").casefold())
        ) + " "
        matched_names = []

        candidates = sorted(
            products or [],
            key=lambda item: len(str(item.get("name") or "")),
            reverse=True,
        )

        for item in candidates:
            product_id = item.get("id")
            if product_id is not None and str(product_id) in seen_ids:
                continue

            name = " ".join(
                re.findall(r"[a-z0-9]+", str(item.get("name") or "").casefold())
            )
            if not name or f" {name} " not in response_words:
                continue
            if (
                max_recommendations is not None
                and not is_recommendation_eligible(item)
            ):
                continue

            # Avoid counting a shorter name already covered by a longer match.
            if any(name in previous for previous in matched_names):
                continue

            selected_products.append(item)
            matched_names.append(name)
            if product_id is not None:
                seen_ids.add(str(product_id))
            if (
                max_recommendations is not None
                and len(selected_products) >= max_recommendations
            ):
                break

    # Backfill only after Hermes has made at least one valid selection.
    # Keep Hermes choices first; append ranked, eligible catalog candidates.
    # Never manufacture recommendations when Hermes selected nothing.
    if (
        max_recommendations is not None
        and selected_products
        and backfill_recommendations
    ):
        for candidate in products or []:
            if len(selected_products) >= max_recommendations:
                break

            product_id = candidate.get("id")
            if product_id is None:
                continue
            product_id = str(product_id)
            if product_id in seen_ids or not is_recommendation_eligible(candidate):
                continue

            selected_products.append(candidate)
            seen_ids.add(product_id)
            if len(selected_products) >= max_recommendations:
                break

    # Factual catalog responses may explicitly opt in to displaying all matched rows.
    products_for_cards = (
        selected_products
        if selected_products
        else (list(products or []) if include_all_if_unselected else [])
    )

    records = []
    for item in products_for_cards:
        image_url = item.get("image_url") or (
            (item.get("images") or [""])[0]
            if isinstance(item.get("images"), list) else ""
        )
        price = catalog_int_value(item.get("price"))
        discount = catalog_int_value(item.get("discount"))
        records.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "subcategory": item.get("subcategory") or item.get("category"),
            "price": price if price > 0 else None,
            "discount": discount if price > 0 else None,
            "final_price": (
                max(0, price - discount)
                if price > 0 and max(0, price - discount) > 0
                else None
            ),
            "stock": item.get("stock", 0),
            "unit": item.get("unit", "Pcs"),
            "image_url": image_url,
        })

    clean = product_block_pattern.sub("", text or "").strip()

    if max_recommendations is not None:
        if not records:
            # Preserve useful explanation while removing raw catalog price/stock rows.
            safe_lines = [
                line for line in clean.splitlines()
                if not re.search(r"\bRp\s*[\d.]+.*\bstok\b", line, re.IGNORECASE)
            ]
            safe_text = "\n".join(safe_lines).strip()
            return safe_text or (
                "Maaf, AGM Assistant belum dapat memvalidasi produk "
                "yang sesuai dari katalog. Silakan coba dengan kebutuhan "
                "produk yang lebih spesifik atau hubungi CS AGM."
            )
        # Never expose Hermes' raw catalog dump in recommendation responses.
        if not preserve_intro:
            clean = build_recommendation_intro(
                user_prompt or "",
                len(records),
            )

    elif not records:
        return clean

    return (
        clean
        + f"\n\n```{output_block_name}\n"
        + json.dumps(records, ensure_ascii=False)
        + "\n```"
    )


def sanitize_hermes_recommendation_block(text, products, user_prompt):
    """Validate Hermes recommendation cards against the current catalog."""
    if not isinstance(text, str) or not re.search(
        r"(?im)^[ \t]*`{0,3}[ \t]*json_product_recommendations\b",
        text,
    ):
        return text

    return normalize_hermes_product_block(
        text,
        products,
        max_recommendations=extract_requested_recommendation_count(
            user_prompt
        ),
        user_prompt=user_prompt,
        preserve_intro=True,
        backfill_recommendations=False,
    )


def catalog_listing_response(items):
    """Return every matched catalog product without a recommendation limit."""
    if not items:
        return (
            "Saya belum menemukan produk yang cocok dengan kriteria tersebut "
            "di katalog AGM. Coba sebutkan jenis produk atau spesifikasi "
            "yang lebih umum, atau hubungi CS AGM untuk bantuan."
        )

    base_text = (
        f"Saya menemukan **{len(items)} produk** yang sesuai dengan "
        "permintaan Anda di katalog Toko AGM 2.\n\n"
        "Pilih **Detail Produk** untuk melihat informasi produk, atau "
        "**Tanya WA** untuk menghubungi CS AGM."
    )
    return normalize_hermes_product_block(
        base_text,
        items,
        include_all_if_unselected=True,
        output_block_name="json_product_catalog",
    )




def catalog_material_comparison_response(prompt: str, items):
    """Explain material roles and keep combined-material examples together."""
    lower = " ".join((prompt or "").casefold().split())

    material_patterns = {
        "ACP": r"\bacp\b",
        "Kaca": r"\b(?:kaca|riben)\b",
        "Aluminium": r"\balum(?:i|u)nium\b",
        "Keramik": r"\b(?:keramik|porselen|proslen)\b",
        "Kayu": r"\b(?:kayu|triplek|mdf)\b",
        "PVC": r"\bpvc\b",
    }

    material_roles = {
        "ACP": "panel/penutup atau bidang finishing pada bagian furnitur.",
        "Kaca": "bidang bening atau riben untuk bagian display/etalase.",
        "Aluminium": "profil/rangka untuk membentuk konstruksi furnitur.",
        "Keramik": "permukaan atau top meja pada produk tertentu.",
        "Kayu": "material bagian furnitur; penerapan spesifiknya perlu dilihat pada data produk.",
    }

    requested = [
        (label, re.compile(pattern, re.IGNORECASE))
        for label, pattern in material_patterns.items()
        if re.search(pattern, lower)
    ]

    lines = [
        "Berikut gambaran umum fungsi material dalam furnitur. "
        "Peran ini bukan rincian konstruksi terverifikasi untuk setiap produk AGM:"
    ]

    for label, _pattern in requested:
        role = material_roles.get(label)
        if role:
            lines.append(f"- **{label}:** {role}")

    # A product mentioning multiple requested materials is shown once,
    # under a shared combination section, never under each material.
    combination_examples = []
    seen_names = set()

    for item in items or []:
        searchable = " ".join(
            str(item.get(field) or "")
            for field in ("name", "category", "subcategory", "description")
        )

        matched_requested_labels = [
            label
            for label, pattern in requested
            if pattern.search(searchable)
        ]

        name = str(item.get("name") or "").strip()
        if (
            len(requested) >= 2
            and len(matched_requested_labels) == len(requested)
            and name
            and name.casefold() not in seen_names
        ):
            seen_names.add(name.casefold())
            combination_examples.append((name, matched_requested_labels))

        if len(combination_examples) >= 3:
            break

    if combination_examples:
        lines.extend(["", "Contoh kombinasi material yang disebut pada hasil katalog:"])
        for name, labels in combination_examples:
            lines.append(
                f"- **{name}:** catatan katalog menyebut "
                + ", ".join(labels)
                + " bersama."
            )
    else:
        lines.extend([
            "",
            "Belum ditemukan contoh kombinasi material yang dapat dipastikan "
            "dari hasil katalog untuk pertanyaan ini.",
        ])

    lines.extend([
        "",
        "Catatan: pada data katalog yang digunakan Assistant, penyebutan bahan "
        "dibaca dari nama dan deskripsi produk, bukan dari kolom komposisi "
        "material yang terpisah.",
        "Data yang tersedia belum cukup untuk memastikan ketebalan, grade, "
        "konstruksi, kekuatan, ketahanan, atau cara perawatan setiap material. "
        "Untuk spesifikasi produk tertentu, mintalah konfirmasi CS atau staf "
        "teknis AGM.",
    ])

    return "\n".join(lines)




def catalog_material_combination_response(prompt: str, items, session_history):
    """Return at most three unique products that mention every requested material."""
    requested = resolve_material_combination_labels(prompt, session_history)

    if len(requested) < 2:
        return (
            "Bisa saya carikan. Material apa saja yang ingin Anda kombinasikan, "
            "misalnya ACP, kaca, dan aluminium?"
        )

    requested_patterns = [
        (label, MATERIAL_FOLLOWUP_PATTERNS[label])
        for label in requested
    ]

    matching_products = []
    card_eligible_products = []
    seen_names = set()
    seen_ids = set()

    for item in items or []:
        searchable = " ".join(
            str(item.get(field) or "")
            for field in ("name", "category", "subcategory", "description")
        )

        if not all(
            re.search(pattern, searchable, re.IGNORECASE)
            for _label, pattern in requested_patterns
        ):
            continue

        name = str(item.get("name") or "").strip()
        if not name:
            continue

        normalized_name = name.casefold()
        product_id = str(item.get("id") or "").strip()

        if normalized_name in seen_names:
            continue
        if product_id and product_id in seen_ids:
            continue

        seen_names.add(normalized_name)
        if product_id:
            seen_ids.add(product_id)

        matched_labels = extract_catalog_material_labels(searchable)
        candidate = dict(item)

        # Support the catalog's secondary image array without inventing URLs.
        image_url = candidate.get("image_url")
        if not image_url:
            images = candidate.get("images")
            if isinstance(images, list):
                image_url = next(
                    (
                        value.strip()
                        for value in images
                        if isinstance(value, str) and value.strip()
                    ),
                    "",
                )
        candidate["image_url"] = image_url or ""

        candidate["_matched_material_labels"] = matched_labels
        matching_products.append(candidate)

        if (
            catalog_int_value(candidate.get("stock")) > 0
            and bool(candidate["image_url"])
        ):
            card_eligible_products.append(candidate)

    if not matching_products:
        return (
            "Saya belum menemukan produk dalam hasil katalog yang mencantumkan "
            "seluruh kombinasi material "
            + ", ".join(requested)
            + " secara bersamaan. Anda dapat menyebutkan kombinasi material "
              "lain untuk saya periksa."
        )

    # Prefer products eligible for cards. If none qualify, retain up to three
    # grounded textual examples without creating unsupported product cards.
    selected = (
        card_eligible_products[:3]
        if card_eligible_products
        else matching_products[:3]
    )

    lines = [
        "Ada. Berikut contoh produk AGM yang pada nama atau deskripsi "
        "katalognya mencantumkan seluruh material yang Anda tanyakan:"
    ]

    for product in selected:
        labels = product["_matched_material_labels"]
        lines.append(
            f"- **{product['name']}** — catatan katalog menyebut "
            + ", ".join(labels)
            + "."
        )

    lines.extend([
        "",
        "Catatan: penyebutan material berasal dari nama atau deskripsi katalog, "
        "bukan dari kolom komposisi material terpisah. Detail konstruksi setiap "
        "produk tetap perlu dikonfirmasi kepada staf teknis AGM.",
    ])

    response = "\n".join(lines)

    if card_eligible_products:
        # Only the exact textual selections are passed to the card normalizer.
        return normalize_hermes_product_block(
            response,
            selected,
            max_recommendations=3,
            user_prompt=prompt,
            preserve_intro=True,
        )

    response += (
        "\n\nKartu produk belum dapat ditampilkan karena produk yang cocok "
        "belum memenuhi syarat stok positif dan foto katalog."
    )
    return response


def catalog_fact_response(prompt: str, items):
    """Answer explicit catalog facts from Supabase, not model guesses."""
    if not items:
        return None
    lower = prompt.lower()
    if not any(word in lower for word in ("harga", "stok", "subkategori", "deskripsi", "bahan", "material")):
        return None
    lines = []
    for item in items:
        name = item.get("name", "Produk")
        price = catalog_int_value(item.get("price"))
        discount = catalog_int_value(item.get("discount"))
        final_price = max(0, price - discount)
        formatted_price = f"{final_price:,.0f}".replace(",", ".")
        if "harga" in lower:
            if price <= 0:
                price_text = "harga belum tercatat atau belum tersedia di katalog"
            elif final_price > 0:
                price_text = f"harga referensi katalog Rp {formatted_price}"
            elif discount > 0:
                original_formatted = f"{price:,.0f}".replace(",", ".")
                discount_formatted = f"{discount:,.0f}".replace(",", ".")
                price_text = (
                    f"harga dasar katalog Rp {original_formatted} dengan "
                    f"diskon tercatat Rp {discount_formatted}; nominal akhir "
                    "perlu dikonfirmasi CS"
                )
            else:
                price_text = f"harga referensi katalog Rp {formatted_price}"
            lines.append(
                f"- **{name}**: {price_text} "
                f"(perlu konfirmasi CS); stok tercatat "
                f"{item.get('stock', 0)} {item.get('unit', 'Pcs')} "
                f"(belum dikonfirmasi CS)."
            )
        elif "stok" in lower:
            lines.append(
                f"- **{name}**: stok referensi katalog tercatat "
                f"{item.get('stock', 0)} {item.get('unit', 'Pcs')} "
                f"(belum dikonfirmasi CS)."
            )
        elif "subkategori" in lower:
            lines.append(f"- **{name}**: subkategori {item.get('subcategory') or item.get('category') or 'belum tercatat'}.")
        else:
            lines.append(f"- **{name}**: {item.get('description') or 'Deskripsi/material belum tercatat di katalog.'}")
    base_text = (
        "\n".join(lines)
        + "\n\nCatatan: angka di atas merupakan referensi dari data katalog "
          "dan belum merupakan konfirmasi kondisi terkini. "
          "Mohon hubungi CS AGM untuk memastikan harga final, diskon, "
          "ketersediaan stok, dan detail produk sebelum melakukan pemesanan."
    )
    return normalize_hermes_product_block(
        base_text,
        items,
        include_all_if_unselected=True,
        output_block_name="json_product_catalog",
    )


def call_hermes_cli(prompt: str, conversation_id: str = None, history=None) -> str:
    """Call Hermes gateway with durable AGM session context."""
    base_url = (os.environ.get("HERMES_API_URL") or "http://hermes-gateway:8642").strip().rstrip("/")
    api_key = os.environ.get("HERMES_API_KEY", "").strip()
    model = os.environ.get("HERMES_MODEL", "my-combo").strip() or "my-combo"

    messages = [
        {"role": "system", "content": SYSTEM_CONSULTANT_INSTRUCTION},
    ]

    # Only include heavy project context when the query is specifically about project/codebase architecture
    lower_prompt = prompt.lower()
    if any(k in lower_prompt for k in ("codebase", "arsitektur", "architecture", "skema database", "endpoint api", "migrasi supabase")):
        messages.append({"role": "system", "content": load_project_context()})

    messages.extend((history or [])[-8:])
    messages.append({"role": "user", "content": prompt})

    payload = json.dumps({"model": model, "messages": messages, "stream": False}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if conversation_id:
        headers.update({"X-Hermes-Session-Id": conversation_id, "X-Hermes-Session-Key": f"agm-2:{conversation_id}"})
    endpoint = f"{base_url}/v1/chat/completions"
    try:
        request = urllib.request.Request(endpoint, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=120) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
        choice = (data.get("choices") or [{}])[0]
        content = choice.get("message", {}).get("content", "")
        if isinstance(content, list):
            content = "".join(str(part.get("text", "")) for part in content if isinstance(part, dict))
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError(f"Hermes runtime returned empty content (finish_reason={choice.get('finish_reason')})")
        return content.strip()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Hermes runtime HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Hermes runtime unavailable at {endpoint}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError("Hermes runtime returned invalid JSON") from exc


def parse_9router_sse(raw_text: str) -> str:
    """Extract assistant text from OpenAI-compatible SSE; reject empty/error streams."""
    content_parts = []
    stream_error = None
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if event.get("error"):
            stream_error = event["error"].get("message", str(event["error"])) if isinstance(event["error"], dict) else str(event["error"])
            continue
        choice = (event.get("choices") or [{}])[0]
        delta = choice.get("delta") or {}
        text = delta.get("content") or choice.get("message", {}).get("content", "")
        if isinstance(text, str):
            content_parts.append(text)
    result = "".join(content_parts).strip()
    if not result:
        raise RuntimeError(f"9Router SSE empty assistant content{f': {stream_error}' if stream_error else ''}")
    return result


def _read_9router_response(resp) -> str:
    """Read and classify one 9Router response without parsing blindly."""
    try:
        status = getattr(resp, "status", None)
        headers = getattr(resp, "headers", {})
        content_type = headers.get("Content-Type", "") if hasattr(headers, "get") else ""
        raw_bytes = resp.read()
        raw_text = raw_bytes.decode("utf-8", errors="replace")
        head = raw_text[:120].replace("\n", " ").replace("\r", " ")
        print(f"[{time.strftime('%H:%M:%S')}] [9ROUTER DIAG] status={status} content_type={content_type} body_len={len(raw_bytes)} head={head!r}")
        if status != 200 or not raw_text.strip():
            return ""
        return raw_text
    except Exception as read_err:
        print(f"[{time.strftime('%H:%M:%S')}] [9ROUTER DIAG] read failed: {read_err}")
        return ""

def analyze_furniture_visualization_9router(image_url: str, user_prompt: str, current_design_state: dict) -> str:
    """Calls 9Router Vision API (ag/gemini-3.8-flash-high) to inspect furniture visualization objectively."""
    try:
        nine_router_base = os.environ.get('NINE_ROUTER_BASE_URL', 'http://host.docker.internal:20128/v1').strip().rstrip('/')
        nine_router_key = os.environ.get('NINE_ROUTER_API_KEY', '')
        nine_router_vision_model = os.environ.get('NINE_ROUTER_VISION_MODEL', 'ag/gemini-3.8-flash-high')

        system_instruction = (
            "You are the visual inspection and product detail component of AGM Assistant for CV Adi Guna Mandiri (AGM 2) Ketapang. "
            "Analyze the provided AGM furniture image thoroughly and objectively: "
            "1. Read any visible text, labels, or dimension stickers in the photo (e.g. '180x180', 'UK 90', '150 x 40', '120 cm', '2 meter'). "
            "2. Count number of doors, drawers, sections, and identify door mechanism (sliding/sleding vs swing). "
            "3. Identify visible materials (aluminium frame color, ACP panels, glass types: riben/clear/decorative sticker, ceramic porcelain top, sink, wheels). "
            "4. Analyze proportions and physical dimensions, noting how they can adapt dynamically to customer room requirements. "
            f"Reference design state: {json.dumps(current_design_state or {})}. "
            f"User query/feedback: '{user_prompt}'. "
            "Return concise structured observations covering: 'visible_dimensions_and_stickers', 'structure_and_doors', 'materials', 'dynamic_adaptation_recommendations'."
        )

        payload = {
            "model": nine_router_vision_model,
            "stream": False,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": system_instruction},
                        {"type": "image_url", "image_url": {"url": image_url}}
                    ]
                }
            ]
        }

        data_bytes = json.dumps(payload).encode('utf-8')
        headers = {
            "Content-Type": "application/json"
        }
        if nine_router_key:
            headers["Authorization"] = f"Bearer {nine_router_key}"

        req = urllib.request.Request(
            f"{nine_router_base}/chat/completions",
            data=data_bytes,
            headers=headers,
            method="POST"
        )

        with urllib.request.urlopen(req, timeout=60) as resp:
            content_type = (resp.headers.get("Content-Type", "") if hasattr(resp, "headers") else "")
            raw_text = _read_9router_response(resp)
            if not raw_text or not raw_text.strip():
                print(f"[{time.strftime('%H:%M:%S')}] Warning: 9Router Vision empty response body")
                return ""

            if "text/event-stream" in content_type.lower() or "data:" in raw_text:
                return parse_9router_sse(raw_text)
            parsed_res = json.loads(raw_text)
            content = parsed_res.get('choices', [{}])[0].get('message', {}).get('content', '')
            if not isinstance(content, str) or not content.strip():
                raise RuntimeError("9Router JSON empty assistant content")
            return content.strip()

    except Exception as vision_err:
        print(f"[{time.strftime('%H:%M:%S')}] Warning: 9Router Vision analysis skipped/failed: {vision_err}")
        return ""

def load_conversation_history(conversation_id: str, current_job_id: str, limit: int = 12):
    """Load real prior turns so Hermes sees durable AGM session memory."""
    try:
        result = (supabase.from_("ai_jobs")
            .select("message,response,created_at")
            .eq("conversation_id", conversation_id)
            .eq("status", "completed")
            .neq("id", current_job_id)
            .order("created_at", desc=True)
            .limit(limit)
            .execute())
        turns = []
        for row in reversed(result.data or []):
            message = row.get("message") or ""
            try:
                parsed = json.loads(message) if message.startswith("{") else None
                message = parsed.get("text", message) if isinstance(parsed, dict) else message
            except (TypeError, json.JSONDecodeError):
                pass
            if message:
                turns.append({"role": "user", "content": str(message)})
            if row.get("response"):
                turns.append({"role": "assistant", "content": str(row["response"])})
        return turns[-limit * 2:]
    except Exception as exc:
        print(f"[{time.strftime('%H:%M:%S')}] Conversation memory read warning: {exc}")
        return []




def infer_canonical_design_category(raw_category, user_prompt="", previous_state=None):
    """Infer furniture category from AI output, prompt, and previous state."""
    previous = previous_state if isinstance(previous_state, dict) else {}
    raw = str(raw_category or "").strip().lower()

    # Respect an explicit, recognizable category from the model.
    if "kitchen" in raw or "dapur" in raw:
        return "kitchen_set"
    if "meja makan" in raw or "dining" in raw:
        return "dining_table"
    if "lemari" in raw or "wardrobe" in raw:
        return "wardrobe"
    if "sofa" in raw:
        return "sofa"
    if "tv" in raw or "credenza" in raw:
        return "tv_cabinet"
    if "kursi" in raw or "chair" in raw:
        return "chair"
    if raw in {"table", "meja"}:
        return "table"

    # If category is missing or generic, use prompt and previous design.
    previous_text = " ".join([
        str(previous.get("category") or ""),
        str(previous.get("subcategory") or ""),
        str(previous.get("shape") or ""),
        str(previous.get("material") or ""),
        str(previous.get("notes") or ""),
        " ".join(str(x) for x in previous.get("requirements", []))
        if isinstance(previous.get("requirements"), list) else ""
    ])

    context = f"{user_prompt or ''} {previous_text}".lower()

    if any(term in context for term in ("kitchen", "dapur", "kompor", "sink")):
        return "kitchen_set"
    if "meja makan" in context or "dining" in context:
        return "dining_table"
    if "lemari" in context or "wardrobe" in context:
        return "wardrobe"
    if "sofa" in context:
        return "sofa"
    if "tv cabinet" in context or "credenza" in context:
        return "tv_cabinet"
    if "kursi" in context or "chair" in context:
        return "chair"
    if "meja" in context or "table" in context:
        return "table"

    return "other"


def extract_json_design_state_block(response_text: str):
    """Extract fenced or plain json_design_state and normalize its type alias.

    Returns (parsed_object, (start, end)).
    The span includes the marker and JSON payload, plus closing fence if present.
    """
    if not isinstance(response_text, str):
        return None, None

    fenced_match = re.search(
        r"```json_design_state[ \t]*(?:\r?\n)?",
        response_text,
    )

    if fenced_match:
        marker = fenced_match
        is_fenced = True
    else:
        marker = re.search(
            r"(?m)^[ \t]*json_design_state[ \t]*\r?\n",
            response_text,
        )
        is_fenced = False

    if not marker:
        return None, None

    payload_start = marker.end()
    closing_fence = (
        response_text.find("```", payload_start)
        if is_fenced else -1
    )
    payload_end = (
        closing_fence
        if closing_fence >= 0
        else len(response_text)
    )

    payload = response_text[payload_start:payload_end]
    leading_whitespace = len(payload) - len(payload.lstrip())
    json_text = payload[leading_whitespace:]

    parsed, consumed = json.JSONDecoder().raw_decode(json_text)

    # A fenced state block must contain JSON only.
    if is_fenced and json_text[consumed:].strip():
        raise ValueError("Unexpected content inside json_design_state fence")

    json_end = payload_start + leading_whitespace + consumed
    block_end = (
        closing_fence + 3
        if is_fenced and closing_fence >= 0
        else json_end
    )

    if isinstance(parsed, dict):
        category = parsed.get("category") or parsed.get("type")
        if category:
            parsed["category"] = category
        parsed.pop("type", None)

    return parsed, (marker.start(), block_end)


def process_ai_job(job):
    job_id = job['id']
    conversation_id = job['conversation_id']
    raw_message = job['message']
    incoming_design_state = job.get('design_state')

    user_prompt = raw_message
    attachment_info = None

    try:
        if raw_message.startswith('{'):
            parsed = json.loads(raw_message)
            if isinstance(parsed, dict):
                if 'text' in parsed:
                    user_prompt = parsed['text']
                if 'attachment' in parsed:
                    attachment_info = parsed['attachment']
                if 'currentDesignState' in parsed and parsed['currentDesignState']:
                    incoming_design_state = parsed['currentDesignState']
    except Exception:
        pass

    design_followup = is_design_state_followup(
        user_prompt,
        incoming_design_state,
    )
    print(
        f"[{time.strftime('%H:%M:%S')}] Processing job {job_id} "
        f"for session {conversation_id}: '{user_prompt[:50]}...' "
        f"active_design_followup={design_followup}",
        flush=True,
    )
    session_history = load_conversation_history(conversation_id, job_id)



    try:
        # Check if job was cancelled before execution starts
        status_check = supabase.from_("ai_jobs").select("status, error").eq("id", job_id).maybe_single().execute()
        if status_check.data:
            st = status_check.data.get("status")
            err = status_check.data.get("error")
            if st == "cancelled" or (st == "failed" and err == "job_cancelled_by_user"):
                print(f"[{time.strftime('%H:%M:%S')}] Job {job_id} was cancelled before worker execution. Aborting.")
                return

        attachment_prefix = ""
        if attachment_info and attachment_info.get('storage_url'):
            url = attachment_info['storage_url']
            filename = attachment_info.get('filename', 'attachment')
            mime_type = attachment_info.get('mime_type', 'application/octet-stream')
            source_type = attachment_info.get('source', 'furniture_reference')

            is_image_attachment = any(mime_type.lower().startswith(p) for p in ['image/jpeg', 'image/png', 'image/webp']) or any(filename.lower().endswith(ext) for ext in ['.jpg', '.jpeg', '.png', '.webp'])

            if is_image_attachment:
                print(f"[{time.strftime('%H:%M:%S')}] Customer image attachment ({source_type}) detected. Calling 9Router Vision...")
                header_tag = "[ROOM VISUAL ANALYSIS]" if source_type == 'room_photo' else "[FURNITURE REFERENCE ANALYSIS]" if source_type == 'furniture_reference' else "[DESIGN INSPIRATION ANALYSIS]"
                img_vision_res = analyze_furniture_visualization_9router(url, f"Analyze this customer uploaded image ({source_type}). {user_prompt}", incoming_design_state)
                if img_vision_res:
                    attachment_prefix = f"{header_tag}\nFilename: {filename}\nSource: {source_type}\nVisual Analysis: {img_vision_res}\n[END ATTACHMENT]\n\n"
                else:
                    attachment_prefix = f"{header_tag}\nFilename: {filename}\nSource: {source_type}\n[Image URL: {url}]\n[END ATTACHMENT]\n\n"
            else:
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req) as resp:
                    file_bytes = resp.read()
                extracted_text = extract_file_content(file_bytes, filename, mime_type)
                attachment_prefix = normalize_attachment_context(filename, mime_type, extracted_text) + "\n\n"

        # Vision Pipeline Execution Guard (Trigger Vision ONLY if active visualization image exists AND prompt implies visual feedback)
        vision_context = ""
        active_img_url = (incoming_design_state or {}).get('visualization', {}).get('imageUrl')

        # Check if prompt contains visual feedback indicators (leg, color, proportion, shape, appearance, etc.)
        prompt_lower = user_prompt.lower()
        is_explicit_dim = any(k in prompt_lower for k in ['panjang', 'lebar', 'tinggi', 'kedalaman', 'cm', 'mm', 'ukuran'])
        visual_keywords = ['kaki', 'warna', 'proporsi', 'bentuk', 'terlalu besar', 'terlalu kecil', 'terlalu terang', 'terlalu gelap', 'desainnya', 'kelihatan', 'tampak', 'elegan']
        is_visual_feedback = any(vk in prompt_lower for vk in visual_keywords) and not is_explicit_dim

        if active_img_url and is_visual_feedback:
            print(f"[{time.strftime('%H:%M:%S')}] Active visualization image detected. Triggering 9Router Vision analysis...")
            vision_result = analyze_furniture_visualization_9router(active_img_url, user_prompt, incoming_design_state)
            if vision_result:
                vision_context = f"[9ROUTER VISION MODEL INSPECTION RESULT]\n{vision_result}\n(Gunakan hasil analisis visual ini sebagai panduan konteks visual produk untuk menjawab umpan balik customer).\n\n"

        # Construct Previous State Prompt Context
        state_context = ""
        if incoming_design_state and isinstance(incoming_design_state, dict) and incoming_design_state.get('category'):
            state_context = f"[CURRENT DESIGN STATE IN SESSION]\n```json\n{json.dumps(incoming_design_state, indent=2)}\n```\n(Gunakan state ini sebagai rujukan utama. Jika user melakukan perubahan kecil, pertahankan seluruh field lain dan naikkan version +1).\n\n"
        else:
            state_context = "[CURRENT DESIGN STATE IN SESSION]\n(Belum ada draf desain aktif. Jangan mengarang desain kecuali user meminta membuat custom furniture).\n\n"

        catalog_context = "[KATALOG SUPABASE - DATA REAL-TIME]\n"
        top_product_image_url = None
        top_product_name = None
        catalog_items = []
        matched_catalog_items = []
        try:
            # Fetch all active products (price > 0 or stock > 0) to maximize coverage
            catalog_page_size = 500
            catalog_offset = 0
            catalog_items = []

            while True:
                catalog_res = supabase.from_("products").select(
                    "id,name,category,subcategory,description,price,discount,stock,unit,image_url,images,arrival_type"
                ).order("created_at", desc=True).order("id").range(
                    catalog_offset, catalog_offset + catalog_page_size - 1
                ).execute()

                catalog_page = catalog_res.data or []
                if not catalog_page:
                    break

                catalog_items.extend(catalog_page)
                catalog_offset += len(catalog_page)


            # Filter out placeholder/empty products
            catalog_items = [
                it for it in catalog_items
                if it.get("name") and it.get("name", "").strip() not in ("", "-", " ")
            ]

            # Improved keyword scoring: normalize and match on multiple fields
            def normalize_text(text: str) -> str:
                return " ".join(text.lower().split())

            user_norm = normalize_text(user_prompt)
            user_tokens = [t for t in user_norm.split() if len(t) >= 2]

            def score_item(item):
                if not user_tokens:
                    return 0
                searchable = normalize_text(" ".join([
                    str(item.get("name", "")),
                    str(item.get("category", "")),
                    str(item.get("subcategory", "")),
                    str(item.get("description", "")),
                    str(item.get("arrival_type", "")),
                ]))
                score = 0
                for token in user_tokens:
                    if token in searchable:
                        score += 3
                    elif len(token) >= 4:
                        # partial match on word prefixes
                        for word in searchable.split():
                            if word.startswith(token[:4]):
                                score += 1
                                break
                return score

            ranked_items = sorted(catalog_items, key=lambda it: (score_item(it), it.get("stock", 0)), reverse=True)
            broad_catalog_query = (
                not has_catalog_product_scope(user_prompt)
                and (
                    any(k in user_norm for k in (
                        "harga", "stok", "produk yang tersedia", "katalog"
                    ))
                    or is_catalog_listing_intent(user_prompt)
                )
            )
            custom_query = any(k in user_norm for k in ("custom", "pesanan furniture", "pesanan mebel"))

            def query_relevant(item):
                # Keep custom-order requests out of ordinary catalog matching.
                if custom_query:
                    return False

                # Product-family constraints, including kitchen/dapur,
                # are evaluated independently for each comparison side.
                return product_matches_catalog_query(item, user_prompt)
            if design_followup:
                matched_catalog_items = []
                has_catalog_match = False
                top_items = []
                print(
                    "[AGM Design] catalog candidates suppressed for active design follow-up.",
                    flush=True,
                )
            elif is_material_combination_examples_query(user_prompt):
                # "Bahan tersebut" may not repeat the materials in the latest
                # turn. Preserve all fetched catalog rows for exact filtering.
                matched_catalog_items = build_material_combination_candidate_pool(catalog_items)
                has_catalog_match = bool(matched_catalog_items)
                top_items = ranked_items if any(score_item(it) > 0 for it in ranked_items) else (catalog_items if broad_catalog_query else [])
            else:
                matched_catalog_items = [(item, score_item(item)) for item in ranked_items if (score_item(item) > 0 or broad_catalog_query) and query_relevant(item)]
                has_catalog_match = bool(matched_catalog_items)
                top_items = ranked_items if any(score_item(it) > 0 for it in ranked_items) else (catalog_items if broad_catalog_query else [])

            if not design_followup and ranked_items and score_item(ranked_items[0]) > 0:
                top_item = ranked_items[0]
                top_img = top_item.get("image_url") or (top_item.get("images") and top_item.get("images")[0])
                if top_img:
                    top_product_image_url = top_img
                    top_product_name = top_item.get("name")

            compact_items = []
            for it in top_items:
                price = int(it.get("price") or 0)
                disc = int(it.get("discount") or 0)
                images = it.get("images")
                img = it.get("image_url") or (images[0] if isinstance(images, list) and images else "")
                compact_items.append({
                    "id": it.get("id"),
                    "name": it.get("name"),
                    "subcategory": it.get("subcategory") or it.get("category"),
                    "price": price,
                    "discount": disc,
                    "final_price": max(0, price - disc),
                    "stock": it.get("stock", 0),
                    "unit": it.get("unit", "Pcs"),
                    "description": it.get("description", ""),
                    "image_url": img,
                    "arrival_type": it.get("arrival_type", ""),
                })

            catalog_context += json.dumps(compact_items, ensure_ascii=False, indent=2)
            catalog_context += "\nGunakan fakta produk aktual di atas; jangan mengarang harga atau stok yang tidak tertera.\n[/KATALOG SUPABASE]"
        except Exception as catalog_err:
            print(f"[{time.strftime('%H:%M:%S')}] Catalog retrieval warning: {type(catalog_err).__name__}: {catalog_err!r}")
            # Keep already-fetched rows available; never replace a partial catalog with a fake outage.
            if catalog_items:
                query_terms = [term for term in re.findall(r"[a-z0-9]+", user_prompt.lower()) if len(term) >= 3]
                def fallback_score(item):
                    text = " ".join(str(item.get(key, "")) for key in ("name", "category", "subcategory", "description")).lower()
                    return sum(1 for term in query_terms if term in text)
                if is_material_combination_examples_query(user_prompt):
                    matched_catalog_items = build_material_combination_candidate_pool(catalog_items)
                else:
                    matched_catalog_items = [(item, fallback_score(item)) for item in catalog_items if fallback_score(item) > 0 and product_matches_catalog_query(item, user_prompt)]
                matched_catalog_items.sort(key=lambda pair: (pair[1], pair[0].get("stock", 0)), reverse=True)
                catalog_context += json.dumps(catalog_items, ensure_ascii=False, default=str)
                catalog_context += "\n[/KATALOG SUPABASE]"
            else:
                catalog_context += "Katalog sementara tidak tersedia; gunakan panduan resmi katalog AGM.\n[/KATALOG SUPABASE]"

        # If user explicitly asks to inspect/see a photo or visual detail, and top product image is available
        if not vision_context and top_product_image_url:
            is_explicit_visual_query = any(k in prompt_lower for k in [
                'gambar', 'foto', 'lihat foto', 'lihat gambar', 'tampak', 'stiker motif'
            ]) and any(k in prompt_lower for k in ['lihat', 'tampilkan', 'seperti apa', 'cek', 'bentuk', 'motif'])
            if is_explicit_visual_query:
                print(f"[{time.strftime('%H:%M:%S')}] Explicit product image inspection requested for {top_product_name}. Triggering 9Router Vision analysis...")
                prod_vis = analyze_furniture_visualization_9router(top_product_image_url, user_prompt, incoming_design_state)
                if prod_vis:
                    vision_context = f"[PRODUCT CATALOG IMAGE INSPECTION: {top_product_name}]\nImage URL: {top_product_image_url}\nObservation: {prod_vis}\n\n"

        # Combine System Persona + State Context + Live Catalog + Vision Context + Attachment + User Prompt
        full_prompt = f"{catalog_context}\n\n{state_context}{vision_context}{attachment_prefix}Pertanyaan/Instruksi Customer:\n{user_prompt}"

        # Explicit catalog facts must bypass Hermes wording and use Supabase values.
        ai_response_text = generate_ai_response(
            user_prompt=user_prompt,
            full_prompt=full_prompt,
            matched_catalog_items=matched_catalog_items,
            conversation_id=conversation_id,
            session_history=session_history,
            active_design_state=incoming_design_state,
            catalog_snapshot=catalog_items,
        )

        # Check if job was cancelled during LLM inference
        status_check = supabase.from_("ai_jobs").select("status, error").eq("id", job_id).maybe_single().execute()
        if status_check.data:
            st = status_check.data.get("status")
            err = status_check.data.get("error")
            if st == "cancelled" or (st == "failed" and err == "job_cancelled_by_user"):
                print(f"[{time.strftime('%H:%M:%S')}] Job {job_id} was cancelled during generation. Discarding output.")
                return

        # Parse & Validate Output Design State
        updated_design_state = incoming_design_state
        design_state_updated = False
        design_state_block = None
        try:
            parsed, design_state_block = extract_json_design_state_block(ai_response_text)
            if isinstance(parsed, dict) and parsed:
                # Only accept state fields explicitly targeted by the customer.
                previous = incoming_design_state if isinstance(incoming_design_state, dict) else {}
                parsed = merge_design_state_with_user_intent(
                    previous, parsed, user_prompt
                )
                previous_dims = previous.get('dimensions')
                parsed_dims = parsed.get('dimensions')
                parsed = {**previous, **parsed}
                parsed['dimensions'] = {
                    **(previous_dims if isinstance(previous_dims, dict) else {}),
                    **(parsed_dims if isinstance(parsed_dims, dict) else {})
                }

                # --- CANONICAL STATE NORMALIZATION ---
                # 1. Infer and normalize category, including omitted/generic AI labels.
                parsed['category'] = infer_canonical_design_category(
                    parsed.get('category') or parsed.get('type'),
                    user_prompt,
                    previous
                )

                # 2. Capacity Normalization to Integer
                raw_cap = parsed.get('capacity')
                if raw_cap is not None:
                    nums = re.findall(r'\d+', str(raw_cap))
                    if nums:
                        parsed['capacity'] = int(nums[0])

                # 3. Dimension Semantics Normalization (length/width/depth/height)
                dims = parsed.get('dimensions')
                if not isinstance(dims, dict):
                    dims = {}

                # Map legacy width if length is missing and width was used as length
                legacy_width = parsed.get('width')
                legacy_depth = parsed.get('depth')
                legacy_height = parsed.get('height')

                if legacy_width is not None and dims.get('length') is None:
                    dims['length'] = int(legacy_width) if str(legacy_width).isdigit() else legacy_width
                if legacy_depth is not None and dims.get('width') is None:
                    dims['width'] = int(legacy_depth) if str(legacy_depth).isdigit() else legacy_depth
                if legacy_height is not None and dims.get('height') is None:
                    dims['height'] = int(legacy_height) if str(legacy_height).isdigit() else legacy_height

                if 'unit' not in dims:
                    dims['unit'] = 'cm'

                parsed['dimensions'] = dims

                # Remove legacy top-level dimension keys to enforce clean canonical schema
                parsed.pop('width', None)
                parsed.pop('depth', None)
                parsed.pop('height', None)

                # Increment the version only when customer-facing fields changed.
                if incoming_design_state and isinstance(incoming_design_state, dict):
                    raw_prev_ver = incoming_design_state.get('version', 1)
                    try:
                        prev_ver = max(1, int(raw_prev_ver))
                    except (TypeError, ValueError, OverflowError):
                        prev_ver = 1

                    state_changed = design_state_core_changed(previous, parsed)
                    parsed['version'] = prev_ver + 1 if state_changed else prev_ver
                    raw_prev_vis = incoming_design_state.get('visualization')
                    prev_vis = raw_prev_vis if isinstance(raw_prev_vis, dict) else {}

                    if not state_changed:
                        parsed['visualization'] = (
                            dict(prev_vis) if prev_vis
                            else {'status': 'not_configured', 'designVersion': prev_ver}
                        )
                    else:
                        raw_new_vis = parsed.get('visualization')
                        new_vis = dict(raw_new_vis) if isinstance(raw_new_vis, dict) else {}

                        if prev_vis.get('status') == 'ready':
                            new_vis['status'] = 'stale'
                            new_vis['imageUrl'] = prev_vis.get('imageUrl')
                            new_vis['designVersion'] = prev_vis.get('designVersion', prev_ver)
                            raw_history = prev_vis.get('visualizationHistory')
                            hist = (
                                [h for h in raw_history if isinstance(h, dict)]
                                if isinstance(raw_history, list) else []
                            )
                            if prev_vis.get('imageUrl') and not any(
                                h.get('imageUrl') == prev_vis.get('imageUrl') for h in hist
                            ):
                                hist.append({
                                    'designVersion': prev_vis.get('designVersion', prev_ver),
                                    'imageUrl': prev_vis.get('imageUrl'),
                                    'generatedAt': prev_vis.get('generatedAt')
                                })
                            new_vis['visualizationHistory'] = hist
                        elif not new_vis.get('status'):
                            new_vis['status'] = 'not_configured'
                            new_vis['designVersion'] = parsed['version']
                            raw_history = prev_vis.get('visualizationHistory')
                            new_vis['visualizationHistory'] = (
                                [h for h in raw_history if isinstance(h, dict)]
                                if isinstance(raw_history, list) else []
                            )
                        parsed['visualization'] = new_vis
                else:
                    try:
                        parsed['version'] = max(1, int(parsed.get('version', 1)))
                    except (TypeError, ValueError, OverflowError):
                        parsed['version'] = 1
                    raw_vis = parsed.get('visualization')
                    if not isinstance(raw_vis, dict):
                        parsed['visualization'] = {
                            'status': 'not_configured',
                            'designVersion': parsed['version']
                        }
                    elif not raw_vis.get('status'):
                        raw_vis['status'] = 'not_configured'
                        raw_vis.setdefault('designVersion', parsed['version'])

                updated_design_state = parsed
                design_state_updated = True
        except Exception as parse_state_err:
            print(f"[{time.strftime('%H:%M:%S')}] Warning: Failed parsing updated design_state: {parse_state_err}. Retaining previous state.")

        # Write the validated canonical state back into the response block.
        if design_state_updated and isinstance(updated_design_state, dict):
            canonical_json = json.dumps(
                updated_design_state,
                ensure_ascii=False,
                indent=2
            )
            canonical_block = f"```json_design_state\n{canonical_json}\n```"
            if design_state_block:
                block_start, block_end = design_state_block
                ai_response_text = (
                    ai_response_text[:block_start]
                    + canonical_block
                    + ai_response_text[block_end:]
                )
            else:
                print(
                    f"[{time.strftime('%H:%M:%S')}] Warning: "
                    "Design state was normalized but its source block span is missing."
                )

        update_payload = {
            "status": "completed",
            "response": ai_response_text,
            "completed_at": datetime.now(timezone.utc).isoformat()
        }
        # Design state tetap dibawa dalam response JSON.
        # Tabel ai_jobs produksi belum memiliki kolom design_state.
        res = supabase.from_("ai_jobs").update(update_payload).eq("id", job_id).eq("status", "processing").execute()
        if not res.data:
            print(f"[{time.strftime('%H:%M:%S')}] Job {job_id} was not in processing status (cancelled or claimed by other). Output discarded.")
            return

        print(f"[{time.strftime('%H:%M:%S')}] [OK] Job {job_id} completed successfully.")

    except Exception as e:
        error_message = str(e)
        print(f"[{time.strftime('%H:%M:%S')}] [ERROR] Job {job_id} failed: {error_message}")
        try:
            supabase.from_("ai_jobs").update({
                "status": "failed",
                "error": error_message,
                "completed_at": datetime.now(timezone.utc).isoformat()
            }).eq("id", job_id).eq("status", "processing").execute()
        except Exception:
            pass

def claim_ai_job():
    """Atomically claim one pending job using claim_ai_job() RPC (FOR UPDATE SKIP LOCKED).
    Retries transient RPC failures up to three times.
    Returns job dict or None if no pending jobs are available."""
    retry_delays = (1, 2)

    for attempt in range(3):
        if _SHUTDOWN_REQUESTED:
            return None

        try:
            result = supabase.rpc(
                "claim_ai_job",
                {"p_worker_target": WORKER_TARGET}
            ).execute()

            rows = result.data or []
            if rows:
                return rows[0]

            # Successful RPC with an empty queue is not a connection failure.
            return None

        except Exception as rpc_err:
            print(
                f"[{time.strftime('%H:%M:%S')}] "
                f"claim_ai_job RPC failed "
                f"(attempt {attempt + 1}/3): {rpc_err}"
            )

            if attempt < 2:
                delay = retry_delays[attempt]
                print(
                    f"[{time.strftime('%H:%M:%S')}] "
                    f"Retrying claim_ai_job in {delay}s."
                )
                time.sleep(delay)

    print(
        f"[{time.strftime('%H:%M:%S')}] "
        "claim_ai_job exhausted 3 attempts; returning None."
    )
    return None

def recover_stale_jobs():
    """
    Disabled temporarily.

    Production ai_jobs schema does not contain the retry/locking columns
    used by the previous recovery implementation. Existing processing jobs
    must not be modified until a separate recovery plan is approved.
    """
    return

def _handle_shutdown_signal(signum, _frame):
    """Stop claiming new jobs; let an already claimed job finish."""
    global _SHUTDOWN_REQUESTED
    _SHUTDOWN_REQUESTED = True
    signal_name = signal.Signals(signum).name
    print(
        f"[{time.strftime('%H:%M:%S')}] "
        f"{signal_name} received; finishing current job before shutdown."
    )


def listen_for_new_jobs():
    """Claim and process jobs until a graceful shutdown is requested."""
    signal.signal(signal.SIGTERM, _handle_shutdown_signal)
    signal.signal(signal.SIGINT, _handle_shutdown_signal)

    print(f"[{time.strftime('%H:%M:%S')}] Worker started; target={WORKER_TARGET}")

    while not _SHUTDOWN_REQUESTED:
        try:
            job = claim_ai_job()
            if job:
                process_ai_job(job)
        except Exception as e:
            print(f"[{time.strftime('%H:%M:%S')}] Error in worker loop: {e}")

        if not _SHUTDOWN_REQUESTED:
            time.sleep(3)

    print(f"[{time.strftime('%H:%M:%S')}] Worker stopped gracefully.")

if __name__ == "__main__":
    listen_for_new_jobs()
