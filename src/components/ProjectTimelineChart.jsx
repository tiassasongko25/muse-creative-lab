import { Clock } from "lucide-react";

// Smooth cubic bezier path builder across points
function buildSmoothPath(points) {
  if (points.length === 0) return "";
  if (points.length === 1) return `M ${points[0].x} ${points[0].y}`;
  let d = `M ${points[0].x} ${points[0].y}`;
  for (let i = 0; i < points.length - 1; i += 1) {
    const p0 = points[i];
    const p1 = points[i + 1];
    const cx = (p0.x + p1.x) / 2;
    d += ` C ${cx} ${p0.y}, ${cx} ${p1.y}, ${p1.x} ${p1.y}`;
  }
  return d;
}

export default function ProjectTimelineChart({ stepTimings, totalDurationLabel, isDone }) {
  const width = 360;
  const height = 74;
  const padX = 32;
  const topY = 16;
  const bottomY = 58;

  const doneDurations = stepTimings
    .filter((s) => s.done && s.durationMs !== null)
    .map((s) => s.durationMs);
  const maxMs = doneDurations.length > 0 ? Math.max(...doneDurations, 60000) : 60000;

  const coords = stepTimings.map((step, idx) => {
    const x = padX + (idx * (width - padX * 2)) / 3;
    let y = bottomY - 6;
    if (step.done && step.durationMs !== null) {
      // Higher curve = more work/time invested in that step, bounded neatly
      const ratio = Math.min(1, Math.max(0.18, step.durationMs / maxMs));
      y = bottomY - ratio * (bottomY - topY);
    }
    return { ...step, x, y };
  });

  const activeCoords = coords.filter((c) => c.done);
  const fullLinePath = buildSmoothPath(coords);
  const activeLinePath = activeCoords.length >= 2 ? buildSmoothPath(activeCoords) : "";
  const areaPath =
    activeCoords.length >= 2
      ? `${activeLinePath} L ${activeCoords[activeCoords.length - 1].x} ${height} L ${activeCoords[0].x} ${height} Z`
      : "";

  return (
    <div className="mb-3.5 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2]/80 px-3 py-2.5">
      <div className="mb-1.5 flex items-center justify-between text-[11px] text-[#5E5A53]">
        <span className="inline-flex items-center gap-1 font-semibold text-[#1A1917]">
          <Clock className="h-3 w-3 text-[#1E6B52]" />
          Kurva Waktu Tahap Produksi
        </span>
        <span className="font-mono font-semibold text-[#1E6B52]">
          {isDone ? `Total selesai: ${totalDurationLabel}` : `Durasi berjalan: ${totalDurationLabel}`}
        </span>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-16 w-full overflow-visible"
        role="img"
        aria-label="Grafik kurva waktu penyelesaian tiap tahap agen"
      >
        {/* Subtle horizontal baseline */}
        <line
          x1={padX}
          y1={bottomY}
          x2={width - padX}
          y2={bottomY}
          stroke="#E4E1DA"
          strokeDasharray="3 3"
          strokeWidth="1"
        />

        {/* Pending dashed curve */}
        <path
          d={fullLinePath}
          fill="none"
          stroke="#D6D2C8"
          strokeWidth="2"
          strokeDasharray="4 4"
        />

        {/* Soft tinted area under completed steps */}
        {areaPath && <path d={areaPath} fill="#1E6B52" fillOpacity="0.09" />}

        {/* Active smooth curve */}
        {activeLinePath && (
          <path
            d={activeLinePath}
            fill="none"
            stroke="#1E6B52"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
        )}

        {/* Step nodes and duration labels */}
        {coords.map((pt) => (
          <g key={pt.role}>
            <circle
              cx={pt.x}
              cy={pt.y}
              r={pt.done ? 4.5 : 3.5}
              fill={pt.done ? "#1E6B52" : "#FFFFFF"}
              stroke={pt.done ? "#FFFFFF" : "#A8A298"}
              strokeWidth="1.8"
            />
            {pt.done && (
              <text
                x={pt.x}
                y={Math.max(11, pt.y - 8)}
                textAnchor="middle"
                className="fill-[#1E6B52] font-mono text-[9.5px] font-semibold"
              >
                {pt.durationLabel}
              </text>
            )}
          </g>
        ))}
      </svg>

      <div className="mt-1 grid grid-cols-4 gap-1 border-t border-[#E4E1DA] pt-2 text-center">
        {coords.map((pt) => (
          <div key={pt.role} className="min-w-0">
            <span
              className={`block truncate text-[11px] font-semibold ${
                pt.done ? "text-[#1E6B52]" : "text-[#7A756C]"
              }`}
            >
              {pt.role}
            </span>
            <span className="block truncate font-mono text-[10px] text-[#5E5A53]">
              {pt.done ? pt.timeLabel : "Menunggu"}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
