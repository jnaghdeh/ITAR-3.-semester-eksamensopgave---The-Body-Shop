/**
 * Colour-coded & Danish-labelled shift card component (T044, FR-006, FR-009, CHK016).
 *
 * Non-colour-only accessibility: every shift type pairs its configured `color_hex`
 * with an icon and explicit Danish text label (*Åbnevagt*, *Mellemvagt*, *Lukkevagt*,
 * *Vareopfyldning*).
 */

import type { CSSProperties } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ClipboardCheck,
  Clock,
  Coffee,
  Hourglass,
  KeyRound,
  MessageSquare,
  Moon,
  Package,
  ShieldCheck,
  Sprout,
  Sun,
  Sunrise,
  UserX,
} from "lucide-react";
import type { Competency, ShiftRead } from "../api/types";

interface ShiftCardProps {
  shift: ShiftRead;
  compact?: boolean;
  onClick?: (shift: ShiftRead) => void;
  showChatLink?: boolean;
  onOpenChecklist?: (shift: ShiftRead) => void;
}

export function formatShiftTimeDa(iso: string): string {
  try {
    return new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    })
      .format(new Date(iso))
      .replace(".", ":");
  } catch {
    return "";
  }
}

function ShiftTypeIcon({ code }: { code: string }) {
  switch (code) {
    case "AABNEVAGT":
      return <Sunrise className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />;
    case "LUKKEVAGT":
      return <Moon className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />;
    case "VAREOPFYLDNING":
      return <Package className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />;
    case "MELLEMVAGT":
    default:
      return <Sun className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />;
  }
}

function competencyShortDa(comp: Competency): {
  label: string;
  Icon: typeof KeyRound;
} {
  switch (comp) {
    case "AABNE_LUKKEANSVARLIG":
      return { label: "Nøglebærer", Icon: KeyRound };
    case "ERFAREN":
      return { label: "Erfaren", Icon: ShieldCheck };
    case "NYANSAT":
      return { label: "Nyansat", Icon: Sprout };
  }
}

export function ShiftCard({
  shift,
  compact = false,
  onClick,
  showChatLink = false,
  onOpenChecklist,
}: ShiftCardProps) {
  const startHhmm = formatShiftTimeDa(shift.starts_at);
  const endHhmm = formatShiftTimeDa(shift.ends_at);

  const actionRowNode =
    showChatLink || onOpenChecklist ? (
      <div className={compact ? "mt-1.5 flex flex-col gap-1" : "mt-2.5 flex flex-wrap gap-2"}>
        {showChatLink && (
          <Link
            to={`/chat?shiftId=${shift.id}`}
            className={[
              "inline-flex items-center justify-center gap-1.5 rounded-lg border border-brand-200 bg-brand-50/70 font-semibold text-brand-900 transition hover:bg-brand-100",
              compact
                ? "min-h-[36px] w-full px-2 py-1 text-[11px]"
                : "min-h-[40px] px-3 py-1.5 text-xs",
            ].join(" ")}
          >
            <MessageSquare className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />
            Vagtchat
          </Link>
        )}
        {onOpenChecklist && (
          <button
            type="button"
            onClick={() => onOpenChecklist(shift)}
            className={[
              "inline-flex items-center justify-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50/70 font-semibold text-emerald-950 transition hover:bg-emerald-100",
              compact
                ? "min-h-[36px] w-full px-2 py-1 text-[11px]"
                : "min-h-[40px] px-3 py-1.5 text-xs",
            ].join(" ")}
          >
            <ClipboardCheck className="h-3.5 w-3.5 shrink-0" aria-hidden={true} />
            Tjekliste &amp; noter
          </button>
        )}
      </div>
    ) : null;

  const content = (
    <div
      style={{ borderLeftColor: shift.color_hex }}
      className={[
        "w-full rounded-xl border border-stone-200 border-l-4 bg-white text-left shadow-sm transition",
        onClick ? "cursor-pointer hover:border-brand-400 hover:shadow" : "",
        compact ? "p-2.5" : "p-3.5",
        shift.is_sick_reported ? "bg-purple-50/60" : "",
      ].join(" ")}
    >
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span
          style={
            {
              backgroundColor: `${shift.color_hex}1A`,
              color: shift.color_hex,
              "--shift-color": shift.color_hex,
            } as CSSProperties
          }
          className="shift-type-badge inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold"
        >
          <ShiftTypeIcon code={shift.shift_type_code} />
          {shift.shift_type_name_da}
        </span>

        <span className="inline-flex items-center gap-1 text-xs font-semibold tabular-nums text-stone-900">
          <Clock className="h-3 w-3 text-stone-500" aria-hidden={true} />
          {startHhmm}–{endHhmm}
        </span>
      </div>

      <div className="mt-2 flex flex-wrap items-center justify-between gap-1">
        {shift.employee ? (
          <p className="truncate text-sm font-semibold text-stone-900">
            {shift.employee.full_name}
          </p>
        ) : (
          <span className="inline-flex items-center gap-1 rounded-full border border-red-200 bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-800">
            <UserX className="h-3 w-3 shrink-0" aria-hidden={true} />
            Ikke tildelt
          </span>
        )}

        {shift.break_minutes > 0 && (
          <span className="inline-flex items-center gap-1 text-[11px] tabular-nums text-stone-600">
            <Coffee className="h-3 w-3 shrink-0" aria-hidden={true} />
            {shift.break_minutes} min.
          </span>
        )}
      </div>

      {!compact && shift.employee && shift.employee.competencies.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {shift.employee.competencies.map((comp) => {
            const { label, Icon } = competencyShortDa(comp);
            return (
              <span
                key={comp}
                className="inline-flex items-center gap-1 rounded-full bg-stone-100 px-2 py-0.5 text-[10px] font-medium text-stone-700"
              >
                <Icon className="h-2.5 w-2.5 shrink-0" aria-hidden={true} />
                {label}
              </span>
            );
          })}
        </div>
      )}

      {shift.open_status === "LEDIG_GRUNDET_SYGDOM" ? (
        <div className="mt-2 inline-flex items-center gap-1 rounded-full border border-red-300 bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-900">
          <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden={true} />
          Ledig grundet Sygdom
        </div>
      ) : shift.is_sick_reported ? (
        <div className="mt-2 inline-flex items-center gap-1 rounded-full border border-purple-300 bg-purple-100 px-2 py-0.5 text-[11px] font-semibold text-purple-900">
          <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden={true} />
          Sygemeldt – ikke dækket
        </div>
      ) : null}

      {shift.pending_confirmation_id && (
        <div
          title="Afventer medarbejderens accept"
          className="mt-2 inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-950"
        >
          <Hourglass className="h-3 w-3 shrink-0" aria-hidden={true} />
          {compact ? "Afventer accept" : "Afventer medarbejderens accept"}
        </div>
      )}

      {!compact && shift.notes && (
        <p className="mt-1.5 line-clamp-2 text-xs text-stone-600">
          {shift.notes}
        </p>
      )}

      {!onClick && actionRowNode}
    </div>
  );

  if (onClick) {
    return (
      <div className="w-full">
        <button
          type="button"
          onClick={() => onClick(shift)}
          className="btn-tactile block w-full min-h-[44px] rounded-xl text-left focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-700"
        >
          {content}
        </button>
        {actionRowNode}
      </div>
    );
  }

  return content;
}
