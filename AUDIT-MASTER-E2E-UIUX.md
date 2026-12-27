# AUDIT MASTER END-TO-END & UI/UX — Muse Creative Lab

- **Tanggal Audit:** 2026-12-27 19:18 WIB
- **Mode:** READ-ONLY (0 perubahan kode aplikasi, 0 `git commit`/`git push`)
- **Cakupan:** Frontend React & Visual Audit (`1440x900` Desktop & `390x844` Mobile), Backend Edge Function (`supabase/functions/bridge/index.ts`), 4 Worker Lokal Python (`:8765`, `:8766`, `:8767`, `:8768`), serta 60 Pesan Nyata Supabase + Verifikasi Fisik `04_video.mp4`.
- **Bukti Tangkapan Layar:** `logs/ui-audit/` (`home_desktop.png`, `home_mobile.png`, `chat_desktop.png`, `chat_mobile.png`, `monitor_desktop.png`, `trendlab_desktop.png`).

---

## 1. Scorecard Kesehatan Sistem (0–100)

| Dimensi | Skor | Ringkasan Kondisi Nyata |
|---|---:|---|
| **Frontend UI/UX (Desktop 1440x900)** | **71 / 100** | `0 console.error`, `0 pageerror`, `0 overflow-x`, `npm run build` sukses (8,24 dtk). Namun toast alert menumpuk permanen menutupi sisi kanan layar (`Video Animation`, tombol kirim chat, tombol `Scout TikTok`), serta kartu render V2 menghasilkan 2 kartu gambar 404 (`CANDID_AUTO`/`TEXT_CONCRETE`). |
| **Frontend UI/UX (Mobile 390x844)** | **54 / 100** | `0 overflow-x`, tetapi **3 toast `PERLU TINDAKAN PAK BOS TIAS` menutupi ~85% layar mobile** dan memblokir klik di atas Sidebar (`z-index` lebih tinggi dari drawer menu), plus 15 tombol target sentuh `< 36px` (`18x18` s.d. `85x25`). |
| **Backend & State Machine (`bridge/index.ts`)** | **64 / 100** | Guard V2 (`FORMAT_AUDIO`, `BAGIAN 2B`, anti-bokeh, interaksi fisik) aktif, tetapi terjadi **regresi status DB `completed -> rendering (OWNER_APPROVED)`** saat Owner menyetujui publish final, tidak ada deduplikasi berbasis `(task_id, sender, recipient, intent)`, dan `GET /bridge/context` tidak mengekspos `last_event` / status render. |
| **4 Worker Lokal Python (`:8765–:8768`)** | **76 / 100** | Seluruh 4 worker **ONLINE** (`py_compile` lolos 4/4), pipeline render V2 `PROJECT-20261227-183144` berhasil end-to-end (`4,89 MB` MP4). Celah utama: `:8767` tanpa paket `websockets` (`realtime_connected: false`), `:8766` grid audit hardcoded 8 detik (`00:00–00:07`) & teks audit kotor oleh chrome DOM Gemini, serta scraper PDP `:8765` kehilangan `rating` & salah label `variations[].name`. |
| **Keandalan 4 Agen Muse (`Manager`, `RnD`, `Eksekusi`, `QA`)** | **74 / 100** | Alur hulu-ke-hilir selesai sampai video final 10 detik, dan **QA `#1043` terbukti faktual memeriksa MP4 asli** (bukan halusinasi). Namun terjadi duplikasi pesan beruntun (Manager `#1011/#1012`, `#1030/#1031`, `#1037/#1038`, `#1044/#1046`; Eksekusi 3 draf `#1032/#1034/#1035`) dan hilangnya 1 varian ukuran (`L-REGULAR`) saat estafet `#1029 -> #1031 -> #1035`. |
| **Skor Gabungan Sistem** | **68 / 100** | **Fondasi produksi berjalan nyata, tetapi butuh 1 gelombang hardening P0 untuk state machine, toast/approval UX, dan akurasi scraper/audit.** |

---

