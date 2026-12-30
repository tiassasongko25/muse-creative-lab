# STATUS-PROJECT — Muse Creative Lab

- **Terakhir diperbarui:** 2026-12-30 15:25 WIB
- **Direktori proyek:** `C:\Users\Tias\.gemini\antigravity\scratch\bridge-tim-muse-react`
- **Salinan otomatis Google Drive:** `G:\My Drive\Muse-Creative-Lab\STATUS-PROJECT.md` dan `G:\My Drive\Muse-Creative-Lab\STATUS-PROJECT.pdf`
- **Arsip changelog lama (`<= 2026-12-25`):** `CHANGELOG-ARCHIVE.md`
- **URL produksi (Netlify):** `https://muse-creative-lab.netlify.app/`
- **Repositori GitHub:** `https://github.com/tiassasongko25/muse-creative-lab` (auto-deploy Netlify dari branch `main`)
- **Catatan keamanan:** Dokumen ini sengaja tidak memuat token, API key, atau kunci rahasia apa pun.

---

## 1. Arsitektur Aplikasi Web V2 (`src/`)

Dibangun dengan **React + Vite + Tailwind CSS**, terhubung ke **Supabase** (Realtime + polling cadangan 10 detik yang otomatis jeda saat tab tersembunyi/hibernasi) dan 4 worker lokal via HTTP. Code-splitting memakai `React.lazy()` + vendor chunks (`vite.config.js`, seluruh chunk JS `< 500 kB`).

- **Multi-Project Workspace (3 Folder Proyek + Arsip):**
  - `affiliate` (**Video Affiliate**), `short` (**Video Short** keluarga/endorse), `animation` (**Video Animation 3D**), plus tab filter ke-4 **Arsip** (`archive_task`/`unarchive_task`).
  - Smart `#general` routing: usulan `[USUL-TASK]` membuat ruang `#PROJECT-YYYYMMDD-HHMMSS` baru lengkap dengan Brief Konteks Terkunci.
- **Kontrol Produksi & Anti-Macet 1-Klik (`MessageBubble.jsx`, `ChatView.jsx`, `bridge.js`):**
  - **Pemilih Foto Produk 1-Klik (`ProductPhotoPicker`):** Pada kartu `SHOPEE_ENRICHED_FOR_EKSEKUSI` dan **Approval 1: Izin Render (Flow Studio)** kategori `affiliate`, Owner bisa klik maks 6 thumbnail galeri atau **Upload Foto Sendiri** (base64 -> `POST :8766/select-product-image`) untuk mengganti `00_product_raw.jpg` tanpa membuka Drive.
  - **Approval 2 Tahap & 1-Klik `"Setuju & Render Sekarang"`:** Membedakan & mengunci otomatis **Approval 1: Izin Render** vs **Approval 2: Siap Publish Final**; tombol utama mengirim `[KEPUTUSAN: <ID>] SETUJU` sekaligus memicu `:8766/render-pipeline`.
  - **Partial Regenerate 1-Klik (`PartialRegenerateBar`, `RetryFailedStageBar`):** Tombol **Ulang Tahap Gagal (`{failed_stage}`)** pada kartu `FLOW_RENDER_INCOMPLETE`, serta **Ulang Storyboard**, **Ulang First Frame**, dan **Ulang Video Flow (Edit Prompt)** (`POST :8766/retry-stage` + `Smart Resume [SKIP]`) pada kartu `FLOW_VISUAL_ASSETS_READY` dan `PublishKitCard`.
  - **Publish Kit + Safe-Zone (`PublishKitCard`):** Pemutar video 9:16 + toggle **Cek Safe-Zone** TikTok/Reels, **Download MP4**, salin 1-klik Caption TikTok/Reels/Teks Layar, tautan Shopee, dan tombol **Tandai Sudah Publish** (`mark_published`).
- **Monitoring, Trend Lab & Kontrol Global (`MonitorView.jsx`, `TrendLabView.jsx`, `Sidebar.jsx`, `HomeView.jsx`):**
  - **Live Background Studio:** Status realtime 4 worker (`:8765`, `:8766`, `:8767` Realtime WebSocket, `:8768`), badge **Self-Heal DOM (`cached_selectors_count`)** pada `:8766`, SSE **Live Log Stream**, intip screenshot, tombol buka/sembunyikan Chrome, **Salin Snapshot Supervisor**, dan **Restart Studio BG** (`POST :8767/restart-studio` + fallback `muse-studio://restart`).
  - **Trend & Prompt Lab (`TrendLabView.jsx`):** Scout TikTok 1-klik, Auto-Scout 5 kategori, upload MP4 lokal, dan Bank Memori Visual Adaptif (`Gold Reference`).
  - **Menu Drop-Side Sesi Pak Bos Tias (`Sidebar.jsx`):** Kontrol global **Pause/Aktifkan Agent (Hibernasi 0% token)** dan **Stop Semua Agent** (`JOB_GENERATION` + cancel tasks + stop 4 worker).

