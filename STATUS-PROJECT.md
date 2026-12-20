# STATUS-PROJECT — Muse Creative Lab

- **Terakhir diperbarui:** 2026-12-20 11:41 WIB
- **Direktori proyek:** `C:\Users\Tias\.gemini\antigravity\scratch\bridge-tim-muse-react`
- **Salinan otomatis Google Drive:** `G:\My Drive\Muse-Creative-Lab\STATUS-PROJECT.md` dan `G:\My Drive\Muse-Creative-Lab\STATUS-PROJECT.pdf`
- **URL produksi (Netlify):** `https://muse-creative-lab.netlify.app/`
- **Repositori GitHub:** `https://github.com/tiassasongko25/muse-creative-lab` (auto-deploy Netlify dari branch `main`)
- **Catatan keamanan:** File ini sengaja tidak memuat token, API key, atau kunci rahasia apa pun.

---

## 1. Kondisi Aplikasi Web (`Muse Creative Lab`)

Dibangun dengan **React + Vite + Tailwind CSS**, terhubung ke **Supabase** (Realtime + polling cadangan 10 detik) dan worker lokal via HTTP.

### Fitur & Komponen Utama (`src/`)
- `src/App.jsx`: Routing utama (`Home`, `#general`, ruang `#<TASK_ID>`, `Monitor Progres`, `Autopilot`), tombol darurat 1-klik **Stop Semua Agent** di bilah kontrol global, notifikasi push & suara, penghitung belum dibaca, handler reaksi/approval/usulan task.
- `src/lib/bridge.js`:
  - Identitas aplikasi `Muse Creative Lab`, nama tampilan Owner: **Pak Bos Tias**.
  - Validasi `isProjectTaskId` (mengabaikan `METRICS`, `GENERAL`, `ATURAN-*`, dan format tidak valid seperti `--task-id`).
  - Ekstraksi telemetri agen (`%` weekly limit, sisa token dalam satuan `B`, daftar `[SKILLS: ...]`) dan durasi progres per tahap.
  - Konektor lokal:
    - **Shopee Scout** (`http://127.0.0.1:8765/discover` & `/qa-approved`, fallback ke pesan `[RUN_SHOPEE_SCOUT]` / `[QA_APPROVED_PRODUCTS]` via Supabase).
    - **Flow Studio** (`http://127.0.0.1:8766/render-pipeline` & `/generate-asset`).
- `src/components/ChatView.jsx`: Mode `@mention`, tombol aksi cepat **Scout Terlaris**, **Approve QA & Tarik Detail**, **Cek URL**, **Generator Stok Aset** (Character-Set / Environment-Set 11-panel), lampiran teks inline & file gambar/PDF ke bucket Storage `lampiran`, penanda `[OBROLAN]` di `#general`.
- `src/components/MessageBubble.jsx`: Bubble kiri (Pak Bos Tias) & kanan (agen + avatar `.webp`), reaksi emoji (`[REACT: #id]`), tombol keputusan approval (`Setuju / Tidak Setuju / Perlu Penyesuaian` + catatan), tombol usulan task (`Lanjut Jadikan Task / Cukup Obrolan`), badge event (`Kandidat Shopee Siap`, `Detail Siap Eksekusi`, `Render Flow Selesai`), serta tombol **`Kirim ke Flow Studio`** pada kartu draf `Eksekusi`.
- `src/components/HomeView.jsx`, `Sidebar.jsx`, `ProjectTimelineChart.jsx`, `MonitorView.jsx`, `AutopilotView.jsx`, `Modals.jsx`: Dashboard profil agen, grafik progres project, monitor log `[STATUS: ...]` lengkap dengan tombol **Salin Snapshot Supervisor** (cek health `:8765` & `:8766`, status tabel `tasks` + durasi tahapan, dan 30 pesan terakhir beserta ringkasan metadata JSON), serta menu autopilot.

---

## 2. Backend Supabase (`supabase/`)

- **Tabel aktif:** `public.members`, `public.messages` (kolom `metadata jsonb` sudah aktif), serta tabel opsional `public.tasks` (RLS aktif, `anon` hanya `SELECT`).
- **Edge Function `bridge`:** `supabase/functions/bridge/index.ts`
  - Mendukung route `/members`, `/check`, `/post`, dan root `/bridge`.
  - Mendukung autentikasi token member (SHA-256) maupun kunci server untuk worker Python lokal (`anon` key tetap ditolak untuk POST).
  - Menangani event `SHOPEE_CANDIDATES_READY`, `SHOPEE_ENRICHED_FOR_EKSEKUSI`, dan `FLOW_RENDER_READY` beserta `metadata` JSON, membersihkan `task_id` salah format, dan meng-upsert status tabel `tasks`.