## 2. Temuan Bug Workflow, Backend & Worker (P0 / P1 / P2)

### P0 — Kritis (Mengacaukan Status, Menghambat Alur, atau Menyesatkan Agen)

1. **Regresi Status DB `completed -> rendering (OWNER_APPROVED)` Pasca Approval Final Publish**
   - **File & Baris:** `supabase/functions/bridge/index.ts:1594-1601`
   - **Bukti:** Log `:8766` mencatat `#1041 FLOW_RENDER_READY` mengubah `PROJECT-20261227-183144` ke `status=completed`. Namun 2 menit kemudian, saat Owner klik `SETUJU` atas laporan publish final `#1044`/`#1046` (`#1045`, `#1047`), tabel `tasks` kembali menjadi `status=rendering | last_event=OWNER_APPROVED`.
   - **Akar Masalah:** Blok `[KEPUTUSAN: ...] SETUJU` selalu memaksa `nextTaskStatus = "rendering"` tanpa mengecek apakah proyek sudah berstatus `completed` atau `flow_video_qa_review`.
   - **Solusi:** Cek status `tasks` saat ini sebelum update: jika status sudah `completed` / `flow_video_qa_review` (atau pesan yang dijawab adalah approval pasca-render), ubah ke `ready_to_publish` / pertahankan `completed` dengan `last_event = "OWNER_PUBLISH_APPROVED"`.

2. **Double-Wake & Duplikasi Pesan Antar-Agen (Tidak Ada Deduplikasi Intent + `websockets` Tidak Terpasang)**
   - **File & Baris:** `supabase/functions/bridge/index.ts:1453-1468`, `muse_wake_watcher.py:935-939` & `822-844`
   - **Bukti:**
     - `logs/muse-wake.log:988`: `Paket 'websockets' tidak tersedia; menggunakan fallback REST poll 10 detik.` sehingga `GET :8767/health` selalu melaporkan `"realtime_connected": false`.
     - Dalam 60 pesan terakhir, Manager mengirim pesan ganda beruntun 4 kali: `#1011/#1012` (selisih 11 dtk), `#1030/#1031` (selisih 46 dtk), `#1037/#1038` (selisih 11 dtk), `#1044/#1046` (selisih 12 dtk). Eksekusi mengirim 3 draf dalam 65 detik (`#1032`, `#1034`, `#1035`).
   - **Akar Masalah:**
     - `bridge/index.ts:1453` hanya menolak duplikat jika `body` **100% identik karakter per karakter** dalam 30 detik. Parafrase kecil tetap lolos.
     - `muse_wake_watcher.py` tanpa `websockets` bergantung pada poll 10 detik, dan saat agen sedang merespons di tab Muse sekaligus poller internal VM (`bridge.sh`) bangun bersamaan, agen mengirim 2 respons berbeda.
   - **Solusi:** (a) Pasang `websockets` di `.venv` agar `:8767` berjalan realtime (`realtime_connected: true`), (b) tambahkan soft-dedup berbasis `(task_id, sender, recipient, intent_tag)` jendela 45–60 detik di `POST /bridge` untuk tag `[APPROVAL]`, `[RUN_SHOPEE_SCOUT]`, dan kurasi Manager.

3. **`GET /bridge/context` Tidak Mengekspos `last_event` & Status Render**
   - **File & Baris:** `supabase/functions/bridge/index.ts:518-538`
   - **Bukti:** Pesan `#1044` dari Manager setelah video selesai dirender masih menulis `"Menunggu keputusan Owner atas [APPROVAL] #1037"`, padahal render sudah selesai (`#1041`) dan lolos QA (`#1043`).
   - **Akar Masalah:** Objek `taskInfo` di `GET /bridge/context` hanya mengembalikan `{ task_id, project_type, monetization_model, status, context_summary }`, tanpa `last_event`, `has_rendered_video`, maupun daftar approval yang sudah dijawab.
   - **Solusi:** Sertakan `last_event`, `render_completed: boolean`, dan `pending_approval_stage: "none" | "pre_render" | "final_publish"` di `GET /bridge/context`.