---

## 2. Backend Supabase (`supabase/functions/bridge/index.ts`)

Edge Function `bridge` aktif di produksi (`npm run deploy:bridge`, CLI `supabase v3.8.0`):
- **Konteks & Memori:** `GET /bridge/context` (paket konteks terstruktur per `task_id` & `role` + injeksi `adaptive_visual_references` + `pending_approval_stage` + `render_completed`), `GET /bridge/references`, `GET/POST /bridge/hibernation` (`public.app_settings`).
- **State Machine & 4 Guard V2:** Mencegah regresi status `completed -> rendering` pasca publish approval, soft-dedup 45 detik, validasi ketat `[QA_APPROVED_PRODUCTS]` ber-JSON, dan 4 Guard HTTP 400 untuk draf akhir `Eksekusi` affiliate (wajib `FORMAT_AUDIO:`, wajib `BAGIAN 2B` + blok `Audio:` di `BAGIAN 3`, anti istilah AI/DSLR, wajib interaksi fisik produk).
- **Action & Storage:** Mendukung `upsert_task`, `archive_task`, `unarchive_task`, `mark_published`, `save_viral_reference`, `toggle_gold_reference`, `delete_viral_reference`, serta bucket publik `project-assets/<TASK_ID>/`.

---

## 3. 4 Worker Zero-Window Lokal (Rp 0 Biaya API)

Dijalankan sunyi lewat `start-background-studio.vbs` / `scripts/start-background-studio.ps1` (auto-close Chrome idle 5 menit, pewarisan token aman, `JOB_GENERATION` anti-hasil basi):
1. **Shopee Scout (`shopee_scout_scrapling.py`, `:8765` | Chrome `C:\ShopeeScout` CDP `:9222`):**
   - Hidden Native Chrome (Zero-Taskbar Win32), progressive scroll `/discover` (merge API + DOM harga/terjual/rating/stok), antrean aman `[QA_APPROVED_PRODUCTS]`, deduplikasi `[CEK-SHOPEE]` cooldown 300 detik.
   - **Filter Foto Produk Bersih 3 Lapis + Split/Wajah:** Isolasi PDP (`item.images` + `tier_variations`, `docY < 1050`), hard-reject `< 350px` & rasio infografis (`< 0.72` / `> 1.38`), skor CV/PIL (`collage_grid -50`, `split_two_panel -45`, `contains_human_face -35`, `heavy_text_infographic -60`, `white_promo_layout -25`), simpan foto terbaik ke `00_product_raw.jpg` dan cadangan #2 ke `00_product_2_raw.jpg`.
2. **Flow Studio (`flow_studio_scrapling.py` + `gemini_http_engine.py`, `:8766` | Chrome `C:\FlowStudio` CDP `:9223`):**
   - **Arsitektur Hybrid 2-Nyawa (Rp 0 API):** **Nyawa 1 (`gemini_http_engine.py`)** memakai `gemini-webapi` HTTP direct (`temporary=True`, JPEG ringan `<= 1280px`), penyimpanan cookie terisolasi `~/.muse-gemini-session/` terkunci `icacls` (auto-harvest full cookie set dari Chrome `:9223`), serta pre-flight daily quota check (cache 60d, fail-open, hard-stop `EXIT_CODE=4` bila `limit_reached`); **Nyawa 2 (Auto-Fallback)** memakai Patchright CDP stealth + Hidden Native Chrome + Self-Healing DOM + Hardened 2-Phase Timer (`STUCK_SPINNER` 65d, `NANO_BANANA_STALL` 160d/230d, `Aspect ratio: 9:16`, Smart Pause 120d).
   - **Google Flow (Veo), Vision Hybrid & Kontrol Tahap:** Vision teks hybrid (`/analyze-reference-frames` & audit video) bebas artefak DOM, Google Flow `ONE-SHOT` (8d) & `EXTEND` (15d), auto-approve kredit maks 1x/klip, audit frame `05_video_audit_frames.png`, upload Supabase Storage, serta endpoint `GET /gemini-quota`, `POST /refresh-gemini-cookies`, `POST /retry-stage`, dan `POST /select-product-image`.
