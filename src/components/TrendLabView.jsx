import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Flame,
  Zap,
  Star,
  Trash2,
  RefreshCw,
  ExternalLink,
  ChevronDown,
  ChevronRight,
  Monitor,
  EyeOff,
  AlertTriangle,
  Sparkles,
  Image as ImageIcon,
  Upload,
} from "lucide-react";
import {
  LOCAL_TIKTOK_URL,
  triggerTikTokScout,
  triggerTikTokBatchScout,
  fetchViralReferences,
  toggleGoldReference,
  deleteViralReference,
  controlWorkerBrowser,
  uploadLocalReferenceVideo,
} from "../lib/bridge";

const CATEGORIES = [
  { id: "all", label: "Semua Kategori" },
  { id: "fashion", label: "Fashion" },
  { id: "footwear", label: "Footwear" },
  { id: "skincare", label: "Skincare" },
  { id: "gadget", label: "Gadget" },
  { id: "home_living", label: "Home Living" },
  { id: "general", label: "General" },
];

const BATCH_5_PRESETS = [
  { keyword: "baju kasual pria wanita", product_category: "fashion", max_videos: 2 },
  { keyword: "sepatu kerja", product_category: "footwear", max_videos: 2 },
  { keyword: "skincare viral", product_category: "skincare", max_videos: 2 },
  { keyword: "aksesoris hp", product_category: "gadget", max_videos: 2 },
  { keyword: "perlengkapan rumah estetik", product_category: "home_living", max_videos: 2 },
];