4. **Laporan Audit Visual Gemini `#1040` Tercemar Teks UI Chrome DOM (`JSON / Tree / Code / Copy path`)**
   - **File & Baris:** `flow_studio_scrapling.py:4755`
   - **Bukti:** Pesan `#1040` berisi artefak `JSON\nTree\nCode\n{\nCopy path\nstatus\n:\n"VISUAL_PASS"\nCopy path...`.
   - **Akar Masalah:** `audit_video_frames_on_gemini()` mengambil mentah `resps.nth(rcount - 1).inner_text()` yang menyertakan seluruh tombol toolbar JSON Viewer bawaan Gemini Web.
   - **Solusi:** Ekstrak teks dari `<pre><code>` / `.code-container` atau bersihkan baris UI (`^(?:JSON|Tree|Code|Copy path|Copy code)$`) lalu parse dengan `_extract_json_object_safe()` agar pesan `#1040` bersih & mudah dibaca QA maupun Owner.

---

### P1 — Penting (Mengurangi Akurasi Data & Audit)

5. **Grid Audit `05_video_audit_frames.png` Hardcoded 8 Detik (`00:00–00:07`)**
   - **File & Baris:** `flow_studio_scrapling.py:4561-4595` & `5458`
   - **Bukti:** `04_video.mp4` pada `PROJECT-20261227-183144` berdurasi `10.000s` (`240 frames @ 24fps`), namun `extract_video_audit_grid()` mengunci `for sec in range(8):` sehingga detik `08–10` tidak pernah masuk grid audit Gemini.
   - **Solusi:** Gunakan sampling adaptif merata sepanjang durasi nyata (`np.linspace(0, max(0.1, duration - 0.2), 8)` atau grid 3x3 / 5x2 untuk video >= 9 detik) dan beri label timestamp aktual (`00:00` s.d. `00:10`).

6. **4 Bug Ekstraktor PDP & Search Shopee (`shopee_scout_scrapling.py`)**
   - **File & Baris:**
     - `rating` hilang di `extract_pdp_dom`: `shopee_scout_scrapling.py:1625-1640` (dictionary return tidak memiliki key `"rating"` sama sekali).
     - `variations[].name` salah terisi opsi pertama (`"BLACK"`, `"S - CROP"`): `shopee_scout_scrapling.py:1508` (`sec.querySelector('h3, label, span')` menangkap `<span>` di dalam `<button>` pertama, bukan judul grup di elemen saudara sebelum kontainer tombol).
     - `stock_total` seragam `99`: `shopee_scout_scrapling.py:1634` hardcode `0` lalu `clean_pdp_detail:1672` menimpa jadi `99` setiap kali kata `"tersedia"` muncul di spesifikasi.
     - `historical_sold` seragam `1000` (`/discover`) & `10000` (`/qa-approved`): `shopee_scout_scrapling.py:1498` & `825-844` membaca badge pembulatan UI Shopee (`1RB+ terjual` -> `1000`, `10RB+ terjual` -> `10000`) saat API XHR tidak tertangkap (log `:8765` mengonfirmasi `sumber: DOM`).
     - `gallery_images` kosong `[]` (Sweetenia): `shopee_scout_scrapling.py:1581-1604` memfilter semua URL `_tn` dan `nw < 250`, sehingga saat hero PDP memakai format lazy-load/`@resize`, seluruh gambar tersaring (untungnya fallback thumbnail `shopee_candidates.json` di baris `1778` berhasil menyimpan `00_product_1_raw.jpg`).
   - **Solusi:** Tambahkan parsing `rating` dari DOM PDP, ambil label grup variasi dari elemen teks *di luar* `<button>` (`:scope > h3, :scope > label, :scope > div:first-child`), baca angka stok numerik `tersisa X buah` sebelum fallback `99`, dan izinkan URL hero PDP yang dibersihkan akhiran `_tn`-nya.