3. **Muse Wake Watcher (`muse_wake_watcher.py`, `:8767` | Chrome CDP `:9224–:9227`):**
   - Supabase Realtime WebSocket (`websockets==17.4` di `.venv`) + fallback poll, Smart Context Wake + coalescing 25 detik per-role, Cold-Start Guard & verifikasi DOM nyata, serta `POST /restart-studio` (terproteksi `Origin` + cooldown 15 detik).
4. **TikTok Scout (`tiktok_scout_scrapling.py`, `:8768` | Chrome `C:\TikTokScout` CDP `:9228`):**
   - 100% No-Login / Guest Mode via Web Search + `yt-dlp` + fallback TikWM untuk video TikTok Shop, auto-geser kandidat, upload MP4 lokal (`/analyze-local-video`), dan bedah Visual DNA V2 lewat `:8766/analyze-reference-frames`.

---

## 4. Aturan 4 Agen Muse (`ATURAN-016` — Real-TikTok Adaptive Engine V2)

- **RnD:** Riset produk & tren visual TikTok, kirim kandidat + brief terstruktur.
- **QA:** Audit kelayakan produk (`[QA_APPROVED_PRODUCTS]` ber-JSON valid) & audit visual video akhir (`05_video_audit_frames.png`).
- **Eksekusi:** Menyusun naskah & prompt V2 (`FORMAT_AUDIO:` default `SILENT_ACTION_BROLL` / `HANDS_ONLY_POV` / `CASUAL_NATIVE_TALK`, `BAGIAN 2A` Storyboard 3-panel vertikal, `BAGIAN 2B` First Frame tunggal bersih, `BAGIAN 3` Google Flow dengan blok `Audio:` terkunci & interaksi fisik nyata, bebas kata kunci AI/DSLR/bokeh).
- **Manager:** Mengoordinasikan estafet cepat (`SHOPEE_ENRICHED_FOR_EKSEKUSI -> Manager`), kurasi 1 produk + 1 angle, dan kirim `[APPROVAL: <ID>]` ringkas ke Owner.

---

## 5. Catatan Perubahan Terbaru (`>= 2026-12-26`)

> Riwayat perubahan `<= 2026-12-25` diarsipkan di `CHANGELOG-ARCHIVE.md`.

### 2026-12-30
- **TikTok Freeze Gate + Audit Video Gate & Kronologis `PublishKitCard` (`bridge/index.ts`, `tiktok_scout_scrapling.py`, `muse_wake_watcher.py`, `flow_studio_scrapling.py`, `bridge.js`, `ChatView.jsx`, `MessageBubble.jsx`):**
  - **Hard Freeze Gate TikTok Scout:** `[SCOUT-TIKTOK: ...]` / `TIKTOK_SCOUT_STARTED` mengunci proyek ke `awaiting_tiktok_dna` (draf `Eksekusi` ditolak HTTP `409 PIPELINE_FROZEN_TIKTOK_SCOUT`, watcher `:8767` menahan wake `Eksekusi`), hanya terbuka (`tiktok_dna_ready`) saat `TIKTOK_TREND_READY` membawa `db_saved: true` & `saved_count > 0` (atau `TIKTOK_SCOUT_ERROR` -> `tiktok_scout_failed`, plus action `unfreeze_tiktok_gate` untuk tombol **Buka Kunci Manual** di banner Freeze `ChatView.jsx`).
  - **Pemisahan Status Pasca-Render & Kronologis `PublishKitCard`:** `FLOW_RENDER_READY` kini menyetel `awaiting_video_audit` (bukan `completed`), `QA` revisi menyetel `video_revision_needed`, dan `QA` lolos menyetel `ready_to_publish`. `PublishKitCard` hanya tampil setelah `isVideoAuditPassed === true` dan dirender **kronologis** menempel di pesan audit/approval final (ditambah pil `📦 Publish Kit` di Sticky Brief Bar).
- **Fix Bug `NameError: name 'm' is not defined` di Poller TikTok Scout (`tiktok_scout_scrapling.py`):**
  - Memperbaiki referensi `m.get("recipient")` menjadi `msg.get("recipient")` pada blok Trigger 2 Auto-Chain (`Manager -> Eksekusi`) agar poller `:8768` bebas spam error.

