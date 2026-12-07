import { useEffect, useState } from "react";
import { FileText } from "lucide-react";
import { OWNER_DISPLAY_NAME, isProjectTaskId } from "../lib/bridge";

const UGC_STARTER_TEMPLATE = `Jalankan alur penuh 4 peran (RnD, Manager, Eksekusi, QA) untuk produk: [ISI NAMA PRODUK].
Target audiens: [ISI TARGET AUDIENS].
Format output: Draf naskah UGC vertikal 15-30 detik + storyboard per adegan + log prompt visual (teks langsung di bridge, dilarang upload link file, dilarang mengarang klaim/harga yang belum ada, dan dilarang publish).`;

export function SessionModal({ open, hasToken, onClose, onSaveToken, onClearToken }) {
  const [tokenInput, setTokenInput] = useState("");
  const [statusMsg, setStatusMsg] = useState("");

  useEffect(() => {
    if (!open) return;
    setTokenInput("");
    setStatusMsg(
      hasToken
        ? `Token ${OWNER_DISPLAY_NAME} saat ini tersimpan di sesi browser tab ini.`
        : `Token ${OWNER_DISPLAY_NAME} belum tersimpan.`
    );
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, hasToken, onClose]);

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

export function NewProjectModal({ open, suggestedId, initialBody, onClose, onCreateProject }) {
  const [projId, setProjId] = useState("");
  const [recipient, setRecipient] = useState("Manager");
  const [body, setBody] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    setProjId(suggestedId);
    setRecipient("Manager");
    setBody(initialBody || "");
    setStatusMsg("");
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, suggestedId, initialBody, onClose]);

  if (!open) return null;

  async function handleSubmit(e) {
    e.preventDefault();
    const tid = projId.trim().replace(/\s+/g, "-");
    const txt = body.trim();
    if (!tid) {
      setStatusMsg("ID Project wajib diisi.");
      return;
    }
    if (!isProjectTaskId(tid)) {
      setStatusMsg("Kode project harus diawali huruf/angka (contoh: UGC-001) dan bukan kata sistem.");
      return;
    }
    if (!txt) {
      setStatusMsg("Instruksi awal wajib diisi.");
      return;
    }
    setSubmitting(true);
    setStatusMsg("Mengirim brief ke ruang produksi...");
    const formatted = `[TUGAS: ${tid}] [DARI: Owner] [UNTUK: ${recipient}] ${txt}`;
    const res = await onCreateProject(tid, recipient, formatted);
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
              Racik Brief Project UGC Baru
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-[#5E5A53]">
              Membuat ruang produksi #project baru di sidebar dan mengirim instruksi perdana ke kru Muse.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setBody(UGC_STARTER_TEMPLATE)}
            className="inline-flex shrink-0 items-center gap-1 rounded-md border border-[#C3DFD2] bg-[#EDF5F1] px-2.5 py-1 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
          >
            <FileText className="h-3 w-3" />
            <span>Isi Template UGC</span>
          </button>
        </div>

        <div className="mt-4 space-y-3">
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
                placeholder="Contoh: UGC-001"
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
              Brief Produk / Arahan Kreatif
            </label>
            <textarea
              id="new-proj-body"
              rows={5}
              autoFocus
              value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder="Sebutkan produk, target audiens, angle yang diinginkan, serta batas klaim..."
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
}
