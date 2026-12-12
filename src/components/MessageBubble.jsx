import { useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  Copy,
  Film,
  SmilePlus,
  FileText,
  Paperclip,
  Lightbulb,
  Clapperboard,
} from "lucide-react";
import {
  OWNER_DISPLAY_NAME,
  REACTION_EMOJIS,
  formatDisplayName,
  formatDateTimeWIB,
  isApprovalMessage,
  isDoneMessage,
  isUgcDraftMessage,
  isProposalMessage,
  isOwnerApprovalRequest,
  cleanBody,
  findDecision,
  decisionLabel,
  triggerFlowStudioPipeline,
  resolveTaskIdFromMessage,
} from "../lib/bridge";
import { parseAttachments } from "../lib/attachments";
import { ROLE_AVATARS } from "../lib/avatars";

const LONG_MSG_LIMIT = 460;

function ReactionRow({ reactions, onPick, side }) {
  const [open, setOpen] = useState(false);
  const canReact = typeof onPick === "function";

  return (
    <div
      className={`mt-2 flex flex-wrap items-center gap-1.5 ${side === "right" ? "justify-end" : ""}`}
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(false);
      }}
    >
      {reactions.map((r) => {
        const mine = r.senders.includes("Owner");
        const names = r.senders.map(formatDisplayName).join(", ");
        const chipClass = `inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs ${
          mine ? "border-[#1E6B52] bg-[#EDF5F1]" : "border-[#E4E1DA] bg-[#F7F6F2]"
        }`;
        return canReact ? (
          <button
            key={r.emoji}
            type="button"
            title={names}
            aria-label={`Reaksi ${r.emoji} dari ${names}`}
            onClick={() => onPick(r.emoji, mine)}
            className={chipClass}
          >
            <span>{r.emoji}</span>
            <span className="font-mono text-[11px] text-[#5E5A53]">{r.senders.length}</span>
          </button>
        ) : (
          <span key={r.emoji} title={names} className={chipClass}>
            <span>{r.emoji}</span>
            <span className="font-mono text-[11px] text-[#5E5A53]">{r.senders.length}</span>
          </span>
        );
      })}

      {canReact && (
        <div className="relative">
          <button
            type="button"
            aria-label="Beri reaksi"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
            className="inline-flex h-6 w-6 items-center justify-center rounded-full border border-[#E4E1DA] bg-white text-[#5E5A53] hover:border-[#1E6B52] hover:text-[#1E6B52]"
          >
            <SmilePlus className="h-3.5 w-3.5" />
          </button>
          {open && (
            <div
              role="menu"
              className={`absolute bottom-full z-20 mb-1.5 flex gap-1 rounded-full border border-[#CFCBC2] bg-white px-2 py-1 shadow-lg ${
                side === "right" ? "right-0" : "left-0"
              }`}
            >
              {REACTION_EMOJIS.map((emoji) => {
                const mine = reactions.find((r) => r.emoji === emoji)?.senders.includes("Owner");
                return (
                  <button
                    key={emoji}
                    type="button"
                    role="menuitem"
                    aria-label={`Reaksi ${emoji}`}
                    onClick={() => {
                      onPick(emoji, Boolean(mine));
                      setOpen(false);
                    }}
                    className="rounded-full px-1 text-base hover:bg-[#F1EFE9]"
                  >
                    {emoji}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function AttachmentList({ items }) {
  return (
    <div className="mt-2.5 space-y-2">
      {items.map((a, i) =>
        a.kind === "text" ? (
          <details key={`${a.name}-${i}`} className="rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 py-2">
            <summary className="flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-[#1A1917]">
              <FileText className="h-3.5 w-3.5 text-[#1E6B52]" />
              <span className="truncate">{a.name}</span>
              <span className="font-mono text-[10px] font-normal text-[#7A756C]">
                ({a.text.length} karakter)
              </span>
            </summary>
            <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-[#33312D]">
              {a.text}
            </pre>
          </details>
        ) : a.isImage ? (
          <a
            key={`${a.name}-${i}`}
            href={a.url}
            target="_blank"
            rel="noopener noreferrer"
            className="block w-fit overflow-hidden rounded-lg border border-[#E4E1DA] bg-white"
          >
            <img
              src={a.url}
              alt={`Lampiran ${a.name}`}
              width={260}
              height={170}
              loading="lazy"
              className="max-h-44 w-auto max-w-full object-contain"
            />
            <span className="block border-t border-[#E4E1DA] px-2.5 py-1 font-mono text-[10px] text-[#5E5A53]">
              {a.name}
            </span>
          </a>
        ) : (
          <a
            key={`${a.name}-${i}`}
            href={a.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 py-1.5 text-xs font-semibold text-[#1E6B52] hover:underline"
          >
            <Paperclip className="h-3.5 w-3.5" />
            <span className="truncate">{a.name}</span>
          </a>
        )
      )}
    </div>
  );
}

function ApprovalActions({ m, decision, onDecide }) {
  const [choice, setChoice] = useState(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  if (decision) {
    const noteMatch = (decision.body || "").match(/Catatan:\s*([\s\S]*)$/i);
    return (
      <div className="mt-3 rounded-lg border border-[#C3DFD2] bg-[#EDF5F1] px-3 py-2 text-xs text-[#16533F]">
        <p>
          Keputusan {OWNER_DISPLAY_NAME}: <strong>{decisionLabel(decision)}</strong>
        </p>
        {noteMatch && noteMatch[1].trim() && (
          <p className="mt-1 text-[#33312D]">Catatan: {noteMatch[1].trim()}</p>
        )}
      </div>
    );
  }

  const options = [
    { id: "SETUJU", label: "Setuju", active: "border-[#1E6B52] bg-[#1E6B52] text-white", idle: "border-[#1E6B52] text-[#1E6B52] hover:bg-[#EDF5F1]" },
    { id: "TIDAK SETUJU", label: "Tidak Setuju", active: "border-[#991B1B] bg-[#991B1B] text-white", idle: "border-[#991B1B] text-[#991B1B] hover:bg-[#FEE2E2]" },
    { id: "PERLU PENYESUAIAN", label: "Perlu Penyesuaian", active: "border-[#92400E] bg-[#92400E] text-white", idle: "border-[#92400E] text-[#92400E] hover:bg-[#FEF3C7]" },
  ];

  async function submit() {
    if (!choice) return;
    if (choice === "PERLU PENYESUAIAN" && !note.trim()) {
      setErr("Tulis catatan penyesuaian dulu.");
      return;
    }
    setBusy(true);
    setErr("");
    const res = await onDecide(m, choice, note.trim());
    setBusy(false);
    if (!res.ok) setErr(res.error);
  }

  return (
    <div className="mt-3 rounded-lg border border-[#D97706] bg-[#FFFBEB] p-3">
      <p className="mb-2 text-xs font-semibold text-[#78350F]">Keputusan {OWNER_DISPLAY_NAME}</p>
      <div className="flex flex-wrap gap-2">
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            aria-pressed={choice === o.id}
            onClick={() => {
              setChoice(o.id);
              setErr("");
            }}
            className={`min-h-9 rounded-md border px-3 py-1.5 text-xs font-semibold transition-colors ${
              choice === o.id ? o.active : `bg-white ${o.idle}`
            }`}
          >
            {o.label}
          </button>
        ))}
      </div>

      {choice && (
        <div className="mt-2.5">
          <label htmlFor={`note-${m.id}`} className="mb-1 block text-[11px] font-semibold text-[#5E5A53]">
            Catatan {choice === "PERLU PENYESUAIAN" ? "(wajib)" : "(opsional)"}
          </label>
          <textarea
            id={`note-${m.id}`}
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Contoh: ganti hook jadi versi ke-2, hapus klaim harga."
            className="w-full rounded-md border border-[#CFCBC2] bg-white px-2.5 py-2 text-xs"
          />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={submit}
              className="min-h-9 rounded-md bg-[#1A1917] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#33312D] disabled:opacity-50"
            >
              {busy ? "Mengirim..." : "Kirim Keputusan"}
            </button>
            {err && (
              <span role="alert" className="text-xs text-[#991B1B]">
                {err}
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function ProposalActions({ m, decision, onProposal }) {
  const [busy, setBusy] = useState(false);

  if (decision) {
    return (
      <div className="mt-3 rounded-lg border border-[#C3DFD2] bg-[#EDF5F1] px-3 py-2 text-xs text-[#16533F]">
        Keputusan {OWNER_DISPLAY_NAME}: <strong>{decisionLabel(decision)}</strong>
      </div>
    );
  }

  return (
    <div className="mt-3 rounded-lg border border-[#C3DFD2] bg-[#F4F9F6] p-3">
      <p className="mb-2 inline-flex items-center gap-1.5 text-xs font-semibold text-[#16533F]">
        <Lightbulb className="h-3.5 w-3.5" />
        <span>Usulan agen: jadikan project?</span>
      </p>
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => onProposal(m, "lanjut")}
          className="min-h-9 rounded-md bg-[#1E6B52] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F]"
        >
          Lanjut Jadikan Task
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            await onProposal(m, "tolak");
            setBusy(false);
          }}
          className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-semibold text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-50"
        >
          Cukup Obrolan
        </button>
      </div>
    </div>
  );
}

export default function MessageBubble({
  m,
  allMessages,
  reactions,
  expanded,
  onToggleExpand,
  copied,
  onCopy,
  onReact,
  onDecideApproval,
  onProposalDecision,
}) {
  const [flowState, setFlowState] = useState({ busy: false, note: "", err: "" });
  const isOwner = m.sender === "Owner";
  const isAlert = isApprovalMessage(m);
  const isDone = isDoneMessage(m);
  const isUgc = isUgcDraftMessage(m);
  const rawTrimmed = (m.body || "").trim();
  const isScoutResult = /^\[HASIL-(SHOPEE|URL)\b/i.test(rawTrimmed);
  const isCandidatesReady = /SHOPEE_CANDIDATES_READY/i.test(rawTrimmed);
  const isEnrichedReady = /SHOPEE_ENRICHED_FOR_EKSEKUSI/i.test(rawTrimmed);
  const isFlowRenderReady = /FLOW_RENDER_READY/i.test(rawTrimmed);
  const hasFlowPrompts = /PROMPT GEMINI|PROMPT GOOGLE FLOW|FLOW MODE:|BAGIAN\s*2|BAGIAN\s*3/i.test(rawTrimmed);
  const showUgcBar = isUgc || (m.sender === "Eksekusi" && hasFlowPrompts);
  const resolvedTaskId = resolveTaskIdFromMessage(m.task_id, m.body);
  const isScoutTrigger = /^\[(RUN_SHOPEE_SCOUT|QA_APPROVED_PRODUCTS)\]/i.test(rawTrimmed);

  async function handleSendToFlow() {
    setFlowState({ busy: true, note: "", err: "" });
    const res = await triggerFlowStudioPipeline({ taskId: resolvedTaskId, rawDraft: m.body });
    if (res.ok) {
      setFlowState({ busy: false, note: res.message, err: "" });
    } else {
      setFlowState({ busy: false, note: "", err: res.error || "Gagal memicu Flow Studio." });
    }
  }
  const parsed = parseAttachments(cleanBody(m.body));
  const isLong = parsed.text.length > LONG_MSG_LIMIT;
  const shownText = isLong && !expanded ? `${parsed.text.slice(0, LONG_MSG_LIMIT)}...` : parsed.text;
  const agentAvatar = ROLE_AVATARS[m.sender];
  const showApproval = isOwnerApprovalRequest(m);
  const showProposal = isProposalMessage(m);
  const decision = showApproval || showProposal ? findDecision(allMessages, m.id) : null;

  const pick = isOwner ? null : (emoji, mine) => onReact(m, emoji, mine);

  const body = (
    <>
      {shownText && (
        <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-[#1A1917]">{shownText}</p>
      )}
      {isLong && (
        <button
          type="button"
          onClick={() => onToggleExpand(m.id)}
          className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-[#1E6B52] hover:underline"
        >
          {expanded ? (
            <>
              <ChevronUp className="h-3.5 w-3.5" />
              <span>Ringkas pesan</span>
            </>
          ) : (
            <>
              <ChevronDown className="h-3.5 w-3.5" />
              <span>Baca selengkapnya ({parsed.text.length} karakter)</span>
            </>
          )}
        </button>
      )}
      {parsed.attachments.length > 0 && <AttachmentList items={parsed.attachments} />}
      {showApproval && <ApprovalActions m={m} decision={decision} onDecide={onDecideApproval} />}
      {showProposal && <ProposalActions m={m} decision={decision} onProposal={onProposalDecision} />}
      <ReactionRow reactions={reactions} onPick={pick} side={isOwner ? "left" : "right"} />
    </>
  );

  if (isOwner) {
    return (
      <div className="flex items-start justify-start gap-3">
        <div
          aria-hidden="true"
          className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#1E6B52] font-mono text-xs font-bold text-white"
        >
          BT
        </div>
        <article className="max-w-[85%] rounded-2xl rounded-tl-xs border border-[#B8D9C9] bg-[#EBF4EF] px-4 py-3 sm:max-w-[72%]">
          <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs">
            <span className="font-bold text-[#16533F]">{OWNER_DISPLAY_NAME}</span>
            <span className="text-[#5E5A53]">
              ke <strong className="font-semibold">{formatDisplayName(m.recipient)}</strong>
            </span>
            <span className="font-mono text-[11px] text-[#5E5A53]">
              {"\u2022"} #{m.id} {"\u2022"} {formatDateTimeWIB(m.created_at)}
            </span>
            {(isScoutResult || isScoutTrigger) && (
              <span className="rounded-full bg-[#1E6B52] px-2 py-0.5 text-[10px] font-semibold text-white">
                {isScoutTrigger ? "Trigger Scout" : "Hasil RnD Scout"}
              </span>
            )}
          </div>
          {body}
        </article>
      </div>
    );
  }

  return (
    <div className="flex items-start justify-end gap-3">
      <article
        className={`max-w-[85%] rounded-2xl rounded-tr-xs border px-4 py-3.5 sm:max-w-[74%] ${
          isAlert ? "border-[#D97706] bg-[#FFFDF7]" : "border-[#E4E1DA] bg-white"
        }`}
      >
        {showUgcBar && (
          <div className="mb-2.5 space-y-1.5 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 py-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-[#1E6B52]">
                <Film className="h-3.5 w-3.5" />
                <span>Draf Naskah &amp; Storyboard UGC</span>
              </span>
              <div className="flex flex-wrap items-center gap-1.5">
                {hasFlowPrompts && (
                  <button
                    type="button"
                    disabled={flowState.busy}
                    onClick={handleSendToFlow}
                    className="inline-flex items-center gap-1 rounded bg-[#1E6B52] px-2.5 py-0.5 text-[11px] font-semibold text-white hover:bg-[#16533F] disabled:opacity-60"
                  >
                    <Clapperboard className="h-3 w-3" />
                    <span>{flowState.busy ? "Mengirim..." : "Kirim ke Flow Studio"}</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onCopy(m.id, m.body)}
                  className="inline-flex items-center gap-1 rounded border border-[#CFCBC2] bg-white px-2 py-0.5 text-[11px] font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
                >
                  <Copy className="h-3 w-3" />
                  <span>{copied ? "Tersalin!" : "Salin Naskah"}</span>
                </button>
              </div>
            </div>
            {flowState.note && (
              <p className="text-[11px] font-medium text-[#16533F]">{flowState.note}</p>
            )}
            {flowState.err && (
              <p className="text-[11px] font-medium text-[#991B1B]">{flowState.err}</p>
            )}
          </div>
        )}

        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-[#F1EFE9] px-2 py-0.5 font-semibold text-[#1A1917]">
              {formatDisplayName(m.sender)}
            </span>
            <span className="text-[#5E5A53]">
              ke <strong className="font-semibold">{formatDisplayName(m.recipient)}</strong>
            </span>
            <span className="font-mono text-[11px] text-[#7A756C]">
              {"\u2022"} #{m.id} {"\u2022"} {formatDateTimeWIB(m.created_at)}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            {isCandidatesReady && (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                Kandidat Shopee Siap
              </span>
            )}
            {isEnrichedReady && (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                Detail Siap Eksekusi
              </span>
            )}
            {isFlowRenderReady && (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                Render Flow Selesai
              </span>
            )}
            {isDone && (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                QA Lolos
              </span>
            )}
            {isAlert && !decision && (
              <span className="rounded-full bg-[#FEF3C7] px-2.5 py-0.5 text-[11px] font-semibold text-[#78350F]">
                Perlu Approval
              </span>
            )}
          </div>
        </div>
        {body}
      </article>

      <div className="mt-0.5 h-10 w-10 shrink-0 overflow-hidden rounded-full border border-[#E4E1DA] bg-white">
        {agentAvatar ? (
          <img src={agentAvatar} alt={`Avatar ${m.sender}`} width={40} height={40} className="h-full w-full object-cover" />
        ) : (
          <div className="flex h-full w-full items-center justify-center bg-[#F1EFE9] font-mono text-xs font-bold text-[#1A1917]">
            {m.sender.slice(0, 2).toUpperCase()}
          </div>
        )}
      </div>
    </div>
  );
}