### 2026-12-29
- **Fix Timeout, Cache-Recovery, 2-Gelombang Refresh Semua & Polesan UI Kartu Agen (`src/lib/bridge.js`, `src/components/HomeView.jsx`, `muse_wake_watcher.py`):**
  - `muse_wake_watcher.py`: Naikkan timeout `POST /scrape-usage` (`44d` single / `85d` semua) dan pastikan pesan `error` tidak pernah kosong saat `TimeoutError`.
  - `src/lib/bridge.js`: Naikkan timeout `scrapeMuseUsage()` (`45d` single / `90d` semua), pesan error eksplisit (tanpa teks kosong setelah `:`), serta tambah fallback verifikasi 1x ke `GET :8767/usage-cache` saat timeout agar data baru tetap dianggap sukses.
  - `src/components/HomeView.jsx`: Ubah **Refresh Semua** menjadi 2 gelombang paralel (`Manager`+`RnD` lalu `Eksekusi`+`QA`), auto-hapus error merah saat data baru masuk, hapus duplikasi `WIB` (`Settings · HH.MM WIB`), dan sejajarkan kotak `Limit Mingguan` di seluruh 4 kartu (`flex-1` pada deskripsi).

### 2026-12-28
- **Refresh Limit Akun Muse 0% Token via Modal Settings (`muse_wake_watcher.py`, `supabase/functions/bridge/index.ts`, `src/lib/bridge.js`, `src/components/HomeView.jsx`, `src/components/ChatView.jsx`):**
  - `muse_wake_watcher.py` (`:8767`): Tambah `POST /scrape-usage` (`Manager|RnD|Eksekusi|QA|semua`, paralel `asyncio.gather` + lock per-role) dan `GET /usage-cache` (`logs/muse_usage_cache.json`). Membuka modal `Settings -> General` di Chrome headless profil Muse (CDP `9224-9227`), mengekstrak `weekly_used_percent`, `weekly_remaining_percent`, `weekly_reset_short`, dan `additional_tokens_left` tanpa memakai token LLM, lalu sync non-blocking ke cloud.
  - `supabase/functions/bridge/index.ts` (deployed): Tambah `GET/POST /bridge/usage-snapshot` di `public.app_settings` (key `muse_usage_snapshot`) dengan merge per-role.
  - `src/lib/bridge.js`, `src/components/HomeView.jsx`, & `src/components/ChatView.jsx`: Tambah ikon tombol **Refresh** di pojok kanan atas tiap kartu agen + **Refresh Semua** dengan animasi `animate-spin`/`animate-pulse`, highlight hijau sukses, timestamp `Settings • HH.MM WIB`, pintasan **Buka Chrome** saat `needs_login`, serta menghapus tombol cepat **Cek Limit & Skill** dari `#general`.
- **Fix Production Terpadu: `/select-product-image`, Preview Drive Nyata, Auto-Sync Produk, TikTok Auto-Chain `automotive`, & Guard Regresi Approval 2 (`flow_studio_scrapling.py`, `shopee_scout_scrapling.py`, `tiktok_scout_scrapling.py`, `bridge/index.ts`, `bridge.js`, `MessageBubble.jsx`):**
  - `flow_studio_scrapling.py`: Fix `NameError` pada `POST /select-product-image` (pakai `httpx`/fallback `Request`/`urlopen` + strip `@resize_w\d+_nl\.\w+` & `_tn` + validasi PIL + tulis `.product_image_locked_by_owner` + hapus `01_product_set.png` lama + kembalikan `width`, `height`, `bytes`, `saved_at`), tambah `GET /project-product-image?task_id=...`, dan tambah `_sync_selected_product_raw_image()` di awal `/render-pipeline`.
  - `src/lib/bridge.js` & `src/components/MessageBubble.jsx`: Tambah `getProjectProductImageUrl()`, batasi `ProductPhotoPicker` khusus pada **Approval 1: Izin Render** `affiliate`, isolasi galeri HANYA untuk produk terpilih + strip `@resize_w24_nl.webp`, tampilkan pratinjau live **Aktif di Drive**, dan hanya pindahkan badge `Aktif` + tampilkan dimensi/KB setelah HTTP 200 `{ ok: true }`.
  - `shopee_scout_scrapling.py`: Tambah `normalize_shopee_image_url()` menghapus `@resize_w\d+_nl` & `_tn` sebelum evaluasi dan sebelum simpan ke `shopee_enriched_eksekusi.json`.
  - `tiktok_scout_scrapling.py` & `supabase/functions/bridge/index.ts` (deployed): Nonaktifkan Auto-Chain pada `SHOPEE_ENRICHED_FOR_EKSEKUSI` (ganti ke pesan kurasi `Manager -> Eksekusi`), tambah kategori `"automotive"`, dan cegah regresi status `completed`/`published -> awaiting_owner_approval` pada Approval 2 pasca-render (`last_event: AWAITING_FINAL_PUBLISH_APPROVAL`).