7. **Crash `Target page, context or browser has been closed` di `:8765` Belum Punya Auto-Relaunch 1x**
   - **File & Baris:** `shopee_scout_scrapling.py` (`run_stage1_discover_best_sellers`, kejadian `#1016`/`#1021`).
   - **Bukti:** Ketika sesi CDP Chrome Shopee tertutup di tengah jalan (atau `Page.goto` timeout 15s pada `capture_screenshot` seperti di `logs/shopee-scout.log:18:34:19`), job langsung gagal mengirim `SHOPEE_SCOUT_ERROR` tanpa 1x retry relaunch otomatis.
   - **Solusi:** Tambahkan wrapper retry 1x khusus `TargetClosedError` (pastikan `ensure_shopee_chrome_running()` sebelum ulang) dan hentikan `capture_screenshot` dari melakukan `page.goto("https://shopee.co.id/")` (cukup screenshot tab aktif saat ini agar tidak bentrok navigasi!).

8. **Kolom `Rincian` Durasi di Snapshot Supervisor Selalu Kosong (`-`)**
   - **File & Baris:** `src/lib/bridge.js:981` vs `src/lib/bridge.js:1451`
   - **Akar Masalah:** `computeProjects()` mengembalikan properti bernama **`stepTimings`** (baris 981), tetapi `buildSupervisorSnapshot()` membaca **`p.stepDurations`** (baris 1451) yang selalu `undefined`.
   - **Solusi:** Ganti `p.stepDurations` menjadi `p.stepTimings` pada baris 1451.

---

### P2 — Minor (Kebersihan Status & Dependensi Opsional)

9. **Proyek Lama/Digantikan (`superseded`, mis. `#PROJECT-20261227-182042`) Tetap Berstatus `active` di Tabel `tasks`**
   - **Bukti:** Query `public.tasks` menampilkan `PROJECT-20261227-182042`, `PROJECT-20261225-164303`, dan `PROJECT-20261225-105730` masih `status=active | last_event=TASK_META_UPDATED`, padahal sudah dihentikan/digantikan.
   - **Solusi:** Tambahkan aksi **Arsipkan / Batalkan Proyek** di Sidebar dan/atau endpoint `archive_task` di `bridge/index.ts`.

10. **Status `ffmpeg_ready: false` dan `assets: { character_set: [], environment_set: [] }` di `:8766/health`**
    - **Temuan Fakta:**
      - `ffmpeg` memang tidak terpasang di PATH Windows; namun `cv2_ready: true` berfungsi penuh untuk ekstraksi frame (`05_video_audit_frames.png` berhasil dibuat via `cv2`).
      - Folder `G:\My Drive\Muse-Creative-Lab\Assets\Character-Set\` dan `Environment-Set\` hanya berisi subfolder `_arsip_lama` (aset stok lama sudah dipindahkan keluar root untuk mode V2 `CANDID_AUTO`/`TEXT_CONCRETE`), sehingga list `[]` adalah kondisi normal V2, bukan bug path.
    - **Catatan `:8768` (`tiktok_scout_scrapling.py`):** Fallback `tikwm`, auto-geser kandidat, `/analyze-local-video`, `/stop-all` (`JOB_GENERATION`), dan CDP `:9228` sudah kompatibel; pada `18:37:50`, Auto-Chain berhasil memicu scout untuk `Sweetenia Square Tanktop Crop`, tetapi kategori terdeteksi `'general'` alih-alih `'fashion'` karena kata `"tanktop"` belum masuk regex kategori produk di `tiktok_scout_scrapling.py` & `bridge/index.ts:116`.

---

## 3. Verifikasi Faktual Agen Muse (Cek Fisik `04_video.mp4` vs Klaim QA `#1043`)

