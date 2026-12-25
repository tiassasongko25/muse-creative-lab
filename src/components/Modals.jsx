import { memo, useEffect, useRef, useState } from "react";
import { FileText, X, ZoomIn, ZoomOut, Download } from "lucide-react";
import {
  OWNER_DISPLAY_NAME,
  PROJECT_FOLDERS,
  TARGET_COUNTRIES,
  generateTimestampProjectId,
  getProjectFolderMeta,
  isProjectTaskId,
} from "../lib/bridge";

function buildFolderTemplate(projectType, countryLabel) {
  if (projectType === "short") {
    return `Jalankan alur penuh 4 peran (RnD, Manager, Eksekusi, QA) untuk Video Short Drama Komedi Keluarga (Ayah, Ibu & Bayi lucu).
Premis / Kejadian Lucu: [ISI IDE CERITA KELUARGA / BAYI].
Endorse Organik (Opsional): [KOSONGKAN ATAU ISI PERLENGKAPAN BAYI/IBU].
Target Negara & Selera Netizen: ${countryLabel}.
Format output: Riset angle relatable keluarga + naskah dialog/VO 15-30 detik + karakter cast (Ayah/Ibu/Bayi) & set rumah + storyboard 9:16 & prompt video Flow (teks langsung di bridge, dilarang publish).`;
  }
  if (projectType === "animation") {
    return `Jalankan alur penuh 4 peran (RnD, Manager, Eksekusi, QA) untuk Video Animation 3D (monetisasi pure traffic views Shorts/FB Pro/Reels).
Konsep Cerita / Karakter 3D: [ISI KONSEP CERITA ANIMASI 3D].
Target Negara & Selera Netizen: ${countryLabel}.
Format output: Riset tren animasi viral + skrip visual ekspresif 15-30 detik + desain karakter 3D & dunia 3D + storyboard 9:16 & prompt animasi 3D Pixar-style untuk Google Flow (teks langsung di bridge, dilarang publish).`;
  }
  return `Jalankan alur penuh 4 peran (RnD, Manager, Eksekusi, QA) untuk Video Affiliate UGC (Shopee / Tokopedia / TikTok Shop).
Produk / Keyword Riset: [ISI NAMA PRODUK ATAU KEYWORD SHOPEE].
Target Negara & Selera Netizen: ${countryLabel}.
Format output: Riset produk laris + naskah UGC vertikal 15-30 detik + 2 caption + disclosure #affiliate + storyboard 9:16 & prompt visual Google Flow klip 5-8 detik (teks langsung di bridge, dilarang mengarang klaim/harga, dilarang publish).`;
}

export function SessionModal({ open, hasToken, onClose, onSaveToken, onClearToken }) {
  const [tokenInput, setTokenInput] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const prevOpenRef = useRef(false);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const wasOpen = prevOpenRef.current;
    prevOpenRef.current = open;
    if (!wasOpen && open) {
      setTokenInput("");
      setStatusMsg(
        hasToken
          ? `Token ${OWNER_DISPLAY_NAME} saat ini tersimpan di sesi browser tab ini.`
          : `Token ${OWNER_DISPLAY_NAME} belum tersimpan.`
      );
    }
  }, [open, hasToken]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === "Escape") onCloseRef.current?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (!open) return null;

  function handleSave(e) {
    e.preventDefault();
    const val = tokenInput.trim();
    if (!val) {
      setStatusMsg(`Tempel token ${OWNER_DISPLAY_NAME} dulu.`);
      return;
    }
    onSaveToken(val);
    onClose();
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#1A1917]/45 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="session-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <form
        onSubmit={handleSave}
        className="w-full max-w-md rounded-xl border border-[#E4E1DA] bg-white p-5 shadow-lg"
      >
        <h2 id="session-modal-title" className="text-base font-bold text-[#1A1917]">
          Sesi Token {OWNER_DISPLAY_NAME}
        </h2>
        <p className="mt-1 text-xs leading-relaxed text-[#5E5A53]">
          Token hanya disimpan di sesi browser tab ini (sessionStorage) dan terhapus saat tab ditutup. Jangan isi di komputer bersama.
        </p>

        <div className="mt-4">
          <label
            htmlFor="owner-token-field"
            className="mb-1.5 block text-xs font-semibold text-[#5E5A53]"
          >
            Token Mentah {OWNER_DISPLAY_NAME}
          </label>
          <input
            id="owner-token-field"
            type="password"
            autoComplete="off"
            autoFocus
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder="Tempel token mentah di sini..."
            className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm text-[#1A1917]"
          />
        </div>

        {statusMsg && <p className="mt-2 text-xs text-[#5E5A53]">{statusMsg}</p>}

        <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
          <button
            type="button"
            onClick={() => {
              onClearToken();
              setStatusMsg("Token sesi sudah dihapus.");
            }}
            className="min-h-9 rounded-md border border-[#FCA5A5] bg-white px-3 py-1.5 text-xs font-medium text-[#991B1B] hover:bg-[#FEE2E2]"
          >
            Hapus Token Sesi
          </button>
          <button
            type="button"
            onClick={onClose}
            className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
          >
            Tutup
          </button>
          <button
            type="submit"
            className="min-h-9 rounded-md bg-[#1E6B52] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F]"
          >
            Simpan di Sesi Ini
          </button>
        </div>
      </form>
    </div>
  );
}

