/**
 * Staff administration page for Butikschef (`US-01`, T026).
 *
 * Implements FR-001, FR-003, FR-005, FR-006, and CHK016:
 * - 100 % Danish UI with non-colour-only badges (icon + Danish text).
 * - Full CRUD for staff profiles, contract norms, base hourly wage, and competencies
 *   (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*) without collecting private phone numbers.
 * - One-time temporary password banner on employee creation and password reset.
 * - Confirmable *Deaktivér profil* dialog with clear offboarding impact notice.
 * - Preserves unsaved form state on 503/network/409 errors.
 */

import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  AlertCircle,
  AlertTriangle,
  Ban,
  Check,
  CheckCircle2,
  Copy,
  KeyRound,
  Pencil,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sprout,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import {
  ApiError,
  createEmployee,
  deactivateEmployee,
  deleteOrArchiveEmployee,
  fetchEmployees,
  reactivateEmployee,
  resetEmployeePassword,
  updateEmployee,
} from "../api/client";
import type {
  Competency,
  EmployeeManagerDetail,
  Role,
} from "../api/types";

type StatusFilter = "ALL" | "ACTIVE" | "INACTIVE";

interface TemporaryPasswordBanner {
  employeeName: string;
  employeeEmail: string;
  temporaryPassword: string;
  contextLabel: string;
}

interface EmployeeFormState {
  full_name: string;
  email: string;
  role: Role;
  contract_weekly_hours: string;
  hourly_wage_dkk: string;
  competencies: Competency[];
}

const COMPETENCY_OPTIONS: {
  value: Competency;
  label: string;
  description: string;
}[] = [
  {
    value: "AABNE_LUKKEANSVARLIG",
    label: "Åbne-/lukkeansvarlig",
    description:
      "Må åbne og lukke butikken (første/sidste 30 min.) samt tage vareopfyldning.",
  },
  {
    value: "ERFAREN",
    label: "Erfaren",
    description:
      "Kan arbejde selvstændigt og fungere som makker for nyansatte på gulvet.",
  },
  {
    value: "NYANSAT",
    label: "Nyansat",
    description:
      "Må ikke planlægges alene uden en erfaren eller åbne-/lukkeansvarlig kollega.",
  },
];

const EMPTY_FORM: EmployeeFormState = {
  full_name: "",
  email: "",
  role: "BUTIKSMEDARBEJDER",
  contract_weekly_hours: "15",
  hourly_wage_dkk: "155",
  competencies: [],
};

function formatDanishNumber(value: number, fractionDigits: number): string {
  return new Intl.NumberFormat("da-DK", {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  }).format(value);
}

function formatDanishDate(iso: string | null): string {
  if (!iso) {
    return "";
  }
  try {
    return new Intl.DateTimeFormat("da-DK", {
      timeZone: "Europe/Copenhagen",
      day: "2-digit",
      month: "short",
      year: "numeric",
    }).format(new Date(iso));
  } catch {
    return "";
  }
}

function parseLocalizedNumber(raw: string): number {
  const normalized = raw.trim().replace(",", ".");
  return Number(normalized);
}

function roleLabelDa(role: Role): string {
  return role === "BUTIKSCHEF" ? "Butikschef" : "Butiksmedarbejder";
}

function CompetencyBadge({ competency }: { competency: Competency }) {
  switch (competency) {
    case "AABNE_LUKKEANSVARLIG":
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-900">
          <KeyRound className="h-3 w-3 shrink-0" aria-hidden={true} />
          Åbne-/lukkeansvarlig
        </span>
      );
    case "ERFAREN":
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-xs font-medium text-sky-900">
          <ShieldCheck className="h-3 w-3 shrink-0" aria-hidden={true} />
          Erfaren
        </span>
      );
    case "NYANSAT":
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-900">
          <Sprout className="h-3 w-3 shrink-0" aria-hidden={true} />
          Nyansat
        </span>
      );
  }
}

function StatusBadges({ employee }: { employee: EmployeeManagerDetail }) {
  if (!employee.is_active) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-stone-300 bg-stone-100 px-2.5 py-0.5 text-xs font-medium text-stone-700">
        <Ban className="h-3 w-3 shrink-0" aria-hidden={true} />
        Deaktiveret
        {employee.deactivated_at ? ` · ${formatDanishDate(employee.deactivated_at)}` : ""}
      </span>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-900">
        <CheckCircle2 className="h-3 w-3 shrink-0" aria-hidden={true} />
        Aktiv
      </span>
      {employee.must_change_password && (
        <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-900">
          <KeyRound className="h-3 w-3 shrink-0" aria-hidden={true} />
          Afventer kodeskift
        </span>
      )}
    </div>
  );
}