- **Migrasi opsional:** `supabase/migrations/20261210_bridge_scout_metadata_tasks.sql`.

---

## 3. Skrip Lokal & Worker

### Worker Utama (Aktif — Scrapling `AsyncRemoteSession`)
- `shopee_scout_scrapling.py`:
  - Local HTTP Bridge `:8765` (`/health`, `/discover`, `/qa-approved`) + Supabase poller (`[RUN_SHOPEE_SCOUT]`, `[QA_APPROVED_PRODUCTS]`).
  - Terhubung ke profil Chrome `C:\ShopeeScout` (CDP port `9222`, `new_context=False`).
  - Tahap 1: Cari produk terlaris Shopee (API + fallback DOM `extract_search_dom`), simpan ke `shopee_candidates.json`, kirim `SHOPEE_CANDIDATES_READY` ke `QA`.
  - Tahap 2: Tarik detail variasi/SKU/spesifikasi/deskripsi/galeri (API + fallback DOM `extract_pdp_dom`), simpan foto utama produk ke `G:\My Drive\Muse-Creative-Lab\Projects\<TASK_ID>\00_product_raw.jpg`, baca daftar stok aset dari `G:\My Drive\Muse-Creative-Lab\Assets\Character-Set\` & `Environment-Set\`, lalu kirim `SHOPEE_ENRICHED_FOR_EKSEKUSI` ke `Eksekusi`.
  - Anti-duplikat 60 detik, respons `202 Accepted` non-blocking, dan pause otomatis untuk penyelesaian login/CAPTCHA manual di Chrome.
- `flow_studio_scrapling.py`:
  - Local HTTP Bridge `:8766` (`/health`, `/assets`, `/generate-asset`, `/render-pipeline`).
  - Terhubung ke profil Chrome `C:\FlowStudio` (CDP port `9223`, `new_context=False`).
  - **`POST /generate-asset`:** Generate stok 11-panel Character-Set atau Environment-Set di Gemini Web dan simpan langsung ke `G:\My Drive\Muse-Creative-Lab\Assets\Character-Set\` atau `Environment-Set\`.
  - **`POST /render-pipeline` (Opsi A — Hemat Flow Credits):** (a) generate `01_product_set.png` (11-panel) dari `00_product_raw.jpg`; (b) pilih stok Character/Environment atau generate baru bila diawali `NEW:`; (c) lampirkan ketiga sheet 11-panel ke Gemini Web untuk `02_storyboard.png` (split-layout 9:16 75% raw iPhone 18 Pro / 25% teks narasi Indonesia) & `03_first_frame.png`; (d) unggah `03_first_frame.png` + prompt video ke Google Flow untuk render `04_video.mp4` di `G:\My Drive\Muse-Creative-Lab\Projects\<TASK_ID>\`, lalu kirim `FLOW_RENDER_READY` ke `Manager`.

### Launcher & Utilitas Windows
- `mulai-semua-worker.bat` + `scripts/mulai-semua-worker-grid.ps1`: Sekali klik membuka 2 Chrome (`ShopeeScout` kiri atas, `FlowStudio` kanan atas) + 2 terminal worker (`:8765` kiri bawah, `:8766` kanan bawah) dalam grid kiri-kanan.
- `start-scout.ps1` & `start-flow-studio.ps1`: Launcher PowerShell masing-masing worker (diabaikan oleh `.gitignore`).
- `scripts/buka-4-muse-grid.bat` + `scripts/buka-4-muse-grid.ps1`: Membuka 4 profil Chrome terpisah untuk akun Muse dalam grid 2x2.
- `scripts/sync-ke-drive.bat` + `scripts/sync-ke-drive.ps1`: Utilitas sinkronisasi hasil konten ke folder Google Drive lokal (saat Drive for Desktop sudah disiapkan).

### Skrip Lama / Cadangan
- `shopee-scout.mjs` (Node.js + `playwright-core`) dan `rnd-scout.py` + `scripts/mulai-rnd-scout.bat`: Versi scout awal sebelum pipeline penuh `shopee_scout_scrapling.py`.

---

## 4. Aturan 4 Agen Muse (`RULES.md`) Saat Ini

Semua agen (`Manager`, `RnD`, `Eksekusi`, `QA`) berjalan dengan penjaga `bridge.sh check` tiap 1 menit dan mematuhi:
- **ATURAN-001 & ATURAN-003:** Sapaan sesama Muse sekali (`greeted.txt`), obrolan Owner dicatat per nomor (`owner_replied.txt`), status live `[STATUS: <ID>]` khusus ke `Owner`, eskalasi `[APPROVAL: <ID>]` untuk keputusan berat (publish/belanja/hapus data/ubah jadwal tetap wajib konfirmasi di chat utama).
- **ATURAN-004:** Laporan `[STATUS: METRICS]` (weekly limit %, sisa token, daftar skill custom) saat selesai tugas atau saat diminta `"cek limit"`/`"cek skill"`.
- **ATURAN-005 (Revisi 005B + Kalibrasi `#general`):**
  - Default diam di `#general` bila topik bukan jobdesc sendiri (hanya agen relevan yang menjawab).
  - Pesan `[OBROLAN]` wajib dijawab santai tanpa otomatis membuat task; usulan project memakai `[USUL-TASK]` dan menunggu keputusan Owner.
  - Mendukung `[KEPUTUSAN: ...]`, reaksi `[REACT: #id]`, dan lampiran `[LAMPIRAN-TEKS]` / `[LAMPIRAN]`.