| Parameter | Fakta Fisik File Lokal (`04_video.mp4`) | Klaim QA (`#1043`) | Kesimpulan |
|---|---|---|---|
| **URL Publik di `#1040`** | `.../project-assets/PROJECT-20261227-183144/04_video.mp4` (`4.898.355 bytes`) | Mengacu langsung ke `#1040` | **Tersedia & dapat diunduh QA** |
| **Resolusi Video** | **`720 x 1280`** (diukur via `cv2.VideoCapture`) | **`720x1280`** | **COCOK 100%** |
| **Durasi Video** | **`10.000s`** (`240 frames @ 24.000 fps`; container MP4 dengan AAC audio track lazim terbaca `10.03s` di `ffprobe`) | **`10,03 detik`** | **COCOK (Faktual)** |
| **Audit Frame 08,5s & 09,5s + Audio dB** | Video memang 10 detik dengan audio ambient sangat pelan (hasil Veo `SILENT_ACTION_BROLL`) | Menyebut frame `08,5` & `09,5` + `mean -50,2 dB, max -30,8 dB` | **INDIKASI KUAT FAKTUAL** — QA benar-benar mengunduh MP4 dari URL publik `#1040` dan menjalankan `ffprobe`/`ffmpeg volumedetect` di VM-nya, bukan halusinasi. |

**Pola Kesalahan Operasional 4 Agen (dari 60 Pesan Terakhir):**
- **Duplikasi Pesan:** 4 pasang pesan ganda dari Manager (`#1011/#1012`, `#1030/#1031`, `#1037/#1038`, `#1044/#1046`) + 3 versi draf dari Eksekusi (`#1032`, `#1034`, `#1035`) karena overlap poller VM & `:8767`.
- **Kebocoran Data Estafet:** Di `#1029` (enrichment QA), variasi ukuran Sweetenia mencakup `L-REGULAR`, tetapi Manager di `#1031` hanya menuliskan `S-CROP, M-CROP, L-CROP, S-REGULAR, M-REGULAR` (kehilangan `L-REGULAR`), yang ikut terbawa hilang ke draf Eksekusi `#1035`.
- **Sisa Template Lama:** Eksekusi pada `#1032` sempat masih menulis blok `VO Terpisah` meski `FORMAT_AUDIO: SILENT_ACTION_BROLL` (berhasil ditangkap QA `#1033` lalu diperbaiki di `#1035`).

---

## 4. Temuan UI/UX — Yang HARUS DIPERBAIKI (P0 / P1 / P2)

### P0 — Kritis (Visual & Interaksi Terblokir)

1. **Toast `PERLU TINDAKAN PAK BOS TIAS` Menumpuk Permanen & Memblokir 85% Layar Mobile + Sisi Kanan Desktop**
   - **File & Baris:** `src/App.jsx:316-320` (state `toasts`), `src/lib/bridge.js:686-705` & `833` (`computeAlerts` / `isApprovalMessage`)
   - **Bukti Screenshot:** `logs/ui-audit/chat_mobile.png`, `logs/ui-audit/home_desktop.png`, `logs/ui-audit/chat_desktop.png`, `logs/ui-audit/monitor_desktop.png`, `logs/ui-audit/trendlab_desktop.png`.
   - **Dampak:**
     - Pada **Mobile (`390x844`)**, 3 kartu toast melayang di atas Sidebar (`z-index` lebih tinggi), **menutup seluruh menu navigasi & memblokir klik tombol `Sesi Pak Bos Tias`** (terbukti timeout 5000ms pada pengujian headless!).
     - Pada **Desktop (`1440x900`)**, 3 toast menutupi kartu pilar ke-3 (`Video Animation`), tombol `Scout TikTok Otomatis`, tombol kirim chat, dan tombol `Buka #PROJECT` di Monitor.
     - Alert palsu muncul untuk pesan non-Owner (`Manager -> Eksekusi`) dan proyek yang **sudah selesai** (`PROJECT-20261224-175154`, `PROJECT-20261225-170242`).
   - **Solusi:**
     - Perketat `computeAlerts()` agar HANYA memicu alert untuk pesan `recipient === "Owner"` pada proyek yang **belum selesai/dibatalkan** (`!p.isDone && !p.isRendered`), dan otomatis menganggap seluruh alert pra-render selesai jika `FLOW_RENDER_READY` sudah masuk.
     - Batasi toast mengambang maksimal **1 toast terbaru** dengan auto-dismiss **6 detik** (sisanya cukup tampil di badge angka menu **Perlu Approval** + 1 banner tipis di atas!).