- **Autonomous Multi-Shot Renderer (1–4 Klip = 8–32 dtk) + Auto-VO Indonesia (`flow_studio_scrapling.py`, `supabase/functions/bridge/index.ts`):**
  - Upgrade `extract_prompts_from_draft()` mendukung `DURASI_MODE` (`8S_1CLIP`..`32S_4CLIPS`), `FORMAT_AUDIO: AMBIENT_PLUS_AUTO_VO`, `VOICE_GENDER` (`wanita`|`pria`), `scene_first_frames` (`[SCENE 1..4 FIRST FRAME]`), `scene_flow_prompts` (`[SCENE 1..4 FLOW]`), dan `vo_segments` (`VO SCENE 1..4` / `Naskah VO`) secara backward-compatible dengan draf 1-klip lama.
  - Loop Multi-Shot di `/render-pipeline`: generate `03_first_frame_s1..sN.png` via Hybrid Engine + Smart Resume `[SKIP]` + Hard-Stop per scene; render `04_clip_s1..sN.mp4` di Google Flow + Smart Resume `[SKIP]` per klip; dan `build_auto_vo_and_stitch_video()` (Auto-VO `edge-tts` `id-ID-GadisNeural`/`id-ID-ArdiNeural` `rate=+6%` + FFmpeg stitcher normalisasi 30fps/aac48kHz + trim 0.2s hard-cut + audio mixing ambient 0.38 & VO 1.0 + cadangan `04_video_ambient_only.mp4`).
  - Memperbarui `role_guidance` (ATURAN-017) dan Guard V2 #1/#2 di `supabase/functions/bridge/index.ts` (deployed) agar menerima `AMBIENT_PLUS_AUTO_VO` dan blok `[SCENE 1 FIRST FRAME]` / `[SCENE 1 FLOW]`.
- **Resolusi Model Dinamis `Neon`, Full-Size PNG, Portrait Guard & Diagnostik Fallback (`gemini_http_engine.py`, `flow_studio_scrapling.py`):**
  - Resolusi model HTTP kini memanggil `client.list_models()` (cached & dicetak sekali ke log) dengan prioritas default `GEMINI_HTTP_MODEL=neon` (`neon -> carbon -> pro -> default`).
  - Unduhan gambar HTTP memakai `full_size=True`, konversi ulang bersih ke format PNG valid via `PIL.Image` (mencegah bytes JPEG berkedok `.png`), menyertakan dimensi `WxH` + `bytes` pada log, dan menolak otomatis hasil landscape (`WRONG_ASPECT_RATIO`) saat `require_portrait=True` (mis. `03_first_frame.png`) agar jatuh ke Nyawa 2 (Patchright Chrome 9:16).
  - Log `[!] [FALLBACK_TO_BROWSER]` kini menampilkan `detail` dan `response_snippet` (maks 220 char) agar penyebab `NO_IMAGE_GENERATED` langsung terbaca di Live Log Stream.
- **Arsitektur Hybrid 2-Nyawa untuk Flow Studio (`gemini_http_engine.py`, `flow_studio_scrapling.py`, `src/lib/bridge.js`, `src/components/MonitorView.jsx`, `.gitignore`):**
  - Membuat modul mandiri `gemini_http_engine.py`: penyimpanan cookie aman di `~/.muse-gemini-session/` (`icacls` Windows, tanpa log nilai cookie), `harvest_cookies_from_flowstudio_cdp(:9223)` untuk full cookie set, `check_daily_quota()` (cache 60d, fail-open aman), `generate_image_http()` (temporary chat, JPEG ringan `<= 1280px`, validasi PIL + exit code `0-5`), dan `analyze_vision_http()`.
  - Integrasi `GEMINI_IMAGE_DRIVER=hybrid` di `flow_studio_scrapling.py`: pre-flight gate (hard-stop cepat `quota_limit` bila `limit_reached`), `generate_image_asset_hybrid()` (Nyawa 1 HTTP + auto-harvest 1x bila `AUTH_EXPIRED` -> Nyawa 2 auto-fallback Patchright Browser), vision teks hybrid untuk `/analyze-reference-frames` & `audit_video_frames_on_gemini`, upgrade `/health` (`image_driver`, `http_engine_status`, `gemini_quota`), serta endpoint baru `GET /gemini-quota` dan `POST /refresh-gemini-cookies`.
  - Menambahkan `refreshGeminiCookies()` & `fetchGeminiQuota()` di `bridge.js`, pil `HTTP Hybrid` / `Cookie Perlu Refresh` + progress bar **Kuota Gemini Harian** + tombol **Refresh Cookie** di kartu `:8766` `MonitorView.jsx`, serta pola proteksi cookie di `.gitignore`.