export function MedarbejderePage() {
  const [employees, setEmployees] = useState<EmployeeManagerDetail[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [statusFilter, setStatusFilter] = useState<StatusFilter>("ALL");
  const [searchQuery, setSearchQuery] = useState("");

  const [tempPasswordBanner, setTempPasswordBanner] =
    useState<TemporaryPasswordBanner | null>(null);
  const [copiedTempPassword, setCopiedTempPassword] = useState(false);

  // Create / Edit modal state
  const [formModalOpen, setFormModalOpen] = useState(false);
  const [editingEmployee, setEditingEmployee] =
    useState<EmployeeManagerDetail | null>(null);
  const [formState, setFormState] = useState<EmployeeFormState>(EMPTY_FORM);
  const [formError, setFormError] = useState<string | null>(null);
  const [formSubmitting, setFormSubmitting] = useState(false);

  // Confirmable reset-password & deactivate modals
  const [resetTarget, setResetTarget] = useState<EmployeeManagerDetail | null>(null);
  const [resetError, setResetError] = useState<string | null>(null);
  const [resetSubmitting, setResetSubmitting] = useState(false);

  const [deactivateTarget, setDeactivateTarget] =
    useState<EmployeeManagerDetail | null>(null);
  const [deactivateError, setDeactivateError] = useState<string | null>(null);
  const [deactivateSubmitting, setDeactivateSubmitting] = useState(false);

  const [deleteTarget, setDeleteTarget] =
    useState<EmployeeManagerDetail | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleteSubmitting, setDeleteSubmitting] = useState(false);

  const [reactivatingId, setReactivatingId] = useState<string | null>(null);
  const [actionBanner, setActionBanner] = useState<{
    kind: "success" | "error";
    message: string;
  } | null>(null);

  const loadStaff = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setLoadError(null);
    try {
      const data = await fetchEmployees(signal);
      setEmployees(data);
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      setLoadError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke indlæse medarbejderlisten. Prøv igen om et øjeblik."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void loadStaff(controller.signal);
    return () => controller.abort();
  }, [loadStaff]);

  // Close open modals on Escape (when not mid-submission)
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") {
        return;
      }
      if (deleteTarget && !deleteSubmitting) {
        setDeleteTarget(null);
        setDeleteError(null);
      } else if (deactivateTarget && !deactivateSubmitting) {
        setDeactivateTarget(null);
        setDeactivateError(null);
      } else if (resetTarget && !resetSubmitting) {
        setResetTarget(null);
        setResetError(null);
      } else if (formModalOpen && !formSubmitting) {
        setFormModalOpen(false);
        setFormError(null);
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [
    deactivateSubmitting,
    deactivateTarget,
    deleteSubmitting,
    deleteTarget,
    formModalOpen,
    formSubmitting,
    resetSubmitting,
    resetTarget,
  ]);

  const stats = useMemo(() => {
    const active = employees.filter((emp) => emp.is_active);
    const keyholders = active.filter((emp) =>
      emp.competencies.includes("AABNE_LUKKEANSVARLIG")
    );
    const inactive = employees.filter((emp) => !emp.is_active);
    return {
      activeCount: active.length,
      keyholderCount: keyholders.length,
      inactiveCount: inactive.length,
    };
  }, [employees]);

  const filteredEmployees = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return employees.filter((emp) => {
      if (statusFilter === "ACTIVE" && !emp.is_active) {
        return false;
      }
      if (statusFilter === "INACTIVE" && emp.is_active) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        emp.full_name.toLowerCase().includes(q) ||
        emp.email.toLowerCase().includes(q)
      );
    });
  }, [employees, searchQuery, statusFilter]);

  const openCreateModal = () => {
    setEditingEmployee(null);
    setFormState(EMPTY_FORM);
    setFormError(null);
    setFormModalOpen(true);
  };

  const openEditModal = (employee: EmployeeManagerDetail) => {
    setEditingEmployee(employee);
    setFormState({
      full_name: employee.full_name,
      email: employee.email,
      role: employee.role,
      contract_weekly_hours: String(employee.contract_weekly_hours),
      hourly_wage_dkk: String(employee.hourly_wage_dkk),
      competencies: [...employee.competencies],
    });
    setFormError(null);
    setFormModalOpen(true);
  };

  const toggleCompetency = (comp: Competency) => {
    setFormState((prev) => {
      const exists = prev.competencies.includes(comp);
      return {
        ...prev,
        competencies: exists
          ? prev.competencies.filter((item) => item !== comp)
          : [...prev.competencies, comp],
      };
    });
  };

  const handleCopyTempPassword = async () => {
    if (!tempPasswordBanner) {
      return;
    }
    try {
      await navigator.clipboard.writeText(tempPasswordBanner.temporaryPassword);
      setCopiedTempPassword(true);
      window.setTimeout(() => setCopiedTempPassword(false), 2500);
    } catch {
      setCopiedTempPassword(false);
    }
  };

  const handleFormSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setFormError(null);

    const cleanName = formState.full_name.trim();
    const cleanEmail = formState.email.trim().toLowerCase();
    const hours = parseLocalizedNumber(formState.contract_weekly_hours);
    const wage = parseLocalizedNumber(formState.hourly_wage_dkk);

    if (cleanName.length < 2) {
      setFormError("Fulde navn skal indeholde mindst 2 tegn.");
      return;
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)) {
      setFormError("Indtast venligst en gyldig arbejds-e-mailadresse.");
      return;
    }
    if (!Number.isFinite(hours) || hours <= 0 || hours > 48) {
      setFormError("Kontraktnorm skal være større end 0 og højst 48 timer/uge.");
      return;
    }
    if (!Number.isFinite(wage) || wage < 0) {
      setFormError("Grundtimeløn skal være 0 DKK eller højere.");
      return;
    }
    if (formState.competencies.length === 0) {
      setFormError("Vælg mindst én kompetence for medarbejderen.");
      return;
    }

    setFormSubmitting(true);
    try {
      if (editingEmployee) {
        const updated = await updateEmployee(editingEmployee.id, {
          full_name: cleanName,
          email: cleanEmail,
          role: formState.role,
          contract_weekly_hours: hours,
          hourly_wage_dkk: wage,
          competencies: formState.competencies,
        });
        setEmployees((prev) =>
          prev.map((item) => (item.id === updated.id ? updated : item))
        );
        setFormModalOpen(false);
        setEditingEmployee(null);
      } else {
        const created = await createEmployee({
          full_name: cleanName,
          email: cleanEmail,
          role: formState.role,
          contract_weekly_hours: hours,
          hourly_wage_dkk: wage,
          competencies: formState.competencies,
        });
        setEmployees((prev) => [created.employee, ...prev]);
        setTempPasswordBanner({
          employeeName: created.employee.full_name,
          employeeEmail: created.employee.email,
          temporaryPassword: created.temporary_password,
          contextLabel: "Ny medarbejderprofil oprettet",
        });
        setCopiedTempPassword(false);
        setFormModalOpen(false);
      }
    } catch (err) {
      setFormError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke gemme medarbejderprofilen. Prøv igen."
      );
    } finally {
      setFormSubmitting(false);
    }
  };

  const handleConfirmResetPassword = async () => {
    if (!resetTarget) {
      return;
    }
    setResetSubmitting(true);
    setResetError(null);
    try {
      const result = await resetEmployeePassword(resetTarget.id);
      setEmployees((prev) =>
        prev.map((emp) =>
          emp.id === resetTarget.id ? { ...emp, must_change_password: true } : emp
        )
      );
      setTempPasswordBanner({
        employeeName: resetTarget.full_name,
        employeeEmail: resetTarget.email,
        temporaryPassword: result.temporary_password,
        contextLabel: "Adgangskode nulstillet",
      });
      setCopiedTempPassword(false);
      setResetTarget(null);
    } catch (err) {
      setResetError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke nulstille adgangskoden. Prøv igen."
      );
    } finally {
      setResetSubmitting(false);
    }
  };

  const handleConfirmDeactivate = async () => {
    if (!deactivateTarget) {
      return;
    }
    setDeactivateSubmitting(true);
    setDeactivateError(null);
    try {
      const deactivated = await deactivateEmployee(deactivateTarget.id);
      setEmployees((prev) =>
        prev.map((emp) => (emp.id === deactivated.id ? deactivated : emp))
      );
      setDeactivateTarget(null);
    } catch (err) {
      setDeactivateError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke deaktivere medarbejderen. Prøv igen."
      );
    } finally {
      setDeactivateSubmitting(false);
    }
  };

  const handleReactivate = async (employee: EmployeeManagerDetail) => {
    setReactivatingId(employee.id);
    setActionBanner(null);
    try {
      const reactivated = await reactivateEmployee(employee.id);
      setEmployees((prev) =>
        prev.map((emp) => (emp.id === reactivated.id ? reactivated : emp))
      );
      setActionBanner({
        kind: "success",
        message: `${reactivated.full_name} er genaktiveret og kan nu logge ind og planlægges på vagter igen.`,
      });
    } catch (err) {
      setActionBanner({
        kind: "error",
        message:
          err instanceof ApiError
            ? err.detail
            : "Kunne ikke genaktivere medarbejderen. Prøv igen.",
      });
    } finally {
      setReactivatingId(null);
    }
  };

  const handleConfirmDeleteOrArchive = async () => {
    if (!deleteTarget) {
      return;
    }
    setDeleteSubmitting(true);
    setDeleteError(null);
    setActionBanner(null);
    try {
      const result = await deleteOrArchiveEmployee(deleteTarget.id);
      if (result.deleted_permanently) {
        setEmployees((prev) => prev.filter((emp) => emp.id !== deleteTarget.id));
      } else if (result.employee) {
        const archivedProfile = result.employee;
        setEmployees((prev) =>
          prev.map((emp) => (emp.id === archivedProfile.id ? archivedProfile : emp))
        );
      }
      setActionBanner({
        kind: "success",
        message: result.detail_da,
      });
      setDeleteTarget(null);
    } catch (err) {
      setDeleteError(
        err instanceof ApiError
          ? err.detail
          : "Kunne ikke slette eller frigive e-mailadressen. Prøv igen."
      );
    } finally {
      setDeleteSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-xl font-semibold text-stone-900">
            Medarbejdere og kompetencer
          </h2>
          <p className="mt-1 text-sm text-stone-600">
            Administrér teamets roller, kontraktnormer, timeløn og kompetencer.
            Private telefonnumre indsamles ikke (GDPR).
          </p>
        </div>

        <button
          type="button"
          onClick={openCreateModal}
          className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-xl bg-brand-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-brand-800 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-700"
        >
          <UserPlus className="h-4 w-4 shrink-0" aria-hidden={true} />
          Opret medarbejder
        </button>
      </div>

      {/* Action feedback banner (reactivate / delete / email release) */}
      {actionBanner && (
        <div
          role={actionBanner.kind === "error" ? "alert" : "status"}
          className={[
            "flex items-start justify-between gap-3 rounded-2xl border p-4 text-sm",
            actionBanner.kind === "success"
              ? "border-emerald-200 bg-emerald-50 text-emerald-900"
              : "border-red-200 bg-red-50 text-red-900",
          ].join(" ")}
        >
          <div className="flex items-start gap-2.5">
            {actionBanner.kind === "success" ? (
              <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-700" aria-hidden={true} />
            ) : (
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-700" aria-hidden={true} />
            )}
            <p>{actionBanner.message}</p>
          </div>
          <button
            type="button"
            onClick={() => setActionBanner(null)}
            aria-label="Luk besked"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg hover:bg-black/5"
          >
            <X className="h-4 w-4" aria-hidden={true} />
          </button>
        </div>
      )}

      {/* One-time temporary password banner (FR-001) */}
      {tempPasswordBanner && (
        <section
          role="status"
          aria-live="polite"
          className="rounded-2xl border-2 border-amber-300 bg-amber-50 p-4 shadow-sm sm:p-5"
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 items-start gap-3">
              <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-amber-200/80 text-amber-950">
                <KeyRound className="h-5 w-5" aria-hidden={true} />
              </div>
              <div className="min-w-0">
                <p className="text-xs font-semibold uppercase tracking-wide text-amber-900">
                  {tempPasswordBanner.contextLabel} · Vises kun én gang
                </p>
                <h3 className="mt-0.5 text-base font-semibold text-stone-900">
                  Midlertidig adgangskode til {tempPasswordBanner.employeeName}
                </h3>
                <p className="mt-1 text-sm text-stone-700">
                  Udlever adgangskoden sikkert til{" "}
                  <span className="font-medium">{tempPasswordBanner.employeeEmail}</span>.
                  Medarbejderen bliver bedt om at vælge en ny personlig adgangskode
                  ved første login.
                </p>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <code className="rounded-xl border border-amber-300 bg-white px-3.5 py-2 font-mono text-base font-semibold tracking-wider text-stone-900 select-all">
                    {tempPasswordBanner.temporaryPassword}
                  </code>
                  <button
                    type="button"
                    onClick={() => void handleCopyTempPassword()}
                    className="inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-amber-400 bg-white px-3.5 py-2 text-sm font-medium text-amber-950 transition hover:bg-amber-100"
                  >
                    {copiedTempPassword ? (
                      <>
                        <Check className="h-4 w-4 text-emerald-700" aria-hidden={true} />
                        Kopieret
                      </>
                    ) : (
                      <>
                        <Copy className="h-4 w-4" aria-hidden={true} />
                        Kopiér adgangskode
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={() => setTempPasswordBanner(null)}
              aria-label="Luk midlertidig adgangskode"
              className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-amber-900 transition hover:bg-amber-200/70"
            >
              <X className="h-5 w-5" aria-hidden={true} />
            </button>
          </div>
        </section>
      )}

      {/* Summary metrics */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-medium text-stone-500">
            <Users className="h-4 w-4 text-brand-700" aria-hidden={true} />
            Aktive medarbejdere
          </div>
          <p className="mt-1.5 text-2xl font-semibold text-stone-900">
            {stats.activeCount}
          </p>
        </div>
        <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-medium text-stone-500">
            <KeyRound className="h-4 w-4 text-emerald-700" aria-hidden={true} />
            Åbne-/lukkeansvarlige (aktive)
          </div>
          <p className="mt-1.5 text-2xl font-semibold text-stone-900">
            {stats.keyholderCount}
          </p>
        </div>
        <div className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm">
          <div className="flex items-center gap-2 text-xs font-medium text-stone-500">
            <Ban className="h-4 w-4 text-stone-500" aria-hidden={true} />
            Deaktiverede profiler
          </div>
          <p className="mt-1.5 text-2xl font-semibold text-stone-900">
            {stats.inactiveCount}
          </p>
        </div>
      </div>

      {/* Filters & search */}
      <div className="flex flex-col gap-3 rounded-2xl border border-stone-200 bg-white p-4 shadow-sm sm:flex-row sm:items-center sm:justify-between">
        <div
          role="tablist"
          aria-label="Filtrér medarbejderstatus"
          className="inline-flex rounded-xl bg-stone-100 p-1"
        >
          {(
            [
              { id: "ALL", label: `Alle (${employees.length})` },
              { id: "ACTIVE", label: `Aktive (${stats.activeCount})` },
              { id: "INACTIVE", label: `Deaktiverede (${stats.inactiveCount})` },
            ] as const
          ).map((tab) => {
            const selected = statusFilter === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={selected}
                onClick={() => setStatusFilter(tab.id)}
                className={[
                  "min-h-[40px] rounded-lg px-3 py-1.5 text-xs font-semibold transition sm:text-sm",
                  selected
                    ? "bg-white text-brand-900 shadow-sm"
                    : "text-stone-600 hover:text-stone-900",
                ].join(" ")}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <div className="relative w-full sm:max-w-xs">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-stone-400"
            aria-hidden={true}
          />
          <input
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Søg på navn eller e-mail…"
            aria-label="Søg medarbejdere på navn eller e-mail"
            className="min-h-[44px] w-full rounded-xl border border-stone-300 bg-white pl-9 pr-3 text-sm text-stone-900 placeholder:text-stone-400 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
          />
        </div>
      </div>

      {/* Staff list / loading / error */}
      {loading ? (
        <div className="rounded-2xl border border-stone-200 bg-white p-10 text-center shadow-sm">
          <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-brand-200 border-t-brand-800" />
          <p className="text-sm text-stone-600">Indlæser medarbejdere…</p>
        </div>
      ) : loadError ? (
        <div
          role="alert"
          className="rounded-2xl border border-red-200 bg-red-50 p-5 text-red-900"
        >
          <div className="flex items-start gap-3">
            <AlertCircle className="mt-0.5 h-5 w-5 shrink-0" aria-hidden={true} />
            <div className="flex-1">
              <p className="text-sm font-semibold">Kunne ikke hente medarbejdere</p>
              <p className="mt-1 text-sm">{loadError}</p>
              <button
                type="button"
                onClick={() => void loadStaff()}
                className="mt-3 inline-flex min-h-[44px] items-center gap-1.5 rounded-xl border border-red-300 bg-white px-3.5 py-2 text-sm font-medium text-red-900 hover:bg-red-100"
              >
                <RefreshCw className="h-4 w-4" aria-hidden={true} />
                Prøv igen
              </button>
            </div>
          </div>
        </div>
      ) : filteredEmployees.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-10 text-center">
          <Users className="mx-auto h-8 w-8 text-stone-400" aria-hidden={true} />
          <p className="mt-3 text-sm font-semibold text-stone-900">
            Ingen medarbejdere matcher din filtrering
          </p>
          <p className="mt-1 text-sm text-stone-600">
            Prøv at rydde søgefeltet, skift filter, eller opret en ny medarbejderprofil.
          </p>
        </div>
      ) : (
        <>
          {/* Mobile card list (< md) */}
          <div className="space-y-3 md:hidden">
            {filteredEmployees.map((emp) => (
              <article
                key={emp.id}
                className={[
                  "rounded-2xl border bg-white p-4 shadow-sm",
                  emp.is_active ? "border-stone-200" : "border-stone-200 bg-stone-50/70",
                ].join(" ")}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="truncate text-base font-semibold text-stone-900">
                      {emp.full_name}
                    </h3>
                    <p className="truncate text-xs text-stone-600">{emp.email}</p>
                  </div>
                  <span className="shrink-0 rounded-full bg-brand-50 px-2.5 py-0.5 text-xs font-medium text-brand-900">
                    {roleLabelDa(emp.role)}
                  </span>
                </div>

                <div className="mt-2.5">
                  <StatusBadges employee={emp} />
                </div>

                <dl className="mt-3 grid grid-cols-2 gap-2 rounded-xl bg-stone-50 p-3 text-xs">
                  <div>
                    <dt className="text-stone-500">Kontraktnorm</dt>
                    <dd className="mt-0.5 font-semibold text-stone-900">
                      {formatDanishNumber(emp.contract_weekly_hours, 1)} t/uge
                    </dd>
                  </div>
                  <div>
                    <dt className="text-stone-500">Grundtimeløn</dt>
                    <dd className="mt-0.5 font-semibold text-stone-900">
                      {formatDanishNumber(emp.hourly_wage_dkk, 2)} kr./t
                    </dd>
                  </div>
                </dl>

                <div className="mt-3 flex flex-wrap gap-1.5">
                  {emp.competencies.length > 0 ? (
                    emp.competencies.map((comp) => (
                      <CompetencyBadge key={comp} competency={comp} />
                    ))
                  ) : (
                    <span className="text-xs text-stone-500">
                      Ingen kompetencemærkater
                    </span>
                  )}
                </div>

                <div className="mt-4 flex flex-wrap gap-2 border-t border-stone-100 pt-3">
                  <button
                    type="button"
                    onClick={() => openEditModal(emp)}
                    className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-2 text-xs font-semibold text-stone-800 hover:bg-stone-50"
                  >
                    <Pencil className="h-3.5 w-3.5" aria-hidden={true} />
                    Redigér
                  </button>
                  {emp.is_active ? (
                    <>
                      <button
                        type="button"
                        onClick={() => {
                          setResetTarget(emp);
                          setResetError(null);
                        }}
                        className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-2 text-xs font-semibold text-stone-800 hover:bg-stone-50"
                      >
                        <KeyRound className="h-3.5 w-3.5" aria-hidden={true} />
                        Nulstil kode
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setDeactivateTarget(emp);
                          setDeactivateError(null);
                        }}
                        className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-800 hover:bg-red-100"
                      >
                        <Ban className="h-3.5 w-3.5" aria-hidden={true} />
                        Deaktivér profil
                      </button>
                    </>
                  ) : (
                    <>
                      <button
                        type="button"
                        disabled={reactivatingId === emp.id}
                        onClick={() => void handleReactivate(emp)}
                        className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-900 hover:bg-emerald-100 disabled:opacity-60"
                      >
                        <RotateCcw className="h-3.5 w-3.5" aria-hidden={true} />
                        {reactivatingId === emp.id ? "Genaktiverer…" : "Genaktivér"}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setDeleteTarget(emp);
                          setDeleteError(null);
                        }}
                        className="inline-flex min-h-[44px] w-full items-center justify-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-800 hover:bg-red-100"
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden={true} />
                        Slet / frigiv e-mail
                      </button>
                    </>
                  )}
                </div>
              </article>
            ))}
          </div>

          {/* Desktop / Tablet table (>= md) */}
          <div className="hidden overflow-hidden rounded-2xl border border-stone-200 bg-white shadow-sm md:block">
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-stone-200 bg-stone-50 text-xs font-semibold uppercase tracking-wide text-stone-600">
                    <th className="px-4 py-3.5">Medarbejder</th>
                    <th className="px-4 py-3.5">Rolle &amp; status</th>
                    <th className="px-4 py-3.5">Norm &amp; timeløn</th>
                    <th className="px-4 py-3.5">Kompetencer</th>
                    <th className="px-4 py-3.5 text-right">Handlinger</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {filteredEmployees.map((emp) => (
                    <tr
                      key={emp.id}
                      className={
                        emp.is_active ? "hover:bg-stone-50/70" : "bg-stone-50/60"
                      }
                    >
                      <td className="px-4 py-4 align-top">
                        <p className="font-semibold text-stone-900">
                          {emp.full_name}
                        </p>
                        <p className="text-xs text-stone-600">{emp.email}</p>
                      </td>
                      <td className="px-4 py-4 align-top">
                        <p className="mb-1.5 text-xs font-semibold text-brand-900">
                          {roleLabelDa(emp.role)}
                        </p>
                        <StatusBadges employee={emp} />
                      </td>
                      <td className="px-4 py-4 align-top whitespace-nowrap">
                        <p className="font-medium text-stone-900">
                          {formatDanishNumber(emp.contract_weekly_hours, 1)} t/uge
                        </p>
                        <p className="text-xs text-stone-600">
                          {formatDanishNumber(emp.hourly_wage_dkk, 2)} kr./t
                        </p>
                      </td>
                      <td className="px-4 py-4 align-top">
                        <div className="flex flex-wrap gap-1.5">
                          {emp.competencies.length > 0 ? (
                            emp.competencies.map((comp) => (
                              <CompetencyBadge key={comp} competency={comp} />
                            ))
                          ) : (
                            <span className="text-xs text-stone-400">Ingen</span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-4 align-top">
                        <div className="flex items-center justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => openEditModal(emp)}
                            className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-800 transition hover:bg-stone-100"
                          >
                            <Pencil className="h-3.5 w-3.5" aria-hidden={true} />
                            Redigér
                          </button>
                          {emp.is_active ? (
                            <>
                              <button
                                type="button"
                                onClick={() => {
                                  setResetTarget(emp);
                                  setResetError(null);
                                }}
                                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-stone-300 bg-white px-3 py-1.5 text-xs font-semibold text-stone-800 transition hover:bg-stone-100"
                              >
                                <KeyRound
                                  className="h-3.5 w-3.5"
                                  aria-hidden={true}
                                />
                                Nulstil kode
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setDeactivateTarget(emp);
                                  setDeactivateError(null);
                                }}
                                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-800 transition hover:bg-red-100"
                              >
                                <Ban className="h-3.5 w-3.5" aria-hidden={true} />
                                Deaktivér profil
                              </button>
                            </>
                          ) : (
                            <>
                              <button
                                type="button"
                                disabled={reactivatingId === emp.id}
                                onClick={() => void handleReactivate(emp)}
                                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-900 transition hover:bg-emerald-100 disabled:opacity-60"
                              >
                                <RotateCcw className="h-3.5 w-3.5" aria-hidden={true} />
                                {reactivatingId === emp.id
                                  ? "Genaktiverer…"
                                  : "Genaktivér"}
                              </button>
                              <button
                                type="button"
                                onClick={() => {
                                  setDeleteTarget(emp);
                                  setDeleteError(null);
                                }}
                                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-xl border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-semibold text-red-800 transition hover:bg-red-100"
                              >
                                <Trash2 className="h-3.5 w-3.5" aria-hidden={true} />
                                Slet / frigiv e-mail
                              </button>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      {/* Create / Edit Modal */}
      {formModalOpen && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="employee-form-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!formSubmitting) {
                setFormModalOpen(false);
                setFormError(null);
              }
            }}
          />
          <div className="relative max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h3
                  id="employee-form-modal-title"
                  className="text-lg font-semibold text-stone-900"
                >
                  {editingEmployee
                    ? "Redigér medarbejderprofil"
                    : "Opret ny medarbejder"}
                </h3>
                <p className="mt-1 text-xs text-stone-600">
                  {editingEmployee
                    ? "Opdatér rolle, normtimer, grundtimeløn eller kompetencer. Lønændringer påvirker kun ikke-eksporterede lønperioder."
                    : "Der genereres automatisk en midlertidig engangsadgangskode, som vises én gang efter oprettelse."}
                </p>
              </div>
              <button
                type="button"
                disabled={formSubmitting}
                onClick={() => {
                  setFormModalOpen(false);
                  setFormError(null);
                }}
                aria-label="Luk formular"
                className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-stone-500 hover:bg-stone-100 disabled:opacity-50"
              >
                <X className="h-5 w-5" aria-hidden={true} />
              </button>
            </div>

            {formError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0"
                  aria-hidden={true}
                />
                <span>{formError}</span>
              </div>
            )}

            <form onSubmit={handleFormSubmit} className="mt-5 space-y-4">
              <div>
                <label
                  htmlFor="emp-full-name"
                  className="block text-sm font-medium text-stone-800"
                >
                  Fulde navn
                </label>
                <input
                  id="emp-full-name"
                  type="text"
                  required
                  minLength={2}
                  value={formState.full_name}
                  onChange={(e) =>
                    setFormState((prev) => ({
                      ...prev,
                      full_name: e.target.value,
                    }))
                  }
                  placeholder="Fx Clara Holm"
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div>
                <label
                  htmlFor="emp-email"
                  className="block text-sm font-medium text-stone-800"
                >
                  Arbejds-e-mail
                </label>
                <input
                  id="emp-email"
                  type="email"
                  required
                  value={formState.email}
                  onChange={(e) =>
                    setFormState((prev) => ({ ...prev, email: e.target.value }))
                  }
                  placeholder="clara@bodyshift.dk"
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                />
              </div>

              <div>
                <label
                  htmlFor="emp-role"
                  className="block text-sm font-medium text-stone-800"
                >
                  Systemrolle
                </label>
                <select
                  id="emp-role"
                  value={formState.role}
                  onChange={(e) =>
                    setFormState((prev) => ({
                      ...prev,
                      role: e.target.value as Role,
                    }))
                  }
                  className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 bg-white px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                >
                  <option value="BUTIKSMEDARBEJDER">Butiksmedarbejder</option>
                  <option value="BUTIKSCHEF">Butikschef</option>
                </select>
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div>
                  <label
                    htmlFor="emp-hours"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Kontraktnorm (timer/uge)
                  </label>
                  <input
                    id="emp-hours"
                    type="text"
                    inputMode="decimal"
                    required
                    value={formState.contract_weekly_hours}
                    onChange={(e) =>
                      setFormState((prev) => ({
                        ...prev,
                        contract_weekly_hours: e.target.value,
                      }))
                    }
                    placeholder="37,0"
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>

                <div>
                  <label
                    htmlFor="emp-wage"
                    className="block text-sm font-medium text-stone-800"
                  >
                    Grundtimeløn (DKK)
                  </label>
                  <input
                    id="emp-wage"
                    type="text"
                    inputMode="decimal"
                    required
                    value={formState.hourly_wage_dkk}
                    onChange={(e) =>
                      setFormState((prev) => ({
                        ...prev,
                        hourly_wage_dkk: e.target.value,
                      }))
                    }
                    placeholder="165,00"
                    className="mt-1 min-h-[44px] w-full rounded-xl border border-stone-300 px-3.5 text-sm text-stone-900 focus:border-brand-700 focus:outline-none focus:ring-2 focus:ring-brand-200"
                  />
                </div>
              </div>

              <fieldset className="rounded-xl border border-stone-200 p-3.5">
                <legend className="px-1 text-sm font-semibold text-stone-900">
                  Kompetencer{" "}
                  <span className="font-normal text-stone-500">
                    (mindst én påkrævet)
                  </span>
                </legend>
                <div className="mt-2 space-y-2.5">
                  {COMPETENCY_OPTIONS.map((option) => {
                    const checked = formState.competencies.includes(option.value);
                    return (
                      <label
                        key={option.value}
                        className="flex min-h-[44px] cursor-pointer items-start gap-3 rounded-xl border border-stone-200 p-2.5 transition hover:bg-stone-50"
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleCompetency(option.value)}
                          className="mt-1 h-4 w-4 rounded border-stone-300 text-brand-800 focus:ring-brand-700"
                        />
                        <span className="min-w-0">
                          <span className="block text-sm font-semibold text-stone-900">
                            {option.label}
                          </span>
                          <span className="block text-xs text-stone-600">
                            {option.description}
                          </span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </fieldset>

              <p className="text-xs text-stone-500">
                GDPR: BodyShift indsamler ikke private telefonnumre og viser aldrig
                timeløn til kolleger.
              </p>

              <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
                <button
                  type="button"
                  disabled={formSubmitting}
                  onClick={() => {
                    setFormModalOpen(false);
                    setFormError(null);
                  }}
                  className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-50"
                >
                  Annullér
                </button>
                <button
                  type="submit"
                  disabled={formSubmitting}
                  className="min-h-[44px] rounded-xl bg-brand-900 px-5 py-2 text-sm font-semibold text-white transition hover:bg-brand-800 disabled:opacity-60"
                >
                  {formSubmitting
                    ? "Gemmer…"
                    : editingEmployee
                      ? "Gem ændringer"
                      : "Opret medarbejder"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Confirm Reset Password Modal */}
      {resetTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="reset-password-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!resetSubmitting) {
                setResetTarget(null);
                setResetError(null);
              }
            }}
          />
          <div className="relative w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-900">
                <KeyRound className="h-5 w-5" aria-hidden={true} />
              </div>
              <div>
                <h3
                  id="reset-password-modal-title"
                  className="text-base font-semibold text-stone-900"
                >
                  Nulstil adgangskode?
                </h3>
                <p className="mt-1 text-sm text-stone-600">
                  Der genereres en ny midlertidig engangsadgangskode til{" "}
                  <span className="font-semibold text-stone-900">
                    {resetTarget.full_name}
                  </span>
                  . Medarbejderen skal vælge en ny adgangskode ved næste login.
                </p>
              </div>
            </div>

            {resetError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0"
                  aria-hidden={true}
                />
                <span>{resetError}</span>
              </div>
            )}

            <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                disabled={resetSubmitting}
                onClick={() => {
                  setResetTarget(null);
                  setResetError(null);
                }}
                className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
              >
                Annullér
              </button>
              <button
                type="button"
                disabled={resetSubmitting}
                onClick={() => void handleConfirmResetPassword()}
                className="min-h-[44px] rounded-xl bg-brand-900 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-60"
              >
                {resetSubmitting ? "Nulstiller…" : "Generér midlertidig kode"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirm Deactivate Profile Modal */}
      {deactivateTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="deactivate-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!deactivateSubmitting) {
                setDeactivateTarget(null);
                setDeactivateError(null);
              }
            }}
          />
          <div className="relative w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-red-100 text-red-800">
                <AlertTriangle className="h-5 w-5" aria-hidden={true} />
              </div>
              <div>
                <h3
                  id="deactivate-modal-title"
                  className="text-base font-semibold text-stone-900"
                >
                  Deaktivér {deactivateTarget.full_name}?
                </h3>
                <p className="mt-1 text-sm text-stone-600">
                  Deaktivering spærrer adgangen øjeblikkeligt:
                </p>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-stone-600">
                  <li>
                    Alle aktive login-sessioner, WebSocket-forbindelser og
                    push-abonnementer lukkes med det samme.
                  </li>
                  <li>
                    Privat kalendersynkronisering (.ics-link) tilbagekaldes.
                  </li>
                  <li>
                    Afventende vagtbytter annulleres, og fremtidige vagter
                    frigøres som <em>Ikke dækket</em>.
                  </li>
                  <li>
                    Historiske vagter og timeregistreringer bevares til
                    lovpligtig dokumentation.
                  </li>
                </ul>
              </div>
            </div>

            {deactivateError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0"
                  aria-hidden={true}
                />
                <span>{deactivateError}</span>
              </div>
            )}

            <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                disabled={deactivateSubmitting}
                onClick={() => {
                  setDeactivateTarget(null);
                  setDeactivateError(null);
                }}
                className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
              >
                Annullér
              </button>
              <button
                type="button"
                disabled={deactivateSubmitting}
                onClick={() => void handleConfirmDeactivate()}
                className="min-h-[44px] rounded-xl bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-60"
              >
                {deactivateSubmitting ? "Deaktiverer…" : "Deaktivér profil"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirm Delete / Release Email Modal (FR-003) */}
      {deleteTarget && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-employee-modal-title"
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
        >
          <div
            className="fixed inset-0 bg-stone-950/50"
            onClick={() => {
              if (!deleteSubmitting) {
                setDeleteTarget(null);
                setDeleteError(null);
              }
            }}
          />
          <div className="origin-modal relative w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-red-100 text-red-800">
                <Trash2 className="h-5 w-5" aria-hidden={true} />
              </div>
              <div>
                <h3
                  id="delete-employee-modal-title"
                  className="text-base font-semibold text-stone-900"
                >
                  Slet profil eller frigiv e-mail for {deleteTarget.full_name}?
                </h3>
                <p className="mt-1 text-sm text-stone-600">
                  Handlingen frigiver{" "}
                  <span className="font-semibold text-stone-900">
                    {deleteTarget.email}
                  </span>{" "}
                  til genbrug med det samme:
                </p>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-stone-600">
                  <li>
                    Hvis profilen ikke har nogen historik (vagter, timer eller
                    beskeder), slettes den permanent fra listen.
                  </li>
                  <li>
                    Hvis profilen har historiske data, bevares historikken til
                    løn- og arbejdstidsdokumentation, mens e-mailadressen
                    frigives til genbrug.
                  </li>
                </ul>
              </div>
            </div>

            {deleteError && (
              <div
                role="alert"
                className="mt-4 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-3 text-sm text-red-900"
              >
                <AlertCircle
                  className="mt-0.5 h-4 w-4 shrink-0"
                  aria-hidden={true}
                />
                <span>{deleteError}</span>
              </div>
            )}

            <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                disabled={deleteSubmitting}
                onClick={() => {
                  setDeleteTarget(null);
                  setDeleteError(null);
                }}
                className="min-h-[44px] rounded-xl border border-stone-300 bg-white px-4 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50"
              >
                Annullér
              </button>
              <button
                type="button"
                disabled={deleteSubmitting}
                onClick={() => void handleConfirmDeleteOrArchive()}
                className="min-h-[44px] rounded-xl bg-red-700 px-4 py-2 text-sm font-semibold text-white hover:bg-red-800 disabled:opacity-60"
              >
                {deleteSubmitting ? "Behandler…" : "Slet / frigiv e-mail"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