2. **Kartu Gambar 404 pada `RenderAssetsGrid` untuk Mode V2 (`CANDID_AUTO` & `TEXT_CONCRETE`)**
   - **File & Baris:** `src/components/MessageBubble.jsx:318-326`
   - **Dampak:** Saat proyek V2 memakai `character_asset: "CANDID_AUTO"` dan `environment_asset: "TEXT_CONCRETE"`, UI tetap membentuk URL Supabase Storage `.../CANDID_AUTO` & `.../TEXT_CONCRETE` yang gagal muat (404), menampilkan 2 kartu rusak `"Belum diunggah ke cloud"`.
   - **Solusi:** Abaikan nilai sentinel V2 (`HANDS_ONLY`, `CANDID_AUTO`, `TEXT_CONCRETE`, `-`, kosong) dan hanya bangun URL gambar bila nilai mengandung ekstensi gambar (`.png`/`.jpg`/`.jpeg`/`.webp`).

3. **Tombol `Kirim ke Flow Studio` Tidak Mengunci Kartu Approval Pra-Render & Tidak Bedakan Pra-Render vs Final Publish**
   - **File & Baris:** `src/components/MessageBubble.jsx:911-922`, `src/App.jsx:530-535`
   - **Dampak:** Saat Owner klik `Kirim ke Flow Studio` tanpa klik `SETUJU` di `#1037`, pesan `#1037` tetap terbuka selamanya dan Manager kembali menagih `#1037` sesudah video selesai. Di sisi lain, kartu Approval Pra-Render (`#1037`) dan Final Publish (`#1046`) tampil identik tanpa pembeda fase.
   - **Solusi:** (a) Klik `Kirim ke Flow Studio` opsional mencatat `[STATUS: RENDER_STARTED]` atau menandai approval pra-render selesai di UI; (b) Bedakan visual badge & judul kartu: **"Approval 1: Izin Render (Pakai Kredit Flow)"** vs **"Approval 2: Siap Publish Final"** (mendeteksi apakah `04_video.mp4` sudah ada di ruang tersebut).

---

### P1 — Penting (Ergonomi Mobile, Akurasi Dashboard, & Pengelolaan Ruang)

4. **15 Target Sentuh `< 36px` pada Viewport Mobile (`390x844`)**
   - **File & Baris:** `src/components/Sidebar.jsx` (`Baru` `51x21`, `Semua/Aktif/Selesai` `85x25`, `Tutup menu` `28x28`), `src/App.jsx` (`Studio BG: 4/4` `114x23`, `Tutup notifikasi` `18x18`), `src/components/HomeView.jsx` (`Ganti ekspresi` `26x26`).
   - **Dampak:** Sulit ditekan akurat dengan ibu jari di HP (standar minimal aksesibilitas tap target adalah `36–44px`).
   - **Solusi:** Naikkan tinggi minimal (`min-h-9` / `min-h-10`) untuk tombol aksi mobile, terutama tombol `X` tutup menu & notifikasi (`h-9 w-9`).

5. **Penghitung `"0 Lolos Audit QA"` di Home Banner Tidak Sinkron dengan `3 Selesai` di Kartu Pilar**
   - **File & Baris:** `src/components/HomeView.jsx:69` vs `209`
   - **Bukti Screenshot:** `logs/ui-audit/home_desktop.png` menampilkan `0 Lolos Audit QA` di banner atas, padahal tepat di bawahnya kartu `Video Affiliate` menampilkan `3 Selesai`.
   - **Solusi:** Samakan rumus penghitungan di baris 69: `projects.filter((p) => (p.isDone || p.isRendered) && p.stageKey !== "incomplete").length`.