export default function TrendLabView({
  workersHealth,
  onRefreshWorkersHealth,
  onPreviewImage,
  onReferencesCountChange,
  onNeedToken,
}) {
  const [keyword, setKeyword] = useState("");
  const [category, setCategory] = useState("fashion");
  const [maxVideos, setMaxVideos] = useState(2);
  const [showManualUrl, setShowManualUrl] = useState(false);
  const [manualUrlsText, setManualUrlsText] = useState("");
  const [showLocalUpload, setShowLocalUpload] = useState(false);
  const [localFile, setLocalFile] = useState(null);
  const [localKeyword, setLocalKeyword] = useState("");
  const [localCategory, setLocalCategory] = useState("fashion");
  const [localSourceUrl, setLocalSourceUrl] = useState("");
  const [localIsGold, setLocalIsGold] = useState(true);
  const [localBusy, setLocalBusy] = useState(false);
  const [scoutBusy, setScoutBusy] = useState(false);
  const [batchBusy, setBatchBusy] = useState(false);
  const [browserBusy, setBrowserBusy] = useState(false);
  const [feedback, setFeedback] = useState(null); // { ok, text }

  const [references, setReferences] = useState([]);
  const [loadingRefs, setLoadingRefs] = useState(true);
  const [filterCat, setFilterCat] = useState("all");
  const [goldOnly, setGoldOnly] = useState(false);
  const [expandedBp, setExpandedBp] = useState({});

  const tiktokHealth = workersHealth?.tiktok || { online: false, browser_state: "stopped", needs_manual_action: false };

  const loadRefs = useCallback(async () => {
    setLoadingRefs(true);
    const res = await fetchViralReferences({ limit: 60 });
    const list = Array.isArray(res.references) ? res.references : [];
    setReferences(list);
    if (onReferencesCountChange) onReferencesCountChange(list.length);
    setLoadingRefs(false);
  }, [onReferencesCountChange]);

  useEffect(() => {
    loadRefs();
  }, [loadRefs]);

  const filteredRefs = useMemo(() => {
    return references.filter((r) => {
      if (goldOnly && !r.is_gold) return false;
      if (filterCat !== "all" && String(r.product_category || "general").toLowerCase() !== filterCat) {
        return false;
      }
      return true;
    });
  }, [references, filterCat, goldOnly]);

  async function handleRunScout(e) {
    e.preventDefault();
    const urls = manualUrlsText
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter((s) => s.startsWith("http"));

    if (!keyword.trim() && urls.length === 0) {
      setFeedback({ ok: false, text: "Masukkan keyword produk atau tempel URL TikTok terlebih dahulu." });
      return;
    }

    setScoutBusy(true);
    setFeedback(null);
    try {
      const res = await triggerTikTokScout({
        keyword: keyword.trim(),
        productCategory: category,
        maxVideos,
        taskId: "general",
        videoUrls: urls,
      });
      if (res.needToken && onNeedToken) {
        onNeedToken();
        return;
      }
      if (res.ok) {
        setFeedback({
          ok: true,
          text:
            res.mode === "bridge_fallback"
              ? `Perintah [SCOUT-TIKTOK: ${keyword.trim()}] terkirim ke antrean Supabase untuk worker PC lokal.`
              : `TikTok Scout (:8768) mulai membedah ${maxVideos} video viral untuk "${keyword.trim() || urls[0]}". Cek progres di Monitor Progres.`,
        });
        setManualUrlsText("");
        if (onRefreshWorkersHealth) onRefreshWorkersHealth();
      } else {
        setFeedback({ ok: false, text: res.error || "Gagal memicu TikTok Scout." });
      }
    } finally {
      setScoutBusy(false);
    }
  }

  async function handleBatch5() {
    setBatchBusy(true);
    setFeedback(null);
    try {
      const res = await triggerTikTokBatchScout(BATCH_5_PRESETS, "general");
      if (res.ok) {
        setFeedback({
          ok: true,
          text: `Auto-Scout 5 Kategori Utama masuk antrean worker :8768 (${res.queued || 5} kategori).`,
        });
        if (onRefreshWorkersHealth) onRefreshWorkersHealth();
      } else {
        setFeedback({ ok: false, text: res.error || "Worker :8768 offline." });
      }
    } finally {
      setBatchBusy(false);
    }
  }

  async function handleLocalVideoUpload(e) {
    e.preventDefault();
    if (!localFile) {
      setFeedback({ ok: false, text: "Pilih file video .mp4 / .mov terlebih dahulu." });
      return;
    }
    setLocalBusy(true);
    setFeedback({ ok: true, text: `Mengunggah & membedah "${localFile.name}" via Vision Analyzer (:8766)... (30-60 detik)` });
    try {
      const res = await uploadLocalReferenceVideo({
        file: localFile,
        keyword: localKeyword.trim() || localFile.name.replace(/\.[^.]+$/, ""),
        productCategory: localCategory,
        sourceUrl: localSourceUrl.trim(),
        isGold: localIsGold,
      });
      if (res.ok) {
        setFeedback({
          ok: true,
          text: `Video lokal "${localFile.name}" berhasil dibedah & disimpan ke Bank Memori${localIsGold ? " sebagai ⭐ Gold Reference" : ""}!`,
        });
        setLocalFile(null);
        setLocalKeyword("");
        setLocalSourceUrl("");
        await loadRefs();
      } else {
        setFeedback({ ok: false, text: res.error || "Gagal membedah video lokal." });
      }
    } finally {
      setLocalBusy(false);
    }
  }

  async function handleBrowserToggle(action) {
    setBrowserBusy(true);
    try {
      await controlWorkerBrowser(LOCAL_TIKTOK_URL, action);
      if (onRefreshWorkersHealth) await onRefreshWorkersHealth();
    } finally {
      setBrowserBusy(false);
    }
  }

  async function handleToggleGold(refItem) {
    const nextVal = !refItem.is_gold;
    const res = await toggleGoldReference(refItem.id, nextVal);
    if (res.needToken && onNeedToken) {
      onNeedToken();
      return;
    }
    if (res.ok) {
      setReferences((prev) =>
        prev.map((item) => (item.id === refItem.id ? { ...item, is_gold: nextVal } : item))
      );
    } else {
      setFeedback({ ok: false, text: res.error || "Gagal mengubah status Gold Reference." });
    }
  }

  async function handleDeleteRef(refItem) {
    if (!window.confirm(`Hapus referensi "${refItem.keyword || refItem.video_id}" dari Bank Memori?`)) return;
    const res = await deleteViralReference(refItem.id);
    if (res.needToken && onNeedToken) {
      onNeedToken();
      return;
    }
    if (res.ok) {
      setReferences((prev) => {
        const next = prev.filter((item) => item.id !== refItem.id);
        if (onReferencesCountChange) onReferencesCountChange(next.length);
        return next;
      });
    } else {
      setFeedback({ ok: false, text: res.error || "Gagal menghapus referensi." });
    }
  }

  return (
    <div className="flex-1 overflow-y-auto bg-[#F7F6F2] p-4 sm:p-6">
      <div className="mx-auto max-w-6xl space-y-5">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-extrabold text-[#1A1917]">
              <Flame className="h-5 w-5 text-[#D97706]" />
              <span>Trend &amp; Prompt Lab</span>
            </h2>
            <p className="text-xs text-[#5E5A53]">
              Panen video review TikTok viral, bedah sinematografi anti-animasi (0 kredit Flow), dan suntik otomatis ke memori 4 agen Muse.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${
                tiktokHealth.online
                  ? "bg-[#EDF5F1] text-[#1E6B52]"
                  : "bg-[#F1EFE9] text-[#5E5A53]"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  tiktokHealth.online ? "bg-[#10B981]" : "bg-[#9CA3AF]"
                }`}
              />
              TikTok Scout (:8768) {tiktokHealth.online ? "ONLINE" : "OFFLINE"}
            </span>
            {tiktokHealth.online && (
              <button
                type="button"
                disabled={browserBusy}
                onClick={() =>
                  handleBrowserToggle(
                    tiktokHealth.browser_state === "visible_manual" ? "hide" : "show"
                  )
                }
                className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#E4E1DA] bg-white px-2.5 py-1 text-xs font-semibold text-[#1A1917] hover:bg-[#F7F6F2] disabled:opacity-50"
              >
                {tiktokHealth.browser_state === "visible_manual" ? (
                  <>
                    <EyeOff className="h-3.5 w-3.5" />
                    <span>Sembunyikan Chrome</span>
                  </>
                ) : (
                  <>
                    <Monitor className="h-3.5 w-3.5" />
                    <span>Buka Chrome TikTok</span>
                  </>
                )}
              </button>
            )}
          </div>
        </div>

        {/* CAPTCHA / Manual Action Warning Banner */}
        {tiktokHealth.online && tiktokHealth.needs_manual_action && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#F59E0B] bg-[#FEF3C7] px-4 py-3 text-xs text-[#78350F]">
            <div className="flex items-center gap-2 font-semibold">
              <AlertTriangle className="h-4 w-4 shrink-0 text-[#D97706]" />
              <span>{tiktokHealth.manual_reason || "TikTok meminta verifikasi CAPTCHA/Login di Chrome TikTokScout."}</span>
            </div>
            <button
              type="button"
              disabled={browserBusy}
              onClick={() => handleBrowserToggle("show")}
              className="min-h-8 rounded-md bg-[#D97706] px-3 py-1 text-xs font-bold text-white hover:bg-[#B45309]"
            >
              Buka Chrome TikTok Sebentar
            </button>
          </div>
        )}

        {/* Panel TikTok Scout 1-Klik */}
        <section className="rounded-xl border border-[#E4E1DA] bg-white p-4 shadow-2xs sm:p-5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-[#1A1917]">TikTok Scout 1-Klik</h3>
              <p className="text-xs text-[#5E5A53]">
                Cari video review terviral, ekstrak 9-frame contact sheet, dan bedah DNA visual otomatis.
              </p>
            </div>
            <button
              type="button"
              disabled={batchBusy}
              onClick={handleBatch5}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#D97706]/40 bg-[#FFFBEB] px-3 py-1.5 text-xs font-bold text-[#92400E] hover:bg-[#FEF3C7] disabled:opacity-50"
            >
              <Zap className="h-3.5 w-3.5 text-[#D97706]" />
              <span>{batchBusy ? "Mengantrekan..." : "Auto-Scout 5 Kategori Utama"}</span>
            </button>
          </div>

          <form onSubmit={handleRunScout} className="space-y-3">
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-12">
              <input
                type="text"
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                placeholder="Keyword produk, mis: sepatu loafers pria, tumbler stainless..."
                className="min-h-10 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 text-sm text-[#1A1917] placeholder:text-[#7A756C] focus:border-[#1E6B52] focus:bg-white focus:outline-none sm:col-span-5"
              />
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="min-h-10 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 text-sm text-[#1A1917] focus:border-[#1E6B52] focus:bg-white focus:outline-none sm:col-span-3"
              >
                {CATEGORIES.filter((c) => c.id !== "all").map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
              <select
                value={maxVideos}
                onChange={(e) => setMaxVideos(Number(e.target.value))}
                className="min-h-10 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 text-sm text-[#1A1917] focus:border-[#1E6B52] focus:bg-white focus:outline-none sm:col-span-1"
                title="Jumlah video teratas"
              >
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={n}>
                    {n}x
                  </option>
                ))}
              </select>
              <button
                type="submit"
                disabled={scoutBusy}
                className="inline-flex min-h-10 items-center justify-center gap-1.5 rounded-lg bg-[#1E6B52] px-4 text-xs font-bold text-white hover:bg-[#16533F] disabled:opacity-50 sm:col-span-3"
              >
                <Flame className="h-4 w-4" />
                <span>{scoutBusy ? "Memproses..." : "Scout TikTok Otomatis"}</span>
              </button>
            </div>

            {/* Lipatan opsional tempel URL TikTok manual */}
            <div className="flex flex-wrap items-center gap-4">
              <button
                type="button"
                onClick={() => setShowManualUrl((v) => !v)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#5E5A53] hover:text-[#1A1917]"
              >
                {showManualUrl ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                <span>Atau tempel URL TikTok manual (jika ada)</span>
              </button>
              <button
                type="button"
                onClick={() => setShowLocalUpload((v) => !v)}
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#1E6B52] hover:underline"
              >
                <Upload className="h-3.5 w-3.5" />
                <span>Upload Video MP4 Lokal (TikTok Shop / Reels / Shopee Video)</span>
              </button>
            </div>
            {showManualUrl && (
              <textarea
                rows={2}
                value={manualUrlsText}
                onChange={(e) => setManualUrlsText(e.target.value)}
                placeholder="https://www.tiktok.com/@creator/video/7400000000000000000 (1 URL per baris)"
                className="mt-2 w-full rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] p-2.5 text-xs text-[#1A1917] placeholder:text-[#7A756C] focus:border-[#1E6B52] focus:bg-white focus:outline-none"
              />
            )}
          </form>

          {showLocalUpload && (
            <form
              onSubmit={handleLocalVideoUpload}
              className="mt-3 space-y-2.5 rounded-lg border border-[#C3DFD2] bg-[#F4FAF7] p-3.5"
            >
              <div className="text-xs font-bold text-[#16533F]">
                Upload Video MP4 Lokal (TikTok Shop / Reels / Shopee Video)
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-12">
                <input
                  type="file"
                  accept=".mp4,.mov,video/mp4,video/quicktime"
                  onChange={(e) => setLocalFile(e.target.files?.[0] || null)}
                  className="min-h-9 rounded-lg border border-[#C3DFD2] bg-white px-2.5 py-1.5 text-xs text-[#1A1917] sm:col-span-4"
                />
                <input
                  type="text"
                  value={localKeyword}
                  onChange={(e) => setLocalKeyword(e.target.value)}
                  placeholder="Keyword / catatan produk (mis: tas selempang pria)"
                  className="min-h-9 rounded-lg border border-[#C3DFD2] bg-white px-3 text-xs text-[#1A1917] focus:border-[#1E6B52] focus:outline-none sm:col-span-4"
                />
                <select
                  value={localCategory}
                  onChange={(e) => setLocalCategory(e.target.value)}
                  className="min-h-9 rounded-lg border border-[#C3DFD2] bg-white px-2.5 text-xs text-[#1A1917] sm:col-span-2"
                >
                  {CATEGORIES.filter((c) => c.id !== "all").map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.label}
                    </option>
                  ))}
                </select>
                <button
                  type="submit"
                  disabled={localBusy || !localFile}
                  className="inline-flex min-h-9 items-center justify-center gap-1 rounded-lg bg-[#1E6B52] px-3 text-xs font-bold text-white hover:bg-[#16533F] disabled:opacity-50 sm:col-span-2"
                >
                  <Upload className="h-3.5 w-3.5" />
                  <span>{localBusy ? "Membedah..." : "Bedah Video Lokal"}</span>
                </button>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <input
                  type="url"
                  value={localSourceUrl}
                  onChange={(e) => setLocalSourceUrl(e.target.value)}
                  placeholder="Link sumber opsional (TikTok Shop / Reels / Shopee)"
                  className="min-h-8 flex-1 rounded-md border border-[#C3DFD2] bg-white px-2.5 text-xs text-[#1A1917] focus:border-[#1E6B52] focus:outline-none"
                />
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-[#78350F]">
                  <input
                    type="checkbox"
                    checked={localIsGold}
                    onChange={(e) => setLocalIsGold(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-[#D97706] accent-[#D97706]"
                  />
                  <span>Langsung jadikan ⭐ Gold Reference</span>
                </label>
              </div>
            </form>
          )}

          {feedback && (
            <div
              className={`mt-3 rounded-lg border px-3 py-2 text-xs font-medium ${
                feedback.ok
                  ? "border-[#A7F3D0] bg-[#ECFDF5] text-[#065F46]"
                  : "border-[#FECACA] bg-[#FEF2F2] text-[#991B1B]"
              }`}
            >
              {feedback.text}
            </div>
          )}
        </section>

        {/* Bank Memori Visual Adaptif */}
        <section className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {CATEGORIES.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setFilterCat(c.id)}
                  className={`rounded-full px-3 py-1 text-xs font-semibold transition-colors ${
                    filterCat === c.id
                      ? "bg-[#1A1917] text-white"
                      : "border border-[#E4E1DA] bg-white text-[#5E5A53] hover:bg-[#F1EFE9]"
                  }`}
                >
                  {c.label}
                </button>
              ))}
              <button
                type="button"
                onClick={() => setGoldOnly((v) => !v)}
                className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold transition-colors ${
                  goldOnly
                    ? "bg-[#FEF3C7] text-[#92400E] ring-1 ring-[#F59E0B]"
                    : "border border-[#E4E1DA] bg-white text-[#5E5A53] hover:bg-[#FFFBEB]"
                }`}
              >
                <Star className="h-3.5 w-3.5 fill-current" />
                <span>Gold Only</span>
              </button>
            </div>
            <button
              type="button"
              onClick={loadRefs}
              className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[#E4E1DA] bg-white px-2.5 py-1 text-xs font-semibold text-[#5E5A53] hover:bg-[#F1EFE9]"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loadingRefs ? "animate-spin" : ""}`} />
              <span>Muat Ulang ({filteredRefs.length})</span>
            </button>
          </div>

          {loadingRefs ? (
            <div className="rounded-xl border border-[#E4E1DA] bg-white p-8 text-center text-xs text-[#7A756C]">
              Memuat Bank Memori Visual Adaptif...
            </div>
          ) : filteredRefs.length === 0 ? (
            <div className="rounded-xl border border-dashed border-[#D6D3CB] bg-white p-8 text-center">
              <Sparkles className="mx-auto mb-2 h-6 w-6 text-[#D97706]" />
              <p className="text-sm font-bold text-[#1A1917]">Belum ada referensi visual di filter ini</p>
              <p className="mt-1 text-xs text-[#5E5A53]">
                Klik &quot;Scout TikTok Otomatis&quot; atau &quot;Auto-Scout 5 Kategori Utama&quot; di atas untuk mengisi memori 4 agen Muse.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {filteredRefs.map((ref) => {
                const dna = ref.visual_dna && typeof ref.visual_dna === "object" ? ref.visual_dna : {};
                const bp = ref.prompt_blueprint && typeof ref.prompt_blueprint === "object" ? ref.prompt_blueprint : {};
                const cues = Array.isArray(ref.anti_animation_cues) ? ref.anti_animation_cues : [];
                const isOpen = Boolean(expandedBp[ref.id]);

                return (
                  <article
                    key={ref.id}
                    className={`flex flex-col rounded-xl border bg-white p-4 shadow-2xs ${
                      ref.is_gold ? "border-[#F59E0B] ring-1 ring-[#F59E0B]/30" : "border-[#E4E1DA]"
                    }`}
                  >
                    <div className="flex gap-3">
                      {/* Thumbnail / Contact Sheet trigger */}
                      <button
                        type="button"
                        onClick={() =>
                          onPreviewImage &&
                          (ref.contact_sheet_url || ref.thumb_url) &&
                          onPreviewImage({
                            url: ref.contact_sheet_url || ref.thumb_url,
                            title: `Contact Sheet 3x3 — ${ref.keyword || ref.video_id}`,
                          })
                        }
                        className="group relative h-28 w-20 shrink-0 overflow-hidden rounded-lg border border-[#E4E1DA] bg-[#1A1917]"
                        title="Klik untuk buka Contact Sheet 3x3 (Lightbox)"
                      >
                        {ref.thumb_url || ref.contact_sheet_url ? (
                          <img
                            src={ref.thumb_url || ref.contact_sheet_url}
                            alt={ref.keyword || "TikTok Ref"}
                            className="h-full w-full object-cover transition-transform group-hover:scale-105"
                          />
                        ) : (
                          <div className="flex h-full w-full items-center justify-center text-[#9CA3AF]">
                            <ImageIcon className="h-5 w-5" />
                          </div>
                        )}
                        <span className="absolute inset-x-0 bottom-0 bg-black/70 py-0.5 text-center text-[10px] font-semibold text-white">
                          3x3 Grid
                        </span>
                      </button>

                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="rounded bg-[#FEF3C7] px-2 py-0.5 text-[11px] font-bold text-[#92400E]">
                            {ref.views_text || `${ref.views_count || 0} views`}
                          </span>
                          <span className="rounded bg-[#F1EFE9] px-2 py-0.5 text-[11px] font-semibold uppercase text-[#5E5A53]">
                            {ref.product_category || "general"}
                          </span>
                          {ref.creator_handle && (
                            <span className="truncate text-[11px] font-medium text-[#5E5A53]">
                              @{ref.creator_handle.replace(/^@/, "")}
                            </span>
                          )}
                        </div>
                        <h4 className="mt-1 truncate text-sm font-bold text-[#1A1917]">
                          {ref.keyword || ref.video_id}
                        </h4>
                        <div className="mt-1.5 space-y-1 text-xs text-[#4A4741]">
                          {dna.camera_lens_feel && (
                            <p className="line-clamp-1">
                              <strong className="text-[#1A1917]">Lensa:</strong> {dna.camera_lens_feel}
                            </p>
                          )}
                          {dna.lighting_direction_and_quality && (
                            <p className="line-clamp-1">
                              <strong className="text-[#1A1917]">Lighting:</strong> {dna.lighting_direction_and_quality}
                            </p>
                          )}
                          {dna.skin_and_fabric_realism && (
                            <p className="line-clamp-1">
                              <strong className="text-[#1A1917]">Tekstur:</strong> {dna.skin_and_fabric_realism}
                            </p>
                          )}
                          {dna.viral_hook_0_3s && (
                            <p className="line-clamp-2">
                              <strong className="text-[#1A1917]">Hook 0-3s:</strong> {dna.viral_hook_0_3s}
                            </p>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Lipatan Blueprint Prompt Anti-Animasi */}
                    <div className="mt-3 border-t border-[#ECEAE4] pt-2.5">
                      <button
                        type="button"
                        onClick={() => setExpandedBp((p) => ({ ...p, [ref.id]: !p[ref.id] }))}
                        className="inline-flex items-center gap-1 text-xs font-semibold text-[#1E6B52] hover:underline"
                      >
                        {isOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                        <span>Lihat Blueprint Prompt Anti-Animasi</span>
                      </button>

                      {isOpen && (
                        <div className="mt-2 space-y-2 rounded-lg bg-[#F7F6F2] p-3 text-xs text-[#2E2C28]">
                          {bp.first_frame_formula && (
                            <div>
                              <span className="font-bold text-[#1A1917]">First Frame Formula: </span>
                              <span>{bp.first_frame_formula}</span>
                            </div>
                          )}
                          {bp.flow_video_motion_formula && (
                            <div>
                              <span className="font-bold text-[#1A1917]">Flow Motion Formula: </span>
                              <span>{bp.flow_video_motion_formula}</span>
                            </div>
                          )}
                          {bp.character_realism_rules && (
                            <div>
                              <span className="font-bold text-[#1A1917]">Character Realism: </span>
                              <span>{bp.character_realism_rules}</span>
                            </div>
                          )}
                          {cues.length > 0 && (
                            <div>
                              <span className="font-bold text-[#1A1917]">Anti-Animation Cues:</span>
                              <ul className="mt-1 list-disc pl-4">
                                {cues.map((c, i) => (
                                  <li key={i}>{c}</li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      )}
                    </div>

                    {/* Card Footer Actions */}
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => handleToggleGold(ref)}
                        className={`inline-flex min-h-8 items-center gap-1 rounded-md px-2.5 py-1 text-xs font-semibold ${
                          ref.is_gold
                            ? "bg-[#FEF3C7] text-[#92400E]"
                            : "border border-[#E4E1DA] bg-white text-[#5E5A53] hover:bg-[#FFFBEB]"
                        }`}
                      >
                        <Star className={`h-3.5 w-3.5 ${ref.is_gold ? "fill-[#D97706] text-[#D97706]" : ""}`} />
                        <span>{ref.is_gold ? "Gold Reference" : "Jadikan Gold"}</span>
                      </button>

                      <div className="flex items-center gap-1.5">
                        {ref.video_url && (
                          <a
                            href={ref.video_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[#E4E1DA] px-2.5 py-1 text-xs font-semibold text-[#5E5A53] hover:bg-[#F7F6F2]"
                          >
                            <ExternalLink className="h-3.5 w-3.5" />
                            <span>TikTok</span>
                          </a>
                        )}
                        <button
                          type="button"
                          onClick={() => handleDeleteRef(ref)}
                          aria-label="Hapus referensi"
                          className="inline-flex min-h-8 items-center rounded-md border border-[#FECACA] bg-white px-2 py-1 text-xs text-[#B91C1C] hover:bg-[#FEF2F2]"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