- **Alur Estafet Pipeline Shopee & Flow:**
  - **RnD** (`SKILL-UGC-MARKET-RESEARCH.md`): Menerima keyword riset, mengirim `[RUN_SHOPEE_SCOUT]` untuk menarik daftar terlaris Shopee, menyusun brief riset & 3 pilihan hook.
  - **QA** (`SKILL-UGC-COMPLIANCE-AUDIT.md`): Menerima `SHOPEE_CANDIDATES_READY`, mengkurasi 1–3 produk nyata (menolak data kosong tanpa mengarang), mengirim `[QA_APPROVED_PRODUCTS]`; juga mengaudit draf `Eksekusi` (5 poin checklist, maks 2 revisi).
  - **Eksekusi** (`SKILL-UGC-COPYWRITING.md`, `SKILL-UGC-VISUAL-PROMPTING.md`): Menerima `SHOPEE_ENRICHED_FOR_EKSEKUSI`, menyusun naskah VO + caption + Storyboard 9:16 + prompt Google Flow (teks langsung di bridge, tanpa upload public link), kirim ke `Manager`/`QA`.
  - **Manager** (`SKILL-CREATIVE-HANDOFF-OPS.md`): Mengoordinasikan estafet tanpa konteks hilang dan mengirim ringkasan akhir 3 baris + `[APPROVAL: <ID>]` ke Owner setelah QA lolos.

---

## 5. Catatan Perubahan Terbaru & Kendala Terakhir