6. **Label `Audit Frames (00:00-00:07)` Hardcoded & Tampilan Artefak JSON Audit `#1040` di Chat**
   - **File & Baris:** `src/components/MessageBubble.jsx:345`
   - **Solusi:** Ubah label menjadi `Audit Frames Video` (dinamis) dan tambahkan pembersih ringan di UI untuk menyembunyikan baris artefak `Copy path` / `Tree` / `Code` jika ada pesan historis lama.

7. **Tidak Ada Peringatan Visual di `MonitorView` Saat `realtime_connected: false` atau `ffmpeg_ready: false`**
   - **File & Baris:** `src/components/MonitorView.jsx` (panel Live Background Studio)
   - **Solusi:** Tampilkan pil peringatan kuning kecil pada kartu `:8767` bila `realtime_connected === false` (`Mode Fallback Poll 10d — butuh pip install websockets`) dan info ringan pada `:8766` bila `ffmpeg_ready === false` (`cv2 aktif`).

---

### P2 — Minor (Skalabilitas & Performa)

8. **Bundle JS Tunggal `719.90 kB` (> 500 kB Warning Vite)**
   - **Bukti:** `npm run build` memunculkan warning `Some chunks are larger than 500 kB after minification`.
   - **Solusi:** Gunakan `React.lazy()` untuk `MonitorView`, `TrendLabView`, dan `AutopilotView` agar loading awal di HP lebih ringan.

9. **Penumpukan Proyek Lama/Batal di 3 Folder Sidebar (Tanpa Tombol Arsip)**
   - **File & Baris:** `src/components/Sidebar.jsx:190-210`
   - **Solusi:** Tambahkan tab filter `Arsip` + tombol arsipkan cepat per item proyek agar daftar ruang aktif tetap bersih.

---

## 5. Rekomendasi Fitur Baru — Yang HARUS DITAMBAHKAN

| Prioritas | Fitur Bernilai Tinggi | Manfaat Langsung untuk Pak Bos Tias | Estimasi Usaha |
|---|---|---|---|
| **1** | **Split Approval Card (Pra-Render vs Final Publish) + 1-Klik "Setuju & Render Sekarang"** | Menggabungkan klik `SETUJU` + `Kirim ke Flow Studio` dalam 1 tombol agar tidak pernah ada approval pra-render yang menggantung atau status DB mundur. | **Ringan** |
| **2** | **Center Notification Drawer (Pengganti Toast Menumpuk)** | Memindahkan daftar alert dari toast yang menutupi layar ke 1 ikon lonceng + 1 toast sementara 6 detik; layar HP & Desktop 100% lega. | **Ringan** |
| **3** | **Panel "Siap Posting" (Publish Kit Card) di Akhir Proyek Selesai** | Begitu video `04_video.mp4` lolos QA, tampilkan 1 kartu ringkas berisi: Video player 9:16 + tombol **Download MP4** + tombol **Salin Caption & #affiliate** + **Link Produk Shopee Asli** (tanpa perlu scroll naik mencari draf `#1035`). | **Sedang** |
| **4** | **Arsip / Hapus Proyek Cepat di Sidebar & Auto-Mark `superseded`** | Menjaga Sidebar hanya menampilkan proyek aktif; saat proyek baru dibuat dengan keyword sama, proyek gagal lama otomatis ditawari masuk Arsip. | **Ringan** |
| **5** | **Self-Check Dependensi 1-Klik di Monitor (`websockets`, `cv2`, `ffmpeg`)** | Menampilkan status kesehatan penuh tiap worker dengan panduan 1 baris jika ada dependensi kurang. | **Ringan** |

### Usulan Wireframe Teks (2 Perubahan Layout Utama)

**A. Layout Notifikasi Baru (Desktop & Mobile — Anti-Tutup Layar):**
```text
+-------------------------------------------------------------------+
| [Menu] Muse Creative Lab  [Studio BG: 4/4]   [Lonceng (2)] [Sync] |
+-------------------------------------------------------------------+
| (Toast maks 1 buah, kanan atas/bawah, auto-hilang 6 dtk)          |
| [!] Approval Final Publish #PROJECT-183144   [Buka] [X 36x36px]   |
+-------------------------------------------------------------------+
```