### 2026-12-27
- **Kontrol Anti-Macet Webapp & Perampingan Dokumentasi (`bridge.js`, `MessageBubble.jsx`, `ChatView.jsx`, `MonitorView.jsx`, `STATUS-PROJECT.md`, `CHANGELOG-ARCHIVE.md`):**
  - Menambahkan konektor `retryFlowStage()` & `selectProjectProductImage()`, komponen **Pemilih Foto Produk 1-Klik** (`ProductPhotoPicker` + Upload Foto Sendiri) pada kartu Enrichment & Approval 1 `affiliate`, tombol **Ulang Tahap Gagal** pada `FLOW_RENDER_INCOMPLETE`, bar **Partial Regenerate** (`Ulang Storyboard`, `Ulang First Frame`, `Ulang Video Flow (Edit Prompt)`) pada `FLOW_VISUAL_ASSETS_READY` & `PublishKitCard`, badge **Self-Heal DOM** di `MonitorView.jsx`, serta pengarsipan changelog lama ke `CHANGELOG-ARCHIVE.md`.
- **Hardening Gemini Web 2-Fase, Retry Stage & Filter Split/Wajah (`flow_studio_scrapling.py`, `shopee_scout_scrapling.py`):**
  - Pasang **Fail-Safe Hard-Stop** ketat pada `02_storyboard.png` & `03_first_frame.png` + cooldown `7-10` detik; polling 2-fase (`STUCK_SPINNER` 65d -> `NANO_BANANA_STALL` 160d/230d) + mouse park `(120, 120)` + toolbar `Aspect ratio: 9:16` + eskalasi `/u/0/app` & cadangan foto; `diagnostics` di `debug_ui_tree.json`, `self_heal_stats` di `/health`, serta endpoint `POST /retry-stage` & `POST /select-product-image`.
  - Upgrade `evaluate_product_image_bytes()` di `:8765` dengan deteksi `split_two_panel` (`-45`), wajah manusia/bayi Haar Cascade (`contains_human_face -35`, fallback aman), dan simpan foto cadangan bersih #2 ke `00_product_2_raw.jpg`.
- **Sistem Filter & Skoring Foto Produk Bersih 3 Lapis (`shopee_scout_scrapling.py`):**
  - Isolasi galeri utama PDP (`docY < 1050` di atas deskripsi), hard-reject `< 350px` & poster vertikal (`< 0.72` / `> 1.38`), skoring CV/PIL kolase/teks/promo, serta reorder `gallery_images` dan log `[ImageFilter]`.
- **Audit E2E & UI/UX + Stabilisasi Gelombang 1–3 (`P0`, `P1`, `P2`):**
  - **P0:** Cegah regresi `completed -> rendering`, soft-dedup 45d, alert & toast max 1, kunci Approval 1 vs 2, pasang `websockets` di `.venv`, sampling audit frame adaptif.
  - **P1:** Akurasi `rating`/variasi/stok Shopee, kategori `fashion`, fitur **Arsip Proyek**, target sentuh mobile `>= 36px`, sinkronisasi counter Home & pil health Monitor.
  - **P2:** Tombol 1-klik **Setuju & Render Sekarang**, **PublishKitCard** + toggle **Cek Safe-Zone** TikTok/Reels + `mark_published`, serta `React.lazy()` + `manualChunks` (chunk utama `731 kB -> 138 kB`).
- **Real-TikTok Adaptive Engine V2 & Fix Parser `BAGIAN 2A` (`flow_studio_scrapling.py`, `tiktok_scout_scrapling.py`, `bridge/index.ts`):**
  - Optik HP mentah 26mm deep focus (tanpa istilah AI/DSLR/bokeh), `FORMAT_AUDIO` + Hard Audio-Lock, `BAGIAN 2B` utuh, Lean Attachment V2, 4 Guard HTTP 400 di `bridge/index.ts` (deployed via `supabase v3.8.0`), dan fix regex `BAGIAN 2A — PROMPT STORYBOARD`.