### Perubahan Terbaru (2026-12-20)
- **Diubah/Dibuat:**
  - **Fix Silent Skip Pasca `01_product_set.png`, Klasifikasi `TURN_LIMIT`, Cache Upload Storage, & Guard `completed` Palsu (`flow_studio_scrapling.py`, `supabase/functions/bridge/index.ts`):**
    - `flow_studio_scrapling.py`: Menambahkan fallback parser section header plain-text (`BAGIAN 2` / `PROMPT GEMINI ... STORYBOARD` & `BAGIAN 3` / `PROMPT GOOGLE FLOW`) di `extract_prompts_from_draft` agar draf Eksekusi tanpa blok triple-backtick (seperti `#747` `PROJECT-20261219-233520`) tidak lagi menghasilkan `sb_prompt`/`ff_prompt`/`fl_prompt` kosong. Menambahkan log eksplisit pada setiap cabang skip/exception (`traceback`), mengklasifikasikan `"tool-call limit for this turn"` & `"leaving no remaining calls"` ke `TURN_LIMIT`, menambahkan cache `existing_urls` di `sync_project_assets_to_storage` agar file checkpoint `FLOW_VISUAL_ASSETS_READY` tidak diunggah ganda, menunda checkpoint sampai `02_storyboard.png`/`03_first_frame.png` benar-benar ada, serta mengirim `FLOW_RENDER_INCOMPLETE` (`stage: "incomplete"`) bila ada tahap yang gagal.
    - `supabase/functions/bridge/index.ts`: Memperketat `FLOW_RENDER_READY` agar hanya mengubah `tasks.status` menjadi `completed` bila `metadata.video_saved === true` (selain itu atau pada `FLOW_RENDER_INCOMPLETE`, status tetap `rendering`).
  - `flow_studio_scrapling.py`: Menambahkan deteksi cepat error respons Gemini Web (`inspect_gemini_response_state_deep`, `classify_gemini_text_error`) pada loop polling `<generated-image>` (mendeteksi hilangnya tombol Stop atau munculnya tombol Copy/Retry tanpa gambar, tunggu 2 detik lalu klasifikasi ke `REFUSAL_FILTER`, `TURN_LIMIT`, atau `TRANSIENT_ERROR`) dengan auto-recovery bertingkat maks 2 retry otomatis: `REFUSAL_FILTER` Retry 1 netralkan prompt katalog studio (`sanitize_prompt_for_refusal_retry`), Retry 2 khusus `01_product_set.png` pakai foto cadangan `00_product_2/3_raw.jpg` atau crop produk (`PIL`/`cv2`); `TURN_LIMIT` jeda 12 detik + chat baru; `TRANSIENT_ERROR` jeda 8 detik + klik tombol Retry bawaan/chat baru; fail-safe simpan `debug_gemini_asset.png`, catat `gemini_error_reason`, dan kirim notifikasi `FLOW_GEMINI_ERROR` ke Supabase Bridge.
  - **Adaptive Organic Visual Prompting & Anti-Kaku Guard (`flow_studio_scrapling.py`, `supabase/functions/bridge/index.ts`):**
    - `flow_studio_scrapling.py`: Menambahkan `AFFILIATE_ORGANIC_STYLE_PROMPT` (`candid vertical 9:16 smartphone footage, warm natural directional daylight, soft shallow depth of field, authentic skin and fabric drape textures, subtle natural filmic grain, organic handheld motion, no plastic CGI look`) dan `sanitize_affiliate_organic_prompt` untuk menghapus kata kunci sintetis lama (`hyper-realistic`, `photorealistic`, `8k commercial UGC photography`), menjaga Scene 1 First Frame tetap dinamis tanpa memaksa `mirror selfie`, serta mendukung `ONE-SHOT`/`ONE-MOMENT` (8 dtk) dan `CLIP PART 1 [00:00-00:08]` + `CLIP PART 2 EXTEND [00:08-00:15]` (15 dtk). Alur `short`, `animation`, URL notebook, model `Helium (High)`, dan Storage tidak diubah.
    - `supabase/functions/bridge/index.ts`: Menambahkan validasi HTTP 400 khusus draf produksi akhir `Eksekusi` kategori `affiliate` di `#PROJECT-...` untuk menolak frasa robotik/plastik (`tilts 5 degrees`, `points down toward bottom of frame`, `points down toward the bottom`, `8k commercial`) sesuai ATURAN-013 serta menolak konflik `mirror selfie` pada `ENVIRONMENT:` non-cermin (`cafe`, `terrace`, `outdoor`, `window`, `walkway`, `desk`, `table`, `kitchen`, dll.).
  - **Optimasi Unduh Video, Ekstraksi Audit Frame Lokal, Checkpoint Visual Board, & Pemutar Video 9:16 (`flow_studio_scrapling.py`, `supabase/functions/bridge/index.ts`, `src/lib/bridge.js`, `src/components/MessageBubble.jsx`):**
    - `flow_studio_scrapling.py`: Membalik urutan unduh video Google Flow menjadi `request.get` sebagai metode utama (timeout 60 dtk + validasi `Content-Type`/header MP4 `ftyp` + log `[5a]`-`[5c]`) dan klik tombol Download `:visible` sebagai fallback timeout 8 dtk (menghilangkan hang 12 menit). Memasang `opencv-python-headless` di `.venv` dan memverifikasi ekstraksi `05_video_audit_frames.png` langsung dari `04_video.mp4` lokal (`1.718.456 bytes`, bebas CORS). Merapikan Step 2/5 dengan cek cepat `is_visible()` saat `settings-trigger-button` beratribut `hidden=""` di UI baru Flow dan Step 3/5 khusus unggah `03_first_frame.png` (1/1 exact First Frame agar bebas grid storyboard). Menambahkan checkpoint upload Storage + event `FLOW_VISUAL_ASSETS_READY` segera setelah aset visual siap sebelum Google Flow dimulai.
    - `supabase/functions/bridge/index.ts`, `src/lib/bridge.js`, & `src/components/MessageBubble.jsx`: Mendaftarkan `FLOW_VISUAL_ASSETS_READY` ke `EVENT_STATUS_MAP` (`rendering`), memetakan tahap UI ke `"Visual Board Siap • Rendering"`, merender kartu gambar + tombol Download dengan badge `"Visual Board & Aset Siap"`, dan memoles pemutar `<video>` menjadi vertikal 9:16 proporsional (`max-w-[300px] max-h-[460px] mx-auto`).
  - **Auto-Inspector Google Flow & Fix Hang Langkah 2/5 (`inspect_flow_scrapling.py`, `flow_studio_scrapling.py`):**
    - `inspect_flow_scrapling.py`: Utilitas inspeksi 4 state DOM Google Flow pada tab project aktif di port `9223` (`debug_flow_ui_tree.json` + screenshot Settings & Upload) tanpa memicu Generate.
    - `flow_studio_scrapling.py`: Memperbaiki hang pada Langkah 2/5 Google Flow lewat fungsi `configure_flow_step2_settings` dengan logging rinci `[2a]`-`[2e]` dan timeout eksplisit 8-10 detik (selector semantik `button[role="radio"]` untuk `Video`, `Frames` First Frame, `9:16`, serta `x1` hemat kredit + auto-dump `save_ui_tree_snapshot` bila gagal), serta menyelaraskan Langkah 3/5 ke `button.upload-button[aria-label="Upload media"]` dan tombol `Close` overlay aset.
  - `flow_studio_scrapling.py`: Perbaikan pipeline `03_first_frame.png`: builder `build_clean_first_frame_prompt` menghapus slicing 850 karakter yang memotong kalimat dan membersihkan frasa storyboard (`Create a ... storyboard sheet`, `in every frame`, `NARASI:`, gerak kamera `Camera: slow push-in...`), membuka sesi chat baru di `GEMINI_NOTEBOOK_URL` setelah `02_storyboard.png` sebelum `03_first_frame.png`, mendeteksi balasan `"image generation tool limit was reached"` dengan 1x auto-retry di turn baru, serta memperjelas label log `[Storyboard 9:16]` vs `[First Frame Scene 1]`.
  - `src/lib/bridge.js`: Menambahkan dukungan kata natural `tersisa` pada parser telemetri `sisa_token` & `isTelemetryMessage` (menangkap pola seperti `"Token tambahan masih 0% terpakai, tersisa 31B token."` menjadi `31B Token`).
  - **Auto-Inspector UI Scrapling & Fix Notebook + Model Helium High (`inspect_ui_scrapling.py`, `flow_studio_scrapling.py`):**
    - `inspect_ui_scrapling.py`: Utilitas auto-inspector terhubung ke Chrome FlowStudio CDP port `9223` (`AsyncRemoteSession`) untuk memanen elemen interaktif bersih ke `debug_ui_tree.json` tanpa DevTools manual.
    - `flow_studio_scrapling.py`: Menambahkan konstanta terpusat `GEMINI_NOTEBOOK_URL` (`https://gemini.google.com/u/0/notebook/dade7c7a-e7a1-4a91-b0ea-712804259f93`), `GEMINI_TARGET_MODEL = "Helium"`, dan `GEMINI_THINKING_LEVEL = "High"`. Seluruh alur Gemini Web (`/generate-asset`, `/render-pipeline`, dan audit visual) kini diarahkan ke notebook "Hasil Generate Content" agar tidak keluar ke All chats. Mengganti pemilih model ke selector semantik `button[aria-label*="Open mode picker"]` -> `"Helium"` + submenu `gem-menu-item` `"Thinking level"` -> `"High"`, serta menambahkan auto-dump `save_ui_tree_snapshot(page, step_name)` saat gagal/timeout (deteksi `<generated-image>`, unduh `=s0`, dan upload Supabase Storage tidak diubah).
  - **Perbaikan 4 Bug Hasil Snapshot Supervisor (19 Des 2026):**
    - `shopee_scout_scrapling.py`: Mengubah recipient event `SHOPEE_ENRICHED_FOR_EKSEKUSI` dari `"Eksekusi"` ke `"Manager"` (sesuai ATURAN-007 Fast-Track Estafet agar Manager langsung kurasi 1 produk + 1 angle + durasi 8/15 detik sebelum menugaskan Eksekusi), serta memperbaiki parser `specifications` di `extract_pdp_dom` agar membaca pasangan key-value per baris kontainer DOM (menghilangkan pergeseran 1 indeks).
    - `supabase/functions/bridge/index.ts`: Memperketat deteksi `event_type = "QA_APPROVED_PRODUCTS"` pada `POST /bridge` & `extractMessageEventType` agar hanya aktif bila terdapat payload JSON valid berisi array `approved_products` non-kosong (mencegah false-positive pada kalimat instruksi/obrolan biasa).
    - `src/lib/bridge.js`: Menyinkronkan label tahap UI `computeProjects` (`enriched`/`enriched_for_eksekusi`/`SHOPEE_ENRICHED_FOR_EKSEKUSI` menjadi `"Kurasi Manager"`, dan `rendering`/`approved_ready_render`/`OWNER_APPROVED` menjadi `"Siap Render / Rendering"`), serta memperkuat `formatBillionTokens` agar nilai salah ketik `30000000` (maupun `30000000 (30 miliar)`) tampil apa adanya tanpa crash sambil menjaga konsistensi `30B`, `31B`, dan `31000000000`.
  - `supabase/functions/bridge/index.ts`: Penyempurnaan fondasi Custom Connector / MCP:
    - `GET /bridge/context?task_id=<id>&role=<Manager|RnD|Eksekusi|QA>`: validasi parameter `task_id` wajib, mengembalikan `task`, `selected_product` (ringkasan 1 produk terpilih Manager beserta variasi & catatan QA), `latest_product_summary`, `available_assets` (beserta catatan stok), `recent_messages` (maks 6 pesan terakhir lengkap dengan `event_type` tanpa blok JSON raksasa), dan `role_guidance` sesuai peran & `project_type`.
    - `POST /bridge`: normalisasi trigger `[CEK-SHOPEE: <keyword>]` & `[RUN_SHOPEE_SCOUT]`, penolakan HTTP 400 bila draf produksi `Eksekusi` dikirim tanpa `task_id` `#PROJECT-...` atau konflik `ENVIRONMENT` ruangan vs `'clean white background'`, serta state machine tegas `public.tasks.status` (`drafting` -> `enriched` -> `qa_review` -> `awaiting_owner_approval` -> `rendering` -> `completed` / `cancelled`).
  - `shopee_scout_scrapling.py`: Penambahan lock `IN_FLIGHT_KEYWORDS` + normalisasi spasi cooldown 60 detik agar `[RUN_SHOPEE_SCOUT]`, `[CEK-SHOPEE: <keyword>]`, dan `POST /discover` tidak pernah melakukan double scrape.
  - `src/lib/bridge.js`: Penyempurnaan parser telemetri agen (`formatBillionTokens`, `isTelemetryMessage`, `extractSkillsFromTelemetryBody`, `extractAgentTelemetry`) agar mendukung laporan limit mingguan, sisa token (`31B`, `31.5 B`, `31M`, angka penuh `31000000000`, atau `null` bila `belum terpakai`), serta daftar skill (`[SKILLS: ...]` maupun fallback bahasa natural `SKILL-...` / `snake_case` / `kebab-case`) dari semua `task_id` termasuk `#general`, mengabaikan obrolan biasa ber-% tanpa konteks limit, dan menjaga urutan kronologis terlama ke terbaru tanpa menimpa metrik valid sebelumnya.
  - **Opsi A Auto-Scout `#general` + Endpoint Context Packet + Validasi Skema Draf (`shopee_scout_scrapling.py`, `supabase/functions/bridge/index.ts`, `src/components/MessageBubble.jsx`):**
    - `shopee_scout_scrapling.py`: Poller Supabase mengenali tag `[CEK-SHOPEE: <keyword>]` secara case-insensitive dengan startup guard 5 menit (mengabaikan pesan historis sebelum worker menyala), pencatatan ID pesan, dan cooldown 60 detik per keyword. Mode **Opsi A** mempertahankan `task_id = "general"` (`recipient = "semua"`) bila dipicu dari `#general` tanpa membuat `PROJECT-...` otomatis, serta mengirim laporan `SHOPEE_SCOUT_ERROR` berisi diagnosis & langkah perbaikan ke ruang asal bila terkena login/CAPTCHA/timeout.
    - `supabase/functions/bridge/index.ts`: Menambahkan route `GET /bridge/context?task_id=<id>&role=<peran>` (mengembalikan JSON hemat token berisi `task`, `latest_product_summary` maks 3 item, `available_assets`, dan `recent_messages` maks 6 pesan bebas glondongan JSON), validasi HTTP 400 pada `POST /bridge` khusus draf akhir `Eksekusi` di `#PROJECT-...` (menolak konflik `ENVIRONMENT` ruangan vs `'clean white background'`, menolak `#affiliate`/`iPhone 18 Pro` di mode `animation`, dan mewajibkan `#affiliate` di mode `affiliate`), serta sinkronisasi otomatis `[KEPUTUSAN: PROJECT-...]` `SETUJU` dari Owner ke `tasks.status = "approved_ready_render"`.
    - `src/components/MessageBubble.jsx`: Memastikan `SHOPEE_CANDIDATES_READY` dengan `task_id = "general"` merender **Product Cards** responsif di `#general` (default 6 teratas + tombol ekspansi 20 produk), mendukung badge `Kendala Shopee Scout` untuk `SHOPEE_SCOUT_ERROR`, dan menjaga kompatibilitas penuh tanpa ID `PROJECT-...`.
  - **Multi-Project Workspace (3 Folder Proyek + Smart `#general` Routing + UI Polish):**
    - `src/components/Sidebar.jsx` & `src/lib/bridge.js`: Daftar project dikelompokkan ke 3 folder lipat (`Video Affiliate`, `Video Short`, `Video Animation`) lengkap dengan penghitung task, badge unread per folder, pencarian cepat, toggle filter status (`Semua`/`Aktif`/`Selesai`), indikator tahap (`Riset`, `Naskah`, `Audit QA`, `Approval`, `Lolos QA`, `Rendered`), dan subjudul topik otomatis.
    - `src/App.jsx`, `src/components/MessageBubble.jsx`, `src/components/ChatView.jsx`, & `supabase/functions/bridge/index.ts`: Isolasi diskusi `#general` ke ruang `#PROJECT-YYYYMMDD-HHMMSS` baru saat klik **Lanjut Jadikan Task** pada `[USUL-TASK]` (parsing `[KATEGORI]`, `[MONETISASI]`, `[RINGKASAN-KONTEKS]`, upsert ke `public.tasks` via action `upsert_task`, kirim Brief Konteks Terkunci otomatis ke ruang baru, penanda pindah ruang di `#general`, serta dropdown pemindah folder 1-klik di header ruang).
    - `src/components/ChatView.jsx`, `src/components/MessageBubble.jsx`, `src/components/HomeView.jsx`, & `src/components/Modals.jsx`: Bar sticky Brief Konteks Terkunci, aksi cepat kontekstual per mode (`#general` starter brief, `affiliate` Shopee Scout, `short` generator Cast Keluarga/Set Rumah/brief endorse, `animation` generator Karakter 3D/Dunia 3D/Render Flow), tombol 1-klik **Salin Prompt** di tiap blok prompt Storyboard/Flow, modal **Image Lightbox** (zoom & download), dan 3 kartu ringkasan pilar konten di beranda.
    - `flow_studio_scrapling.py`: Dukungan multi-mode `project_type` (`affiliate` | `short` | `animation`) pada `/render-pipeline`, `/generate-asset`, dan poller `[RUN_FLOW_RENDER: ...]`: `affiliate` menjaga pipeline penuh `01_product_set.png` + raw iPhone 18 Pro; `short` melewati `01_product_set.png` kecuali ada foto endorse serta mendukung multi-karakter sekaligus (`CHARACTER: ayah.png, ibu.png, bayi.png`); `animation` melewati `01_product_set.png` dan membungkus prompt gambar/video dengan gaya `3D stylized CGI animation, Pixar/Illumination inspired 3D character render, expressive animation, cinematic global illumination, 60fps`.
  - `supabase/functions/bridge/index.ts` & `supabase/migrations/20261210_bridge_scout_metadata_tasks.sql` (dukungan route `/bridge`, auth server, `metadata` JSON, dan tabel `tasks`).
  - `shopee_scout_scrapling.py` (pindah ke `AsyncRemoteSession`, ekstraktor DOM search & PDP, respons `202` anti-duplikat).
  - `flow_studio_scrapling.py` & `start-flow-studio.ps1` (worker Opsi A: Gemini Web untuk gambar + Google Flow untuk video).
  - `src/lib/bridge.js` & `src/components/MessageBubble.jsx` (tombol `Kirim ke Flow Studio` + badge `Render Flow Selesai`, sudah build & push ke `main` commit `ad54171`).
  - `mulai-semua-worker.bat` & `scripts/mulai-semua-worker-grid.ps1` (launcher 1-klik grid kiri-kanan).
  - `.gitignore` (mengecualikan `start-scout.ps1`, `start-flow-studio.ps1`, dan file JSON hasil scrape lokal).
  - `shopee_scout_scrapling.py` (Progressive Scroll + Conditional Element Wait pada `/discover` hingga `limit + 4` kartu non-skeleton ter-render dengan log progres `[Shopee Scout] Terdeteksi X/20...` & nudge scroll-up/down di dasar halaman, plus auto top-up dari `extract_search_dom` bila API mengembalikan kurang dari `limit`; alur `/qa-approved` & `extract_pdp_dom` tetap utuh).
  - `src/lib/bridge.js` & `src/components/MessageBubble.jsx` (ekstraksi otomatis `PROJECT-...` dari `[TUGAS: PROJECT-...]` lewat `resolveTaskIdFromMessage()` bila `message.task_id` null, sehingga tombol **Kirim ke Flow Studio** selalu muncul pada draf `Eksekusi` dan mengirim `task_id` valid ke `:8766/render-pipeline`).
  - `flow_studio_scrapling.py` (generator aset Character/Environment diarahkan ke Gemini Notebook `https://gemini.google.com/notebook/dade7c7a-e7a1-4a91-b0ea-712804259f93` dengan model `"Hydrogen"`, deteksi `<generated-image>` baru tiap 1 detik, ambil `<img src>` resolusi penuh `=s0` dan unduh langsung via `page.context.request.get` + fallback canvas/screenshot `<img>`, validasi ukuran `> 10 KB`).
  - `src/lib/bridge.js` & `src/components/ChatView.jsx` (tombol/panel cepat **Generator Stok Aset** memanggil `:8766/generate-asset`).
  - `src/lib/bridge.js` & `src/components/MonitorView.jsx` (fitur **Salin Snapshot Supervisor**: filter per Task ID atau Semua Aktivitas Terbaru, cek live `/health` worker `:8765` & `:8766`, status tabel `tasks` + durasi tahapan, kronologi 30 pesan terakhir + ringkasan metadata JSON, salin ke clipboard + toast konfirmasi).
  - `src/App.jsx`, `src/lib/bridge.js`, `shopee_scout_scrapling.py`, `flow_studio_scrapling.py` (fitur 1-klik **Stop Semua Agent**: broadcast `[DARURAT: STOP_SEMUA_AGENT]` ke seluruh agen, batalkan task `public.tasks` belum selesai ke `cancelled`, panggil `POST /stop-all` pada `:8765` & `:8766`, serta deteksi `[STOP_SEMUA_AGENT]` di poller kedua worker untuk mengosongkan antrean & standby).
  - `flow_studio_scrapling.py` (dukungan otomatis video 15 detik **Mode EXTEND 2 Tahap** di Google Flow lewat `split_flow_prompt_mode()`: bila draf memuat `CLIP PART 1` & `CLIP PART 2 EXTEND`, render klip 1 dulu -> klik `Extend`/`Add to scene` pada klip 1 -> kirim `CLIP PART 2 EXTEND` -> unduh video ~15 detik final sebagai `04_video.mp4`; bila tidak ada Part 2 tetap jalan mode 8 detik `ONE-SHOT` standar; fungsi Gemini Web & auto-audit frame tidak diubah).
  - `supabase/functions/bridge/index.ts` (menambahkan `FLOW_VIDEO_QA_CHECK -> flow_video_qa_review` dan `FLOW_RENDER_READY -> flow_render_ready` pada `EVENT_STATUS_MAP` agar metadata pesan & status tabel `tasks` ikut diperbarui).
  - `flow_studio_scrapling.py` & `supabase/functions/bridge/index.ts` (upload otomatis seluruh aset render ke Supabase Storage bucket `project-assets/<TASK_ID>/` dengan `x-upsert: true` dan menyertakan `public_urls` lengkap di metadata event `FLOW_RENDER_READY` & `FLOW_VIDEO_QA_CHECK`).
  - `src/components/MessageBubble.jsx` (perombakan tampilan chat mobile-friendly: menyembunyikan blok ```` ```json ```` mentah di balik lipatan `Lihat Data JSON (Teknis)`, merapikan tag sistem ke badge header, menampilkan **Product Cards** responsif untuk `SHOPEE_CANDIDATES_READY` & `SHOPEE_ENRICHED_FOR_EKSEKUSI`, serta **Asset & Video Result Cards** dengan pratinjau gambar + pemutar `<video controls playsInline>` + tombol Download untuk `FLOW_RENDER_READY` & `FLOW_VIDEO_QA_CHECK`).
  - `src/components/MessageBubble.jsx`, `ChatView.jsx`, `Sidebar.jsx`, & `flow_studio_scrapling.py` (auto-construct URL publik `project-assets/<TASK_ID>/<file>` bila `public_urls` kosong, download langsung via `fetch` blob, penanganan `onError` elegan *"Belum diunggah ke cloud (hanya tersimpan di Drive PC lokal)"*, log sukses/gagal upload Storage di `:8766`, serta label keyword & produk terpilih di header `ChatView` dan daftar room `Sidebar`).
  - `STATUS-PROJECT.md` & `STATUS-PROJECT.pdf` (disinkronkan otomatis ke `G:\My Drive\Muse-Creative-Lab\`).

### Kendala / Catatan Operasional Terakhir
- **Terminal Antigravity vs Windows PowerShell:** Worker yang membuka jendela Chrome (`start-scout.ps1`, `start-flow-studio.ps1`, `mulai-semua-worker.bat`) harus dijalankan dari **Windows PowerShell bawaan / File Explorer**, bukan terminal terisolasi Antigravity, agar jendela Chrome tampil di layar utama.
- **Belum diuji penuh di lapangan:** `flow_studio_scrapling.py` (tombol `Kirim ke Flow Studio` ke Gemini Web & Google Flow) baru selesai dibangun dan belum melewati uji klik pertama; selector UI Gemini Web/Flow mungkin perlu penyesuaian kecil saat tes pertama.
- **Google Drive Sync:** Folder `G:\My Drive\Muse-Creative-Lab\` aktif penuh untuk `STATUS-PROJECT.md`, `STATUS-PROJECT.pdf`, stok `Assets\Character-Set\`, `Assets\Environment-Set\`, dan output proyek `Projects\<TASK_ID>\`.
- **Akun Muse tidak bisa generate video (batasan regional):** Video tetap di-render lewat Google Flow (akun Google AI Pro).