export const NewProjectModal = memo(function NewProjectModal({
  open,
  suggestedId,
  initialBody,
  defaultProjectType = "affiliate",
  defaultCountry = "ID",
  onClose,
  onCreateProject,
}) {
  const [projId, setProjId] = useState("");
  const [recipient, setRecipient] = useState("Manager");
  const [projectType, setProjectType] = useState(defaultProjectType);
  const [countryId, setCountryId] = useState(defaultCountry);
  const [body, setBody] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const prevOpenRef = useRef(false);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const wasOpen = prevOpenRef.current;
    prevOpenRef.current = open;
    if (!wasOpen && open) {
      setProjId(suggestedId || generateTimestampProjectId());
      setRecipient("Manager");
      setProjectType(defaultProjectType || "affiliate");
      setCountryId(defaultCountry || "ID");
      setBody(initialBody || "");
      setStatusMsg("");
    }
  }, [open, suggestedId, initialBody, defaultProjectType, defaultCountry]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === "Escape") onCloseRef.current?.();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (!open) return null;

  const folderMeta = getProjectFolderMeta(projectType);

  async function handleSubmit(e) {
    e.preventDefault();
    const tid = projId.trim().replace(/\s+/g, "-");
    const txt = body.trim();
    if (!tid) {
      setStatusMsg("ID Project wajib diisi.");
      return;
    }
    if (!isProjectTaskId(tid)) {
      setStatusMsg("Kode project harus diawali huruf/angka (contoh: PROJECT-20261213-201000) dan bukan kata sistem.");
      return;
    }
    if (!txt) {
      setStatusMsg("Instruksi awal wajib diisi.");
      return;
    }
    setSubmitting(true);
    setStatusMsg("Mengirim brief ke ruang produksi...");
    const countryLabel = TARGET_COUNTRIES.find((c) => c.id === countryId)?.label || "Indonesia";
    const summaryOneLine = txt.split("\n")[0].slice(0, 160);
    const formatted = `[TUGAS: ${tid}] [DARI: Owner] [UNTUK: ${recipient}] [KATEGORI: ${projectType.toUpperCase()}] [TRACK: ${folderMeta.label}] [MONETISASI: ${folderMeta.defaultMonetization}] [NEGARA: ${countryLabel}] [RINGKASAN-KONTEKS: ${summaryOneLine}] ${txt}`;
    const res = await onCreateProject(tid, recipient, formatted, {
      projectType,
      monetizationModel: folderMeta.defaultMonetization,
      contextSummary: summaryOneLine,
    });
    setSubmitting(false);
    if (res.ok) {
      onClose();
    } else {
      setStatusMsg(res.error);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#1A1917]/45 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="new-proj-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-lg rounded-xl border border-[#E4E1DA] bg-white p-5 shadow-lg"
      >
        <div className="flex items-start justify-between gap-2">
          <div>
            <h2 id="new-proj-modal-title" className="text-base font-bold text-[#1A1917]">
              Racik Brief Project Baru
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-[#5E5A53]">
              Pilih folder produksi (Affiliate, Drama Short, atau Animasi 3D) dan kirim brief terkunci ke kru Muse.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              const cLabel = TARGET_COUNTRIES.find((c) => c.id === countryId)?.label || "Indonesia";
              setBody(buildFolderTemplate(projectType, cLabel));
            }}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-[#C3DFD2] bg-[#EDF5F1] px-2.5 py-1 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
          >
            <FileText className="h-3 w-3" />
            <span>Isi Template</span>
          </button>
        </div>

        <div className="mt-4 space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="new-proj-folder" className="mb-1 block text-xs font-semibold text-[#5E5A53]">
                Folder Proyek
              </label>
              <select
                id="new-proj-folder"
                value={projectType}
                onChange={(e) => setProjectType(e.target.value)}
                className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm font-medium"
              >
                {PROJECT_FOLDERS.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="new-proj-country" className="mb-1 block text-xs font-semibold text-[#5E5A53]">
                Negara / Selera Netizen
              </label>
              <select
                id="new-proj-country"
                value={countryId}
                onChange={(e) => setCountryId(e.target.value)}
                className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm"
              >
                {TARGET_COUNTRIES.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <p className="rounded-md bg-[#F7F6F2] px-2.5 py-1.5 text-[11px] text-[#5E5A53]">
            <strong>Target Monetisasi:</strong> {folderMeta.defaultMonetization}
          </p>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="new-proj-id" className="mb-1 block text-xs font-semibold text-[#5E5A53]">
                Kode Project (tanpa spasi)
              </label>
              <input
                id="new-proj-id"
                type="text"
                value={projId}
                onChange={(e) => setProjId(e.target.value)}
                placeholder="Contoh: PROJECT-20261213-201000"
                className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 font-mono text-sm"
              />
            </div>

            <div>
              <label
                htmlFor="new-proj-rec"
                className="mb-1 block text-xs font-semibold text-[#5E5A53]"
              >
                Koordinator Penerima
              </label>
              <select
                id="new-proj-rec"
                value={recipient}
                onChange={(e) => setRecipient(e.target.value)}
                className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm"
              >
                <option value="Manager">Manager (Disarankan)</option>
                <option value="RnD">RnD (Riset dulu)</option>
                <option value="Eksekusi">Eksekusi</option>
                <option value="QA">QA</option>
                <option value="semua">semua</option>
              </select>
            </div>
          </div>

          <div>
            <label
              htmlFor="new-proj-body"
              className="mb-1 block text-xs font-semibold text-[#5E5A53]"
            >
              Brief Produk / Cerita / Arahan Kreatif
            </label>
            <textarea
              id="new-proj-body"
              rows={5}
              autoFocus
              value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder="Sebutkan produk/premis cerita, karakter, target audiens, serta angle yang diinginkan..."
              className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm leading-relaxed"
            />
          </div>
        </div>

        {statusMsg && <p className="mt-2 text-xs text-[#5E5A53]">{statusMsg}</p>}

        <div className="mt-5 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={onClose}
            className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
          >
            Batal
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="min-h-9 rounded-md bg-[#1E6B52] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F] disabled:opacity-50"
          >
            Mulai Produksi
          </button>
        </div>
      </form>
    </div>
  );
});

export function ImageLightboxModal({ item, onClose }) {
  const [zoomed, setZoomed] = useState(false);
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    if (!item) return;
    setZoomed(false);
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [item, onClose]);

  if (!item) return null;

  async function handleDownload() {
    setDownloading(true);
    try {
      const res = await fetch(item.url);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = item.fname || "muse_asset.png";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 4000);
    } catch {
      window.open(item.url, "_blank", "noopener,noreferrer");
    } finally {
      setDownloading(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex flex-col bg-[#1A1917]/85 p-3 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label={`Pratinjau ${item.label || "Gambar"}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="mx-auto flex w-full max-w-5xl items-center justify-between gap-2 rounded-xl bg-white px-4 py-2.5 shadow-md">
        <div className="min-w-0">
          <p className="truncate text-sm font-bold text-[#1A1917]">{item.label || "Pratinjau Aset"}</p>
          {item.fname && <p className="truncate font-mono text-[11px] text-[#7A756C]">{item.fname}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={() => setZoomed((z) => !z)}
            className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[#CFCBC2] bg-[#F7F6F2] px-2.5 py-1 text-xs font-semibold text-[#1A1917] hover:bg-[#E4E1DA]"
          >
            {zoomed ? <ZoomOut className="h-3.5 w-3.5" /> : <ZoomIn className="h-3.5 w-3.5" />}
            <span>{zoomed ? "100%" : "Zoom"}</span>
          </button>
          <button
            type="button"
            disabled={downloading}
            onClick={handleDownload}
            className="inline-flex min-h-8 items-center gap-1 rounded-md bg-[#1E6B52] px-3 py-1 text-xs font-semibold text-white hover:bg-[#16533F] disabled:opacity-60"
          >
            <Download className="h-3.5 w-3.5" />
            <span>{downloading ? "Mengunduh..." : "Download"}</span>
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Tutup pratinjau"
            className="rounded-md p-1.5 text-[#5E5A53] hover:bg-[#F1EFE9]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      <div
        className="mt-3 flex flex-1 items-center justify-center overflow-auto rounded-xl"
        onClick={(e) => {
          if (e.target === e.currentTarget) onClose();
        }}
      >
        <img
          src={item.url}
          alt={item.label || "Pratinjau"}
          onClick={() => setZoomed((z) => !z)}
          className={`rounded-lg bg-white shadow-2xl transition-transform duration-200 ${
            zoomed ? "max-w-none scale-150 cursor-zoom-out" : "max-h-[80vh] max-w-full cursor-zoom-in object-contain"
          }`}
        />
      </div>
    </div>
  );
}