**B. Kartu "Siap Posting" (Publish Kit) pada Pesan `FLOW_RENDER_READY` / Akhir Ruang:**
```text
+-------------------------------------------------------------------+
| [OK] SIAP PUBLISH — Sweetenia Square Tanktop Rib Knit (10 dtk)    |
+-------------------------+-----------------------------------------+
|   [ Video 9:16 Player ] |  Harga Enrichment : Rp29.950 (cek dulu) |
|   [  Download MP4     ] |  Audio            : SILENT_ACTION_BROLL |
|                         |  Caption + #aff   : [Salin Caption]     |
|                         |  Link Shopee      : [Buka Produk]       |
|                         |  Status Publish   : [Tandai Sudah Post] |
+-------------------------+-----------------------------------------+
```

---

## 6. Roadmap Eksekusi Bertahap (Gelombang P0 -> P1 -> P2)

### Gelombang 1 — P0 Stabilisasi Inti (Risiko Nol, Dampak Terbesar)
1. **`supabase/functions/bridge/index.ts` (Deploy ulang via `npm run deploy:bridge`):**
   - Cegah regresi status `completed -> rendering` pada `[KEPUTUSAN] SETUJU` pasca-render (`OWNER_PUBLISH_APPROVED`).
   - Tambahkan `last_event` & `render_completed` pada `GET /bridge/context`.
   - Tambahkan soft-dedup 45 detik berbasis `(task_id, sender, recipient, intent)` untuk `[APPROVAL]` & kurasi Manager.
2. **`src/App.jsx`, `src/lib/bridge.js`, `src/components/MessageBubble.jsx`:**
   - Perketat `computeAlerts()` (khusus `recipient === "Owner"` & proyek aktif) + batasi toast maksimal 1 item auto-dismiss 6 detik.
   - Filter sentinel V2 (`CANDID_AUTO`, `HANDS_ONLY`, `TEXT_CONCRETE`) pada `RenderAssetsGrid` agar bebas kartu 404.
   - Perbaiki `p.stepDurations` -> `p.stepTimings` di `buildSupervisorSnapshot()`.
3. **`.venv` & `flow_studio_scrapling.py`:**
   - Install `websockets` di `.venv` (`pip install websockets`) agar `:8767` aktif `realtime_connected: true`.
   - Bersihkan artefak DOM (`JSON/Tree/Code/Copy path`) di `audit_video_frames_on_gemini()` dan ubah sampling `extract_video_audit_grid()` agar adaptif mencakup detik akhir (`00:00–00:10`).

### Gelombang 2 — P1 Akurasi Scraper & Ergonomi Mobile
1. **`shopee_scout_scrapling.py`:** Tambahkan `rating` di `extract_pdp_dom`, perbaiki selector nama grup `variations[].name` (`Warna`/`Ukuran`), baca stok numerik, tambah 1x auto-relaunch pada `TargetClosedError`, dan hentikan `page.goto` pada `capture_screenshot`.
2. **`tiktok_scout_scrapling.py` & `bridge/index.ts`:** Tambahkan kata kunci `tanktop|daster|outer|celana|rok` ke detektor kategori `fashion`.
3. **`src/components/Sidebar.jsx`, `HomeView.jsx`, `MonitorView.jsx`:** Naikkan tap target mobile minimal `36px`, sinkronkan counter `Lolos Audit QA`, tampilkan badge peringatan `realtime_connected: false`, dan tambah tombol **Arsipkan Proyek**.

### Gelombang 3 — P2 Pengalaman Publish 1-Klik & Performa
1. Tambahkan kartu **Publish Kit (Siap Posting)** + tombol **Setuju & Render Sekarang** pada `MessageBubble.jsx`.
2. Code-splitting `React.lazy()` untuk `MonitorView`, `TrendLabView`, dan `AutopilotView` agar bundle awal turun di bawah 400 kB.
